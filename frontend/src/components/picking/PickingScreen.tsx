'use client';

import { useEffect, useState } from 'react';
import type { ScanFeedback } from '@/lib/picking/usePicking';
import type { DestinationRef, HandoffPart, PickingSnapshot } from '@/lib/picking/types';
import { PICK_MODE_LABEL } from '@/lib/picking/types';
import { Confirm, HoldDialog } from './dialogs';
import { BinGrid, ToteRow } from './PickingGrid';
import { RouteGuide } from './RouteGuide';

export interface PickingActions {
  touch: (ref: DestinationRef) => void;
  undo: (ref: DestinationRef) => void;
  hold: (destinations: DestinationRef[], pickedQty: number, reason: string) => void;
}

/** 스캔 결과 안내는 잠깐만 보여주고 단계 안내로 돌아간다. */
function useFlash(scanFeedback: ScanFeedback | null) {
  const [visible, setVisible] = useState<ScanFeedback | null>(null);
  useEffect(() => {
    if (!scanFeedback) return;
    setVisible(scanFeedback);
    const t = setTimeout(() => setVisible(null), 2600);
    return () => clearTimeout(t);
  }, [scanFeedback]);
  return visible;
}

export function PickingBody({
  snap,
  transition,
  locked,
  busy,
  showTails,
  scanFeedback,
  actions,
  onDialogChange,
}: {
  snap: PickingSnapshot;
  transition: { productName: string } | null;
  locked: boolean;
  busy: boolean;
  showTails: boolean;
  scanFeedback: ScanFeedback | null;
  actions: PickingActions;
  onDialogChange: (open: boolean) => void;
}) {
  const [holdOpen, setHoldOpen] = useState(false);
  const [undoTarget, setUndoTarget] = useState<DestinationRef | null>(null);
  const [hint, setHint] = useState<string | null>(null);
  const flash = useFlash(scanFeedback);

  const dialogOpen = holdOpen || undoTarget !== null;
  useEffect(() => {
    onDialogChange(dialogOpen);
  }, [dialogOpen, onDialogChange]);

  useEffect(() => {
    if (!hint) return;
    const t = setTimeout(() => setHint(null), 3000);
    return () => clearTimeout(t);
  }, [hint]);

  const product = snap.product;
  const hasBins = snap.bins.length > 0;
  const active = snap.stage === 'active';
  const doneCount = [...snap.bins, ...snap.totes].filter((d) => d.status === 'done').length;
  const { progress } = snap;
  const pct = (n: number) => (progress.total > 0 ? Math.min(100, (n / progress.total) * 100) : 0);
  const litBin = snap.bins.some((bin) => bin.status === 'lit');
  const litTote = snap.totes.some((tote) => tote.status === 'lit');

  let guide = active
    ? litBin && litTote
      ? '점등된 빈 또는 수거함에 상품을 넣고 터치하세요.'
      : litTote
        ? '점등된 수거함에 상품을 넣고 터치하세요.'
        : '점등된 빈에 상품을 넣고 터치하세요.'
    : '상품 바코드를 스캔하세요.';
  let guideTone = '';
  if (hint) {
    guide = hint;
    guideTone = 'is-warn';
  } else if (flash) {
    guide = flash.text;
    guideTone = flash.kind === 'ok' ? 'is-ok' : flash.kind === 'warn' ? 'is-warn' : 'is-error';
  }

  const undoLabel =
    undoTarget?.type === 'bin' ? `${String(undoTarget.id).padStart(2, '0')}번 빈` : undoTarget ? `단건 수거함 ${snap.totes.find((t) => t.id === undoTarget.id)?.label ?? ''}` : '';

  return (
    <>
      <div key={product?.sku ?? 'none'} className="wp-slide" data-testid="picking-body" data-stage={snap.stage}>
        <div className="wp-card" data-testid="product-card">
          <div className="wp-card-left">
            <div className="wp-loc" data-testid="product-location">
              LOCATION {product?.recommendedLocation?.trim() || '로케이션 없음'}
              {product && product.locations.length > 1 && (
                <>
                  <span className="wp-loc-rec">동선 추천</span>
                  <span className="wp-loc-alt" data-testid="product-alt-locations">
                    다른 위치 {product.locations.filter((l) => l !== product.recommendedLocation).join(' · ')}
                  </span>
                </>
              )}
            </div>
            <div className="wp-name" data-testid="product-name">
              {product?.name}
            </div>
            <div className="wp-sku">SKU {product?.sku}</div>
          </div>
          <div className="wp-total">
            <div className="wp-total-label">총 피킹 수량</div>
            <div className="wp-total-value" data-testid="total-qty">
              {progress.total}개
            </div>
          </div>
          {transition && (
            <div className="wp-complete" data-testid="transition-banner">
              <span>✓ 이 상품 완료</span>
              <small>{snap.next ? '다음 상품으로 이동합니다' : '모든 상품이 끝났습니다'}</small>
            </div>
          )}
        </div>

        <RouteGuide snap={snap} />

        {hasBins && (
          <>
            <div className="wp-section">
              <span>상단 송장별 피킹 빈</span>
              <span className="wp-section-sub" data-testid="top-sub">
                {snap.bins.length} BINS · 상단 {progress.topDone}/{progress.topTotal}
              </span>
            </div>
            <BinGrid
              bins={snap.bins}
              columns={snap.cart.columns}
              showTails={showTails}
              onTouch={(ref) => !locked && actions.touch(ref)}
              onUndo={(ref) => !locked && setUndoTarget(ref)}
            />
          </>
        )}

        <ToteRow
          totes={snap.totes}
          large={!hasBins}
          onTouch={(ref) => !locked && actions.touch(ref)}
          onUndo={(ref) => !locked && setUndoTarget(ref)}
        />

        <div className="wp-progress">
          <div className="wp-progress-head">
            <span>투입 진행률</span>
            <span className="wp-progress-val" data-testid="progress-text">
              {progress.done} / {progress.total}개
              {progress.held > 0 && <span className="wp-progress-held">보류 {progress.held}</span>}
            </span>
          </div>
          <div className="wp-bar" role="progressbar" aria-valuenow={progress.done} aria-valuemax={progress.total}>
            <div className="wp-bar-fill" style={{ width: `${pct(progress.done)}%` }} data-testid="progress-fill" />
            <div className="wp-bar-held" style={{ width: `${pct(progress.held)}%` }} />
          </div>
        </div>
      </div>

      <div className="wp-footer">
        <button
          type="button"
          className="wp-foot-btn"
          data-testid="undo-button"
          disabled={locked || doneCount === 0}
          onClick={() => setHint('취소할 빈을 터치하세요. (완료로 표시된 빈)')}
        >
          투입 취소
        </button>
        <div className={`wp-guide ${guideTone}`} data-testid="guide" aria-live="polite">
          {guide}
          {busy && <span className="wp-saving">저장 중…</span>}
        </div>
        <button type="button" className="wp-foot-btn" data-testid="hold-button" disabled={locked || !active} onClick={() => setHoldOpen(true)}>
          결품 / 보류
        </button>
      </div>

      {holdOpen && <HoldDialog snapshot={snap} onClose={() => setHoldOpen(false)} onSubmit={actions.hold} />}
      {undoTarget && (
        <Confirm
          title={`${undoLabel} 투입을 취소할까요?`}
          desc="취소하면 해당 빈이 다시 점등됩니다."
          confirmLabel="투입 취소"
          tone="warn"
          onConfirm={() => actions.undo(undoTarget)}
          onClose={() => setUndoTarget(null)}
        />
      )}
    </>
  );
}

