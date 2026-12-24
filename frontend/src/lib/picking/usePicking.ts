'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import type { PickingAdapter } from './adapter';
import { feedback, loadFeedbackPref, saveFeedbackPref } from './feedback';
import {
  PickingApiError,
  type DestinationRef,
  type HandoffPart,
  type PickingSnapshot,
  type PutResponse,
  type StartRequest,
} from './types';

const ACTIVE_KEY = 'wp_active_batch';
const SCAN_DEDUPE_MS = 800;
/** 상품 완료 후 다음 상품으로 넘어가기 전 "완료" 연출 시간 */
export const TRANSITION_MS = 900;

export interface UiError {
  message: string;
  /** 네트워크 오류일 때만 있다. 같은 requestId로 다시 보낸다(중복 처리 없음). */
  retry?: () => void;
}

export interface ScanFeedback {
  kind: 'ok' | 'warn' | 'error';
  text: string;
  seq: number;
}

const newId = () =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

export function usePicking(adapter: PickingAdapter) {
  /** 화면에 보여주는 스냅샷 (전환 연출 중에는 서버 최신 상태보다 한 박자 늦다) */
  const [snapshot, setSnapshot] = useState<PickingSnapshot | null>(null);
  const serverRef = useRef<PickingSnapshot | null>(null);
  const [restoring, setRestoring] = useState(true);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [transition, setTransition] = useState<{ productName: string } | null>(null);
  const transitionRef = useRef(false);
  const [error, setError] = useState<UiError | null>(null);
  const [scanFeedback, setScanFeedback] = useState<ScanFeedback | null>(null);
  const [online, setOnline] = useState(true);
  const [feedbackOn, setFeedbackOnState] = useState(true);
  const pendingScan = useRef<string | null>(null);
  const lastScan = useRef<{ code: string; at: number } | null>(null);
  const scanSeq = useRef(0);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const feedbackRef = useRef(true);

  const apply = useCallback((snap: PickingSnapshot) => {
    serverRef.current = snap;
    setSnapshot(snap);
  }, []);

  const buzz = useCallback((kind: Parameters<typeof feedback>[0]) => {
    feedback(kind, feedbackRef.current);
  }, []);

  // ── 설정/네트워크 ───────────────────────────────────────
  useEffect(() => {
    const on = loadFeedbackPref();
    feedbackRef.current = on;
    setFeedbackOnState(on);
    setOnline(navigator.onLine);
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener('online', up);
    window.addEventListener('offline', down);
    return () => {
      window.removeEventListener('online', up);
      window.removeEventListener('offline', down);
      timers.current.forEach(clearTimeout);
    };
  }, []);

  const setFeedbackOn = useCallback((on: boolean) => {
    feedbackRef.current = on;
    setFeedbackOnState(on);
    saveFeedbackPref(on);
  }, []);

  // ── 실행기: 한 번에 한 요청만, 실패 시 같은 요청으로 재시도 ──
  const flushScan = useRef<() => void>(() => {});

  const exec = useCallback(
    async (call: () => Promise<void>) => {
      if (busyRef.current) return;
      busyRef.current = true;
      setBusy(true);
      setError(null);
      try {
        await call();
        setOnline(true);
      } catch (e) {
        if (e instanceof PickingApiError) {
          if (e.code === 'network') {
            setOnline(false);
            setError({ message: e.message, retry: () => void exec(call) });
          } else {
            if (e.latest) apply(e.latest);
            setError({ message: e.message });
          }
        } else {
          setError({ message: '알 수 없는 오류가 발생했습니다.' });
        }
      } finally {
        busyRef.current = false;
        setBusy(false);
        flushScan.current();
      }
    },
    [apply],
  );

  // 검증 오류 메시지는 잠시 뒤 사라진다. 네트워크 오류(재시도 버튼)는 유지한다.
  useEffect(() => {
    if (!error || error.retry) return;
    const t = setTimeout(() => setError(null), 3500);
    return () => clearTimeout(t);
  }, [error]);

  // ── 복원 ────────────────────────────────────────────────
  const restore = useCallback(async () => {
    const id = window.localStorage.getItem(ACTIVE_KEY);
    if (!id) {
      setRestoring(false);
      return;
    }
    try {
      const snap = await adapter.restore(id);
      if (snap) apply(snap);
      else window.localStorage.removeItem(ACTIVE_KEY);
      setOnline(true);
      setError(null);
    } catch (e) {
      setOnline(false);
      setError({
        message: e instanceof Error ? e.message : '작업을 불러오지 못했습니다.',
        retry: () => void restore(),
      });
    } finally {
      setRestoring(false);
    }
  }, [adapter, apply]);

  useEffect(() => {
    void restore();
  }, [restore]);

  // 출력 중에는 진행 상황을 주기적으로 가져온다.
  const stage = snapshot?.stage;
  const batchId = snapshot?.batchId;
  useEffect(() => {
    if (stage !== 'printing' || !batchId) return;
    const t = setInterval(() => {
      adapter
        .restore(batchId)
        .then((snap) => snap && apply(snap))
        .catch(() => {});
    }, 400);
    return () => clearInterval(t);
  }, [stage, batchId, adapter, apply]);

  // ── 공통: 투입/보류 응답 처리 (완료 연출 → 다음 상품) ───
  const handlePutResponse = useCallback(
    (res: PutResponse) => {
      serverRef.current = res.snapshot;
      if (res.productCompleted && res.completedSnapshot) {
        buzz('done');
        setSnapshot(res.completedSnapshot);
        setTransition({ productName: res.completedSnapshot.product?.name ?? '' });
        transitionRef.current = true;
        timers.current.push(
          setTimeout(() => {
            transitionRef.current = false;
            setTransition(null);
            setSnapshot(serverRef.current);
            flushScan.current();
          }, TRANSITION_MS),
        );
      } else {
        buzz('touch');
        setSnapshot(res.snapshot);
      }
    },
    [buzz],
  );

  // ── 액션 ────────────────────────────────────────────────
  const start = useCallback(
    (req: Omit<StartRequest, 'requestId'>) => {
      const requestId = newId();
      return exec(async () => {
        const snap = await adapter.start({ ...req, requestId });
        window.localStorage.setItem(ACTIVE_KEY, snap.batchId);
        apply(snap);
      });
    },
    [adapter, apply, exec],
  );

  const begin = useCallback(() => {
    const cur = serverRef.current;
    if (!cur) return;
    const requestId = newId();
    const version = cur.version;
    return exec(async () => {
      apply(await adapter.beginPicking(cur.batchId, requestId, version));
    });
  }, [adapter, apply, exec]);

  const scan = useCallback(
    (raw: string) => {
      const code = raw.trim();
      const cur = serverRef.current;
      if (!code || !cur) return;
      const now = Date.now();
      if (lastScan.current && lastScan.current.code === code && now - lastScan.current.at < SCAN_DEDUPE_MS) return;
      lastScan.current = { code, at: now };
      if (busyRef.current || transitionRef.current) {
        pendingScan.current = code;
        lastScan.current = null;
        return;
      }
      const requestId = newId();
      const version = cur.version;
      void exec(async () => {
        const res = await adapter.scan(cur.batchId, code, requestId, version);
        apply(res.snapshot);
        scanSeq.current += 1;
        if (res.result === 'ok') {
          buzz('scan_ok');
          setScanFeedback({ kind: 'ok', text: res.message, seq: scanSeq.current });
        } else if (res.result === 'mismatch') {
          buzz('error');
          setScanFeedback({ kind: 'error', text: res.message, seq: scanSeq.current });
        } else {
          buzz('warn');
          setScanFeedback({ kind: 'warn', text: res.message, seq: scanSeq.current });
        }
      });
    },
    [adapter, apply, buzz, exec],
  );

  flushScan.current = () => {
    if (busyRef.current || transitionRef.current || !pendingScan.current) return;
    const code = pendingScan.current;
    pendingScan.current = null;
    scan(code);
  };

  const touch = useCallback(
    (destination: DestinationRef) => {
      const cur = serverRef.current;
      if (!cur || cur.stage !== 'active' || transitionRef.current) return;
      const target =
        destination.type === 'bin'
          ? cur.bins.find((b) => b.no === destination.id)
          : cur.totes.find((t) => t.id === destination.id);
      if (!target || target.status !== 'lit') return;
      const requestId = newId();
      const version = cur.version;
      const qty = target.target;
      void exec(async () => {
        handlePutResponse(
          await adapter.put({ batchId: cur.batchId, destination, qty, requestId, expectedVersion: version }),
        );
      });
    },
    [adapter, exec, handlePutResponse],
  );

  const undo = useCallback(
    (destination: DestinationRef) => {
      const cur = serverRef.current;
      if (!cur || transitionRef.current) return;
      const requestId = newId();
      const version = cur.version;
      void exec(async () => {
        apply(await adapter.undo({ batchId: cur.batchId, destination, requestId, expectedVersion: version }));
        buzz('warn');
      });
    },
    [adapter, apply, buzz, exec],
  );

  const hold = useCallback(
    (destinations: DestinationRef[], pickedQty: number, reason: string) => {
      const cur = serverRef.current;
      if (!cur || transitionRef.current) return;
      const requestId = newId();
      const version = cur.version;
      void exec(async () => {
        const res = await adapter.hold({
          batchId: cur.batchId,
          destinations,
          pickedQty,
          reason,
          requestId,
          expectedVersion: version,
        });
        handlePutResponse(res);
        buzz('warn');
      });
    },
    [adapter, buzz, exec, handlePutResponse],
  );

  const stopSingle = useCallback(() => {
    const cur = serverRef.current;
    if (!cur) return;
    const requestId = newId();
    const version = cur.version;
    void exec(async () => {
      apply(await adapter.stopSingle({ batchId: cur.batchId, requestId, expectedVersion: version }));
    });
  }, [adapter, apply, exec]);

  const handoff = useCallback(
    (part: HandoffPart) => {
      const cur = serverRef.current;
      if (!cur) return;
      const requestId = newId();
      const version = cur.version;
      void exec(async () => {
        apply(await adapter.handoff(cur.batchId, part, requestId, version));
      });
    },
    [adapter, apply, exec],
  );

  const close = useCallback(() => {
    const cur = serverRef.current;
    if (!cur) return;
    void exec(async () => {
      await adapter.close(cur.batchId);
      window.localStorage.removeItem(ACTIVE_KEY);
      serverRef.current = null;
      setSnapshot(null);
      setScanFeedback(null);
    });
  }, [adapter, exec]);

  const dismissError = useCallback(() => setError(null), []);

  return {
    snapshot,
    restoring,
    busy,
    locked: busy || transition !== null,
    transition,
    error,
    dismissError,
    scanFeedback,
    online,
    feedbackOn,
    setFeedbackOn,
    start,
    begin,
    scan,
    touch,
    undo,
    hold,
    stopSingle,
    handoff,
    close,
  };
}
