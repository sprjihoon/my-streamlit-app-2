'use client';

import { useEffect, useState } from 'react';
import type { PickingAdapter } from '@/lib/picking/adapter';
import { MOCK_CART_DEFAULT_BINS, MOCK_CART_ID, MOCK_CART_MAX_BINS } from '@/lib/picking/mock-data';
import {
  PICK_MODE_LABEL,
  type PickMode,
  type PreviewResult,
  type StartRequest,
  type WorkScopeOption,
} from '@/lib/picking/types';

const PREFS_KEY = 'wp_start_prefs';

interface Prefs {
  mode: PickMode;
  markStart: number;
  markEnd: number;
  singleToteCount: number;
  singleToteCapacity: number;
  binCapacity: number | null;
  workKind: 'all' | 'range' | 'pdf' | 'vendor';
  pdfFileId: number | null;
  vendorName: string;
  markRangeKey: string;
}

const DEFAULTS: Prefs = {
  mode: 'multi_single',
  markStart: 1,
  markEnd: MOCK_CART_DEFAULT_BINS,
  singleToteCount: 2,
  singleToteCapacity: 50,
  binCapacity: null,
  workKind: 'all',
  pdfFileId: null,
  vendorName: '',
  markRangeKey: '',
};

function loadPrefs(): Prefs {
  try {
    const raw = window.localStorage.getItem(PREFS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<Prefs>;
      return {
        ...DEFAULTS,
        singleToteCount: parsed.singleToteCount ?? DEFAULTS.singleToteCount,
        singleToteCapacity: parsed.singleToteCapacity ?? DEFAULTS.singleToteCapacity,
        binCapacity: parsed.binCapacity ?? null,
      };
    }
  } catch {
    /* 기본값 사용 */
  }
  return DEFAULTS;
}

function rangeCount(start: number, end: number) {
  return Math.max(0, end - start + 1);
}

function Stepper({
  value,
  onChange,
  min,
  max,
  step = 1,
  testId,
  unit,
}: {
  value: number;
  onChange: (v: number) => void;
  min: number;
  max: number;
  step?: number;
  testId: string;
  unit?: string;
}) {
  const clamp = (v: number) => Math.min(max, Math.max(min, v));
  return (
    <div className="wp-stepper">
      <button type="button" className="wp-step-btn" aria-label="감소" data-testid={`${testId}-dec`} onClick={() => onChange(clamp(value - step))}>
        −
      </button>
      <input
        className="wp-step-val"
        data-testid={testId}
        type="number"
        inputMode="numeric"
        value={value}
        min={min}
        max={max}
        onChange={(event) => {
          const next = Number(event.target.value);
          if (Number.isFinite(next)) onChange(clamp(next));
        }}
      />
      {unit ? <span>{unit}</span> : null}
      <button type="button" className="wp-step-btn" aria-label="증가" data-testid={`${testId}-inc`} onClick={() => onChange(clamp(value + step))}>
        +
      </button>
    </div>
  );
}

