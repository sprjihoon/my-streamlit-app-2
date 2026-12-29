'use client';

import { useCallback, useEffect, useState } from 'react';
import { createPickingAdapter, type PickingAdapter } from '@/lib/picking';
import { registerPickingServiceWorker } from '@/lib/picking/register-sw';
import { usePicking } from '@/lib/picking/usePicking';
import { Confirm, MenuDialog } from './dialogs';
import { DevPanel } from './DevPanel';
import { DoneBody, PickingBody, PrintGate } from './PickingScreen';
import { ScanInput } from './ScanInput';
import { Stage } from './Stage';
import { StartPanel } from './StartPanel';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const TAILS_KEY = 'wp_show_tails';

export default function PickingApp() {
  const [adapter, setAdapter] = useState<PickingAdapter | null>(null);
  useEffect(() => {
    setAdapter(createPickingAdapter());
  }, []);
  if (!adapter) {
    return (
      <Stage>
        <div className="wp-splash">작업을 불러오는 중…</div>
      </Stage>
    );
  }
  return <PickingReady adapter={adapter} />;
}

function PickingReady({ adapter }: { adapter: PickingAdapter }) {
  const p = usePicking(adapter);
  const { snapshot } = p;

  const [workerName, setWorkerName] = useState('');
  const [scannerFocused, setScannerFocused] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [bodyDialog, setBodyDialog] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  const [confirmSwitch, setConfirmSwitch] = useState(false);
  const [showTails, setShowTailsState] = useState(false);
  const [devOn, setDevOn] = useState(false);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem('user');
      if (raw) {
        const user = JSON.parse(raw) as { nickname?: string; username?: string };
        setWorkerName(user.nickname || user.username || '');
      }
    } catch {
      /* 이름 없이 표시 */
    }
    setShowTailsState(window.localStorage.getItem(TAILS_KEY) === 'on');
    setDevOn(new URLSearchParams(window.location.search).get('dev') === '1');
    registerPickingServiceWorker();
  }, []);

  const setShowTails = (on: boolean) => {
    setShowTailsState(on);
    window.localStorage.setItem(TAILS_KEY, on ? 'on' : 'off');
  };

  // 작업 중 실수로 닫거나 새로고침하는 것을 한 번 막는다.
  const inWork = snapshot?.stage === 'await_scan' || snapshot?.stage === 'active';
  useEffect(() => {
    if (!inWork) return;
    const guard = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', guard);
    return () => window.removeEventListener('beforeunload', guard);
  }, [inWork]);

  const onDialogChange = useCallback((open: boolean) => setBodyDialog(open), []);

  const switchWorker = () => {
    const token = window.localStorage.getItem('token');
    if (token) fetch(`${API_URL}/auth/logout?token=${token}`, { method: 'POST' }).catch(() => {});
    window.localStorage.removeItem('token');
    window.localStorage.removeItem('user');
    window.localStorage.removeItem('isAdmin');
    window.location.href = '/login';
  };

  const scanEnabled = Boolean(inWork) && !bodyDialog && !menuOpen && !confirmStop && !confirmSwitch;
  const pickStage = inWork && snapshot;
  const canStopSingle = Boolean(snapshot && inWork && snapshot.totes.length > 0 && !snapshot.singleStopped);

  let body: React.ReactNode;
  if (p.restoring) {
    body = <div className="wp-splash">작업을 불러오는 중…</div>;
  } else if (!snapshot) {
    body = <StartPanel adapter={adapter} busy={p.busy} onStart={(req) => void p.start(req)} />;
  } else if (snapshot.stage === 'printing' || snapshot.stage === 'print_ready') {
    body = <PrintGate snap={snapshot} busy={p.busy} onBegin={() => void p.begin()} />;
  } else if (snapshot.stage === 'batch_done') {
    body = <DoneBody snap={snapshot} busy={p.busy} onHandoff={p.handoff} onClose={p.close} />;
  } else {
    body = (
      <PickingBody
        snap={snapshot}
        transition={p.transition}
        locked={p.locked}
        busy={p.busy}
        showTails={showTails}
        scanFeedback={p.scanFeedback}
        actions={{ touch: p.touch, undo: p.undo, hold: p.hold }}
        onDialogChange={onDialogChange}
      />
    );
  }

  return (
    <Stage>
      <ScanInput enabled={scanEnabled} onScan={p.scan} onFocusChange={setScannerFocused} />

      <div className="wp-header" data-testid="picking-header">
        <div className="wp-title">TILLION PICKING</div>
        <div className="wp-header-center">
          {pickStage && (
            <>
              <span className="wp-pill" data-testid="product-index">
                상품 {snapshot.productIndex.current}/{snapshot.productIndex.total}
              </span>
              {snapshot.next ? (
                <span className="wp-next" data-testid="next-preview">
                  다음 ▸ <b>{snapshot.next.name}</b> · {snapshot.next.location?.trim() || '로케이션 없음'}
                  {snapshot.next.qty != null ? ` · ${snapshot.next.qty}개` : ''}
                </span>
              ) : (
                <span className="wp-next" data-testid="next-preview">
                  마지막 상품입니다
                </span>
              )}
            </>
          )}
        </div>
        <div className="wp-header-right">
          {snapshot && (
            <span data-testid="cart-batch">
              배치 {snapshot.cart.batchNo}
              {snapshot.cart.markStart != null && snapshot.cart.markEnd != null
                ? ` · 마킹 ${snapshot.cart.markStart}~${snapshot.cart.markEnd}`
                : ''}
            </span>
          )}
          {workerName && <span className="wp-pill" data-testid="worker-name">{workerName}</span>}
          <span className="wp-pill" data-testid="net-status">
            <span className={`wp-dot ${p.online ? 'is-on' : 'is-off'}`} />
            {p.online ? '온라인' : '오프라인'}
          </span>
          {inWork && (
            <span className="wp-pill" data-testid="scanner-status" data-focused={scannerFocused}>
              <span className={`wp-dot ${scannerFocused ? 'is-on' : ''}`} />
              스캐너
            </span>
          )}
          <button type="button" className="wp-menu-btn" aria-label="메뉴" data-testid="menu-button" onClick={() => setMenuOpen(true)}>
            ⋯
          </button>
        </div>
      </div>

      {adapter.kind === 'mock' && devOn && <DevPanel snapshot={snapshot} onScan={p.scan} />}

      {body}

      {p.error && (
        <div className="wp-toast" role="alert" data-testid="error-toast">
          <span>{p.error.message}</span>
          {p.error.retry && (
            <button type="button" className="wp-toast-btn" data-testid="error-retry" onClick={p.error.retry}>
              다시 시도
            </button>
          )}
          <button type="button" className="wp-toast-btn" onClick={p.dismissError}>
            닫기
          </button>
        </div>
      )}

      {menuOpen && (
        <MenuDialog
          feedbackOn={p.feedbackOn}
          onFeedback={p.setFeedbackOn}
          showTails={showTails}
          onShowTails={setShowTails}
          canStopSingle={canStopSingle}
          onStopSingle={() => {
            setMenuOpen(false);
            setConfirmStop(true);
          }}
          onFullscreen={() => void document.documentElement.requestFullscreen?.().catch(() => {})}
          onSwitchWorker={() => {
            setMenuOpen(false);
            setConfirmSwitch(true);
          }}
          showDevToggle={adapter.kind === 'mock'}
          devOn={devOn}
          onDev={setDevOn}
          onClose={() => setMenuOpen(false)}
        />
      )}

      {confirmStop && (
        <Confirm
          title="단건 수거를 중지할까요?"
          desc="아직 수거하지 않은 하단 단건 예약을 해제합니다. 이미 담은 수량은 유지됩니다."
          confirmLabel="단건 수거 중지"
          tone="warn"
          onConfirm={p.stopSingle}
          onClose={() => setConfirmStop(false)}
        />
      )}
      {confirmSwitch && (
        <Confirm
          title="작업자를 전환할까요?"
          desc="로그아웃 후 로그인 화면으로 이동합니다. 진행 중인 작업은 서버에 남습니다."
          confirmLabel="로그아웃"
          onConfirm={switchWorker}
          onClose={() => setConfirmSwitch(false)}
        />
      )}
    </Stage>
  );
}
