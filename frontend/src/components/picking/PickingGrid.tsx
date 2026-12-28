'use client';

import type { BinState, DestinationRef, ToteState } from '@/lib/picking/types';

const pad = (n: number) => String(n).padStart(2, '0');

export function BinTile({
  bin,
  showTail,
  onTouch,
  onUndo,
}: {
  bin: BinState;
  showTail: boolean;
  onTouch: (ref: DestinationRef) => void;
  onUndo: (ref: DestinationRef) => void;
}) {
  const ref: DestinationRef = { type: 'bin', id: bin.no };
  const empty = bin.markNo == null;
  const interactive = !empty && (bin.status === 'lit' || bin.status === 'done');
  const value =
    empty ? '비움' : bin.status === 'lit' ? bin.target : bin.status === 'done' ? '✓ 완료' : bin.status === 'held' ? '보류' : '-';

  return (
    <button
      type="button"
      className={`wp-bin is-${bin.status}${empty ? ' is-empty' : ''}`}
      data-testid={`bin-${bin.no}`}
      data-status={empty ? 'empty' : bin.status}
      data-target={bin.target}
      aria-label={
        empty
          ? `${bin.no}번 빈 비움`
          : `${bin.markNo}번 송장 ${bin.no}번 빈 ${bin.status === 'lit' ? `${bin.target}개 넣기` : bin.status}`
      }
      disabled={!interactive}
      onClick={() => (bin.status === 'lit' ? onTouch(ref) : bin.status === 'done' ? onUndo(ref) : undefined)}
    >
      <span className="wp-bin-no">{empty ? '빈칸' : pad(bin.markNo)}</span>
      <span className="wp-bin-val">{value}</span>
      {bin.status === 'lit' && bin.urgent && <span className="wp-badge is-urgent">★</span>}
      {bin.status === 'lit' && bin.overCapacity && <span className="wp-badge is-over" style={{ right: bin.urgent ? 22 : 7 }}>!</span>}
      {showTail && bin.invoiceTail && <span className="wp-bin-tail">#{bin.invoiceTail}</span>}
    </button>
  );
}

export function BinGrid({
  bins,
  columns,
  showTails,
  onTouch,
  onUndo,
}: {
  bins: BinState[];
  columns: number;
  showTails: boolean;
  onTouch: (ref: DestinationRef) => void;
  onUndo: (ref: DestinationRef) => void;
}) {
  const cols = Math.min(columns, Math.max(bins.length, 1));
  const rows = Math.max(1, Math.ceil(bins.length / cols));
  const dense = bins.length > 30;
  return (
    <div
      className={`wp-grid${dense ? ' is-dense' : ''}`}
      data-testid="bin-grid"
      style={{
        gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
        gridTemplateRows: `repeat(${rows}, minmax(0, ${dense ? 52 : 84}px))`,
        alignContent: 'start',
      }}
    >
      {bins.map((bin) => (
        <BinTile key={bin.no} bin={bin} showTail={showTails} onTouch={onTouch} onUndo={onUndo} />
      ))}
    </div>
  );
}

export function ToteRow({
  totes,
  large,
  onTouch,
  onUndo,
}: {
  totes: ToteState[];
  large: boolean;
  onTouch: (ref: DestinationRef) => void;
  onUndo: (ref: DestinationRef) => void;
}) {
  if (totes.length === 0) return null;
  return (
    <div className={`wp-totes${large ? ' is-large' : ''}`} data-testid="tote-row">
      {totes.map((tote) => {
        const ref: DestinationRef = { type: 'tote', id: tote.id };
        const interactive = tote.status === 'lit' || tote.status === 'done';
        const full = tote.capacity > 0 ? tote.filled / tote.capacity : 0;
        const value =
          tote.status === 'lit' ? `${tote.target}개` : tote.status === 'done' ? '✓ 완료' : tote.status === 'held' ? '보류' : '-';
        return (
          <button
            key={tote.id}
            type="button"
            className={`wp-tote is-${tote.status}${full >= 0.9 ? ' is-near-full' : ''}`}
            data-testid={`tote-${tote.label}`}
            data-status={tote.status}
            data-target={tote.target}
            aria-label={`단건 수거함 ${tote.label} ${tote.status === 'lit' ? `${tote.target}개 넣기` : tote.status}`}
            disabled={!interactive}
            onClick={() => (tote.status === 'lit' ? onTouch(ref) : tote.status === 'done' ? onUndo(ref) : undefined)}
          >
            <div>
              <div className="wp-tote-title">{totes.length > 1 ? `단건 수거함 ${tote.label}` : '하단 단건 수거함'}</div>
              <div className="wp-tote-sub" data-testid={`tote-${tote.label}-filled`}>
                역발행 전용 · 누적 {tote.filled}/{tote.capacity}
              </div>
            </div>
            <div className="wp-tote-qty">{value}</div>
            <div className="wp-tote-fill" style={{ width: `${Math.min(100, full * 100)}%` }} />
          </button>
        );
      })}
    </div>
  );
}