export function StartPanel({
  adapter,
  busy,
  onStart,
}: {
  adapter: PickingAdapter;
  busy: boolean;
  onStart: (req: Omit<StartRequest, 'requestId'>) => void;
}) {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULTS);
  const [ready, setReady] = useState(false);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [options, setOptions] = useState<WorkScopeOption>({ pdfBatches: [], vendors: [] });

  useEffect(() => {
    setPrefs(loadPrefs());
    setReady(true);
  }, []);

  useEffect(() => {
    if (!ready) return;
    adapter
      .workOptions()
      .then((next) => {
        setOptions(next);
        setPrefs((prev) => {
          const pdfFileId = prev.pdfFileId ?? next.pdfBatches[0]?.fileId ?? null;
          const vendorName = prev.vendorName || next.vendors[0]?.name || '';
          const firstRange = next.markRanges?.[0];
          const markRangeKey = prev.markRangeKey || (firstRange ? `${firstRange.startNo}-${firstRange.endNo}` : '');
          const range = rangeForScope(prev.workKind, next, pdfFileId, vendorName, markRangeKey);
          return { ...prev, pdfFileId, vendorName, markRangeKey, ...(range ?? {}) };
        });
      })
      .catch(() => setOptions({ pdfBatches: [], vendors: [] }));
  }, [adapter, ready]);

  const set = (patch: Partial<Prefs>) => setPrefs((prev) => ({ ...prev, ...patch }));
  const hasTop = prefs.mode !== 'single_only';
  const hasTote = prefs.mode !== 'multi_only';
  const toteCount = hasTote ? Math.max(1, prefs.singleToteCount) : 0;
  const binsUsed = hasTop ? rangeCount(prefs.markStart, prefs.markEnd) : 0;
  const rangeOk = !hasTop || (prefs.markStart >= 1 && prefs.markEnd >= prefs.markStart && binsUsed <= MOCK_CART_MAX_BINS);

  const request = {
    cartId: MOCK_CART_ID,
    mode: prefs.mode,
    markStart: prefs.markStart,
    markEnd: prefs.markEnd,
    singleToteCount: toteCount,
    singleToteCapacity: prefs.singleToteCapacity,
    binCapacity: prefs.binCapacity,
    pdfFileId: prefs.workKind === 'pdf' ? prefs.pdfFileId : null,
    vendorName: prefs.workKind === 'vendor' ? prefs.vendorName : null,
  };
  const requestKey = JSON.stringify(request);

  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      adapter
        .preview(JSON.parse(requestKey))
        .then((result) => {
          if (cancelled) return;
          setPreview(result);
          setPreviewError('');
        })
        .catch((error: Error) => {
          if (cancelled) return;
          setPreview(null);
          setPreviewError(error.message || '미리보기를 불러오지 못했습니다.');
        });
    }, 120);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [adapter, ready, requestKey]);

  const setStart = (value: number) => {
    const markStart = Math.max(1, value);
    let markEnd = prefs.markEnd;
    if (markEnd < markStart) markEnd = markStart;
    if (markEnd - markStart + 1 > MOCK_CART_MAX_BINS) markEnd = markStart + MOCK_CART_MAX_BINS - 1;
    set({ markStart, markEnd });
  };

  const setEnd = (value: number) => {
    const markEnd = Math.max(prefs.markStart, value);
    const maxEnd = prefs.markStart + MOCK_CART_MAX_BINS - 1;
    set({ markEnd: Math.min(markEnd, maxEnd) });
  };

  const rangeFromMarks = (markMin: number | null | undefined, markMax: number | null | undefined) => {
    if (markMin == null || markMax == null) return null;
    const markStart = markMin;
    const markEnd = Math.min(markMax, markStart + MOCK_CART_DEFAULT_BINS - 1);
    return { markStart, markEnd };
  };

  const applyScopeRange = (markMin: number | null | undefined, markMax: number | null | undefined) => {
    const next = rangeFromMarks(markMin, markMax);
    if (next) set(next);
  };

  const rangeForScope = (
    kind: Prefs['workKind'],
    next: WorkScopeOption,
    pdfFileId: number | null,
    vendorName: string,
    markRangeKey: string,
  ) => {
    if (kind === 'range') {
      const selected = (next.markRanges || []).find((item) => `${item.startNo}-${item.endNo}` === markRangeKey) ?? next.markRanges?.[0];
      return selected ? { markStart: selected.startNo, markEnd: selected.endNo } : null;
    }
    if (kind === 'pdf') {
      const batch = next.pdfBatches.find((item) => item.fileId === pdfFileId) ?? next.pdfBatches[0];
      return rangeFromMarks(batch?.markMin, batch?.markMax);
    }
    if (kind === 'vendor') {
      const vendor = next.vendors.find((item) => item.name === vendorName) ?? next.vendors[0];
      return rangeFromMarks(vendor?.markMin, vendor?.markMax);
    }
    return rangeFromMarks(next.markMin, next.markMax);
  };

  return (
    <div className="wp-panel" data-testid="start-panel">
      <div className="wp-panel-col">
        <div className="wp-field">
          <label>작업 단위</label>
          <div className="wp-seg">
            {(
              [
                ['all', '전체'],
                ['range', '마킹 번호'],
                ['pdf', 'PDF 차수'],
                ['vendor', '업체명'],
              ] as const
            ).map(([kind, label]) => (
              <button
                key={kind}
                type="button"
                className={prefs.workKind === kind ? 'is-on' : ''}
                data-testid={`work-${kind}`}
                onClick={() => {
                  if (kind === 'range') {
                    const selected = (options.markRanges || []).find((item) => `${item.startNo}-${item.endNo}` === prefs.markRangeKey) ?? options.markRanges?.[0];
                    set({
                      workKind: kind,
                      markRangeKey: selected ? `${selected.startNo}-${selected.endNo}` : '',
                      ...(selected ? { markStart: selected.startNo, markEnd: selected.endNo } : {}),
                    });
                    return;
                  }
                  if (kind === 'pdf') {
                    const batch = options.pdfBatches.find((item) => item.fileId === prefs.pdfFileId) ?? options.pdfBatches[0];
                    set({ workKind: kind, pdfFileId: batch?.fileId ?? null });
                    applyScopeRange(batch?.markMin ?? null, batch?.markMax ?? null);
                    return;
                  }
                  if (kind === 'vendor') {
                    const vendor = options.vendors.find((item) => item.name === prefs.vendorName) ?? options.vendors[0];
                    set({ workKind: kind, vendorName: vendor?.name ?? '' });
                    applyScopeRange(vendor?.markMin ?? null, vendor?.markMax ?? null);
                    return;
                  }
                  set({ workKind: kind });
                  applyScopeRange(options.markMin, options.markMax);
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {prefs.workKind === 'range' && (
          <div className="wp-field">
            <label>마킹 번호</label>
            <select
              className="wp-select"
              data-testid="work-mark-range"
              value={prefs.markRangeKey}
              onChange={(event) => {
                const selected = (options.markRanges || []).find((item) => `${item.startNo}-${item.endNo}` === event.target.value);
                set({
                  markRangeKey: event.target.value,
                  ...(selected ? { markStart: selected.startNo, markEnd: selected.endNo } : {}),
                });
              }}
            >
              {(options.markRanges || []).map((range) => (
                <option key={`${range.startNo}-${range.endNo}`} value={`${range.startNo}-${range.endNo}`}>
                  {range.startNo}~{range.endNo} ({range.count}장)
                </option>
              ))}
            </select>
          </div>
        )}

        {prefs.workKind === 'pdf' && (
          <div className="wp-field">
            <label>송장 PDF 차수</label>
            <select
              className="wp-select"
              data-testid="work-pdf-batch"
              value={prefs.pdfFileId ?? ''}
              onChange={(event) => {
                const fileId = Number(event.target.value) || null;
                const batch = options.pdfBatches.find((item) => item.fileId === fileId);
                set({ pdfFileId: fileId });
                applyScopeRange(batch?.markMin ?? null, batch?.markMax ?? null);
              }}
            >
              {options.pdfBatches.map((batch) => (
                <option key={batch.fileId} value={batch.fileId}>
                  {batch.markMin != null && batch.markMax != null ? `${batch.markMin}~${batch.markMax}` : '마킹 없음'} · {batch.seq}차 · {batch.filename}
                </option>
              ))}
            </select>
          </div>
        )}

        {prefs.workKind === 'vendor' && (
          <div className="wp-field">
            <label>업체명</label>
            <select
              className="wp-select"
              data-testid="work-vendor"
              value={prefs.vendorName}
              onChange={(event) => {
                const vendor = options.vendors.find((item) => item.name === event.target.value);
                set({ vendorName: event.target.value });
                applyScopeRange(vendor?.markMin ?? null, vendor?.markMax ?? null);
              }}
            >
              {options.vendors.map((vendor) => (
                <option key={vendor.name} value={vendor.name}>
                  {vendor.markMin != null && vendor.markMax != null ? `${vendor.markMin}~${vendor.markMax}` : '마킹 없음'} · {vendor.name}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="wp-field">
          <label>피킹 모드</label>
          <div className="wp-seg">
            {(Object.keys(PICK_MODE_LABEL) as PickMode[]).map((mode) => (
              <button key={mode} type="button" className={mode === prefs.mode ? 'is-on' : ''} data-testid={`mode-${mode}`} onClick={() => set({ mode })}>
                {PICK_MODE_LABEL[mode]}
              </button>
            ))}
          </div>
        </div>

        {hasTop && (
          <div className="wp-field">
            <label>출력된 송장 번호 (시작 ~ 끝, 최대 {MOCK_CART_MAX_BINS}장)</label>
            <div className="wp-row">
              <div>
                <div className="wp-label">시작번호</div>
                <Stepper value={prefs.markStart} min={1} max={9999} testId="mark-start" onChange={setStart} />
              </div>
              <div>
                <div className="wp-label">끝번호</div>
                <Stepper value={prefs.markEnd} min={prefs.markStart} max={prefs.markStart + MOCK_CART_MAX_BINS - 1} testId="mark-end" onChange={setEnd} />
              </div>
            </div>
            <div className="wp-note">
              {rangeOk
                ? `${prefs.markStart}번 송장 → 1번 빈, ${prefs.markEnd}번 송장 → ${binsUsed}번 빈`
                : `시작번호와 끝번호를 확인하고, 한 카트에는 최대 ${MOCK_CART_MAX_BINS}장까지 넣습니다.`}
            </div>
            {prefs.workKind !== 'all' && (
              <div className="wp-note">다른 업체·차수 번호는 건너뛰고, 빈 번호는 마킹 번호에 맞춥니다.</div>
            )}
            {options.markMin == null && (
              <div className="wp-note is-warn">남은 합포장 마킹이 없습니다. 단건만 작업하거나 PC에서 합포장 송장을 먼저 인쇄하세요.</div>
            )}
          </div>
        )}

        {hasTote && (
          <div className="wp-row">
            <div className="wp-field">
              <label>단건 수거함 수</label>
              <div className="wp-seg">
                {[1, 2].map((n) => (
                  <button key={n} type="button" className={toteCount === n ? 'is-on' : ''} data-testid={`tote-count-${n}`} onClick={() => set({ singleToteCount: n })}>
                    {n}개
                  </button>
                ))}
              </div>
            </div>
            <div className="wp-field">
              <label>수거함 1개 용량</label>
              <Stepper value={prefs.singleToteCapacity} min={10} max={500} step={10} testId="tote-capacity" unit="개" onChange={(v) => set({ singleToteCapacity: v })} />
            </div>
          </div>
        )}

        {hasTop && (
          <div className="wp-field">
            <label>상단 빈 1개 수량 한도 (넘으면 경고만 표시)</label>
            <div className="wp-stepper">
              <button type="button" className={`wp-chip${prefs.binCapacity === null ? ' is-on' : ''}`} data-testid="bin-cap-none" onClick={() => set({ binCapacity: null })}>
                제한 없음
              </button>
              <button type="button" className={`wp-chip${prefs.binCapacity !== null ? ' is-on' : ''}`} data-testid="bin-cap-limit" onClick={() => set({ binCapacity: prefs.binCapacity ?? 5 })}>
                한도 설정
              </button>
              {prefs.binCapacity !== null && (
                <Stepper value={prefs.binCapacity} min={1} max={99} testId="bin-capacity" unit="개" onChange={(v) => set({ binCapacity: v })} />
              )}
            </div>
          </div>
        )}
      </div>

      <div className="wp-panel-col" style={{ display: 'flex', flexDirection: 'column' }}>
        <div className="wp-label">{adapter.kind === 'mock' ? '예상 작업량 (Mock)' : '예상 작업량'}</div>
        <div className="wp-preview" data-testid="start-preview">
          <div>
            <span>합포장 송장</span>
            <b>{preview ? preview.invoices : '-'}</b>
          </div>
          <div>
            <span>상품 종류</span>
            <b>{preview ? preview.products : '-'}</b>
          </div>
          <div>
            <span>하단 단건 수량</span>
            <b>{preview ? preview.singles : '-'}</b>
          </div>
          <div>
            <span>방문 위치(정지점)</span>
            <b>{preview ? preview.stops : '-'}</b>
          </div>
        </div>
        {preview && preview.overCapacityInvoices > 0 && (
          <div className="wp-note is-warn">상단 빈 한도를 넘는 주문이 {preview.overCapacityInvoices}건 있습니다. (경고만, 진행 가능)</div>
        )}
        {previewError && <div className="wp-note is-warn">{previewError}</div>}
        <div className="wp-note" style={{ marginTop: 6 }}>
          {adapter.kind === 'mock'
            ? '서버가 미리 마킹한 송장 번호를 입력하면 빈이 자동 배정됩니다. 이 화면은 Mock 데이터로 동작합니다.'
            : '마킹 번호는 1~30, 31~60처럼 고르고, 출력된 시작번호와 끝번호를 확인하면 그 구간이 카트 빈에 자동 배정됩니다.'}
        </div>
        <div style={{ flex: 1 }} />
        <button
          type="button"
          className="wp-btn is-primary"
          data-testid="start-button"
          disabled={
            busy ||
            !rangeOk ||
            !preview ||
            (preview.invoices === 0 && preview.singles === 0) ||
            (prefs.workKind === 'pdf' && !prefs.pdfFileId) ||
            (prefs.workKind === 'vendor' && !prefs.vendorName) ||
            (prefs.workKind === 'range' && !prefs.markRangeKey)
          }
          onClick={() => {
            window.localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
            onStart(request);
          }}
          style={{ height: 60, fontSize: 22, flex: 'none' }}
        >
          {busy ? '시작하는 중…' : '작업 시작'}
        </button>
      </div>
    </div>
  );
}