export function PrintGate({ snap, busy, onBegin }: { snap: PickingSnapshot; busy: boolean; onBegin: () => void }) {
  const printing = snap.stage === 'printing';
  const noLabels = snap.print.total === 0;
  const hasEmptyBins = snap.bins.some((bin) => bin.markNo == null);
  const pct = snap.print.total > 0 ? (snap.print.done / snap.print.total) * 100 : 100;
  return (
    <div className="wp-center" data-testid="print-gate" data-stage={snap.stage}>
      <div className="wp-muted">
        배치 {snap.cart.batchNo} · {PICK_MODE_LABEL[snap.cart.mode]}
        {snap.cart.markStart != null && snap.cart.markEnd != null
          ? ` · 마킹 ${snap.cart.markStart}~${snap.cart.markEnd}`
          : ''}
      </div>
      <div className="wp-big" data-testid="print-title">
        {printing ? '합포장 라벨 출력 중' : noLabels ? '출력할 합포장 라벨이 없습니다' : '마킹 송장을 빈에 꽂으세요'}
      </div>
      {!noLabels && (
        <>
          <div className="wp-bar" role="progressbar" aria-valuenow={snap.print.done} aria-valuemax={snap.print.total}>
            <div className="wp-bar-fill" style={{ width: `${pct}%` }} />
          </div>
          <div data-testid="print-count" style={{ fontSize: 20 }}>
            {printing ? `${snap.print.done} / ${snap.print.total}장` : `꽂을 송장 ${snap.print.total}장`}
          </div>
        </>
      )}
      <div className="wp-note" style={{ maxWidth: 620 }}>
        {printing
          ? 'PC에서 합포장 라벨을 출력한 뒤 출력 완료를 누르면 시작할 수 있습니다.'
          : noLabels
            ? '단건만 모드입니다. 하단 수거함만 사용합니다.'
            : hasEmptyBins
              ? 'PC에서 출력한 송장을 마킹 번호와 같은 빈에 꽂고, 다른 업체·차수 번호의 빈은 비워 두세요.'
              : 'PC에서 출력한 마킹 송장을 빈에 꽂은 뒤 피킹을 시작하세요.'}
      </div>
      <button type="button" className="wp-btn is-primary" data-testid="begin-button" style={{ flex: 'none', width: 320, height: 64, fontSize: 22 }} disabled={printing || busy} onClick={onBegin}>
        {printing ? '출력 중…' : '피킹 시작'}
      </button>
    </div>
  );
}

export function DoneBody({
  snap,
  busy,
  onHandoff,
  onClose,
}: {
  snap: PickingSnapshot;
  busy: boolean;
  onHandoff: (part: HandoffPart) => void;
  onClose: () => void;
}) {
  const needTop = snap.cart.binCount > 0;
  const needBottom = snap.cart.singleToteCount > 0;
  const allHanded = (!needTop || snap.handedOff.top) && (!needBottom || snap.handedOff.bottom);
  const filled = snap.totes.reduce((acc, t) => acc + t.filled, 0);
  const [confirmClose, setConfirmClose] = useState(false);
  return (
    <div className="wp-center" data-testid="done-screen">
      <div className="wp-big">피킹 완료</div>
      <div className="wp-stats" data-testid="done-stats">
        <div>
          <b>{snap.summary.products}</b>
          <span>상품 종류</span>
        </div>
        <div>
          <b data-testid="done-units">{snap.summary.doneUnits}</b>
          <span>투입 수량</span>
        </div>
        <div>
          <b data-testid="done-held">{snap.summary.heldUnits}</b>
          <span>보류 수량{snap.summary.heldInvoices > 0 ? ` (송장 ${snap.summary.heldInvoices})` : ''}</span>
        </div>
        {needBottom && (
          <div>
            <b>{filled}</b>
            <span>단건 수거 합계</span>
          </div>
        )}
      </div>
      <div className="wp-handoff">
        {needTop && (
          <button type="button" className={`wp-btn ${snap.handedOff.top ? '' : 'is-primary'}`} data-testid="handoff-top" disabled={busy || snap.handedOff.top} onClick={() => onHandoff('top')}>
            {snap.handedOff.top ? '✓ 상단 합포장 인계됨' : '상단 합포장 인계 완료'}
          </button>
        )}
        {needBottom && (
          <button type="button" className={`wp-btn ${snap.handedOff.bottom ? '' : 'is-blue'}`} data-testid="handoff-bottom" disabled={busy || snap.handedOff.bottom} onClick={() => onHandoff('bottom')}>
            {snap.handedOff.bottom ? '✓ 하단 단건 인계됨' : '하단 단건 인계 완료'}
          </button>
        )}
      </div>
      <div className="wp-note">
        {needTop && '합포장은 카트째 분류·출고 작업으로 넘기고, '}
        {needBottom && '단건 수거함은 역발행 작업으로 넘깁니다.'}
      </div>
      <button
        type="button"
        className="wp-btn"
        data-testid="new-batch"
        style={{ flex: 'none', width: 320, height: 54 }}
        disabled={busy}
        onClick={() => (allHanded ? onClose() : setConfirmClose(true))}
      >
        새 작업 시작
      </button>
      {confirmClose && (
        <Confirm
          title="인계 전에 새 작업을 시작할까요?"
          desc="아직 인계 완료를 누르지 않은 구역이 있습니다."
          confirmLabel="그래도 새 작업"
          tone="warn"
          onConfirm={onClose}
          onClose={() => setConfirmClose(false)}
        />
      )}
    </div>
  );
}
