'use client';

import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { destKey, type DestinationRef, type PickingSnapshot } from '@/lib/picking/types';

export function Overlay({ children, onClose }: { children: ReactNode; onClose?: () => void }) {
  return (
    <div
      className="wp-overlay"
      data-testid="dialog-overlay"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      {children}
    </div>
  );
}

export function Confirm({
  title,
  desc,
  confirmLabel,
  tone = 'primary',
  onConfirm,
  onClose,
}: {
  title: string;
  desc?: string;
  confirmLabel: string;
  tone?: 'primary' | 'warn';
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Overlay onClose={onClose}>
      <div className="wp-dialog" role="dialog" aria-label={title} style={{ width: 460 }} data-testid="confirm-dialog">
        <h2>{title}</h2>
        {desc && <div className="wp-dialog-desc">{desc}</div>}
        <div className="wp-dialog-actions">
          <button type="button" className="wp-btn" onClick={onClose}>
            닫기
          </button>
          <button
            type="button"
            className={`wp-btn ${tone === 'warn' ? 'is-warn' : 'is-primary'}`}
            data-testid="confirm-ok"
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </Overlay>
  );
}

interface HoldItem {
  ref: DestinationRef;
  key: string;
  label: string;
  qty: number;
  isTote: boolean;
  urgent: boolean;
  no: number;
}

const REASONS = ['결품(재고 없음)', '파손/불량', '위치 확인 불가', '기타'];

/** 결품/보류: 어느 목적지를 보류할지는 작업자가 정한다. 추천은 단건 수거함 → 뒤 번호 순. */
export function HoldDialog({
  snapshot,
  onSubmit,
  onClose,
}: {
  snapshot: PickingSnapshot;
  onSubmit: (destinations: DestinationRef[], pickedQty: number, reason: string) => void;
  onClose: () => void;
}) {
  const items = useMemo<HoldItem[]>(() => {
    const totes: HoldItem[] = snapshot.totes
      .filter((t) => t.status === 'lit')
      .map((t) => {
        const ref: DestinationRef = { type: 'tote', id: t.id };
        return {
          ref,
          key: destKey(ref),
          label: snapshot.totes.length > 1 ? `단건 수거함 ${t.label}` : '하단 단건 수거함',
          qty: t.target,
          isTote: true,
          urgent: false,
          no: 0,
        };
      });
    const bins: HoldItem[] = snapshot.bins
      .filter((b) => b.status === 'lit')
      .map((b) => {
        const ref: DestinationRef = { type: 'bin', id: b.no };
        return {
          ref,
          key: destKey(ref),
          label: `${String(b.no).padStart(2, '0')}번 빈${b.urgent ? ' ★긴급' : ''}`,
          qty: b.target,
          isTote: false,
          urgent: Boolean(b.urgent),
          no: b.no,
        };
      });
    return [...totes, ...bins];
  }, [snapshot]);

  const total = items.reduce((acc, i) => acc + i.qty, 0);
  const [picked, setPicked] = useState(total);
  const [reason, setReason] = useState(REASONS[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [manual, setManual] = useState(false);

  const shortage = Math.max(0, total - picked);

  // 추천: 부족 수량만큼 단건 → 일반 빈(뒤 번호부터) → 긴급 빈 순으로 선택
  useEffect(() => {
    if (manual) return;
    const order = [...items].sort((a, b) => {
      if (a.isTote !== b.isTote) return a.isTote ? -1 : 1;
      if (a.urgent !== b.urgent) return a.urgent ? 1 : -1;
      return b.no - a.no;
    });
    const next = new Set<string>();
    let sum = 0;
    for (const item of order) {
      if (sum >= shortage) break;
      next.add(item.key);
      sum += item.qty;
    }
    setSelected(next);
  }, [items, shortage, manual]);

  const selectedSum = items.filter((i) => selected.has(i.key)).reduce((acc, i) => acc + i.qty, 0);

  const toggle = (key: string) => {
    setManual(true);
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <Overlay onClose={onClose}>
      <div className="wp-dialog" role="dialog" aria-label="결품 / 보류" data-testid="hold-dialog">
        <h2>결품 / 보류</h2>
        <div className="wp-dialog-desc">
          실제로 집은 수량을 입력하면 부족한 만큼 보류할 목적지를 추천합니다. 보류한 주문은 보류 목록에 남습니다.
        </div>

        <div className="wp-dialog-scroll">
        <div className="wp-field">
          <label>실제로 집은 수량 (필요 {total}개)</label>
          <div className="wp-stepper">
            <button type="button" className="wp-step-btn" aria-label="수량 감소" onClick={() => setPicked((v) => Math.max(0, v - 1))}>
              −
            </button>
            <div className="wp-step-val" data-testid="hold-picked">
              {picked}
            </div>
            <button type="button" className="wp-step-btn" aria-label="수량 증가" onClick={() => setPicked((v) => Math.min(total, v + 1))}>
              +
            </button>
            <button type="button" className="wp-chip" onClick={() => setPicked(0)}>
              0개(전부 결품)
            </button>
          </div>
        </div>

        <div className="wp-field">
          <label>사유</label>
          <div className="wp-seg">
            {REASONS.map((r) => (
              <button key={r} type="button" className={r === reason ? 'is-on' : ''} onClick={() => setReason(r)} style={{ fontSize: 14 }}>
                {r}
              </button>
            ))}
          </div>
        </div>

        <div className="wp-field">
          <label>보류할 목적지 (부족 {shortage}개 / 선택 {selectedSum}개)</label>
          <div>
            {items.map((item) => (
              <button
                key={item.key}
                type="button"
                className={`wp-check${selected.has(item.key) ? ' is-on' : ''}`}
                data-testid={`hold-item-${item.key}`}
                onClick={() => toggle(item.key)}
                style={{ width: '100%' }}
              >
                <span className="wp-box">{selected.has(item.key) ? '✓' : ''}</span>
                <span>{item.label}</span>
                <span className="wp-check-qty">{item.qty}개</span>
              </button>
            ))}
          </div>
          {selected.size > 0 && selectedSum < shortage && (
            <div className="wp-note is-warn">선택한 합계가 부족 수량보다 적습니다. 그래도 보류할 수 있습니다.</div>
          )}
        </div>
        </div>

        <div className="wp-dialog-actions">
          <button type="button" className="wp-btn" onClick={onClose}>
            닫기
          </button>
          <button
            type="button"
            className="wp-btn is-warn"
            data-testid="hold-submit"
            disabled={selected.size === 0}
            onClick={() => {
              onSubmit(
                items.filter((i) => selected.has(i.key)).map((i) => i.ref),
                picked,
                reason,
              );
              onClose();
            }}
          >
            보류 처리 ({selected.size}곳)
          </button>
        </div>
      </div>
    </Overlay>
  );
}

export function MenuDialog({
  feedbackOn,
  onFeedback,
  showTails,
  onShowTails,
  canStopSingle,
  onStopSingle,
  onFullscreen,
  onSwitchWorker,
  showDevToggle,
  devOn,
  onDev,
  onClose,
}: {
  feedbackOn: boolean;
  onFeedback: (on: boolean) => void;
  showTails: boolean;
  onShowTails: (on: boolean) => void;
  canStopSingle: boolean;
  onStopSingle: () => void;
  onFullscreen: () => void;
  onSwitchWorker: () => void;
  showDevToggle: boolean;
  devOn: boolean;
  onDev: (on: boolean) => void;
  onClose: () => void;
}) {
  return (
    <Overlay onClose={onClose}>
      <div className="wp-dialog" role="dialog" aria-label="메뉴" style={{ width: 480 }} data-testid="menu-dialog">
        <h2>메뉴</h2>
        <div className="wp-dialog-desc">작업 환경을 바꿉니다.</div>
        <button type="button" className={`wp-check${feedbackOn ? ' is-on' : ''}`} style={{ width: '100%' }} data-testid="menu-feedback" onClick={() => onFeedback(!feedbackOn)}>
          <span className="wp-box">{feedbackOn ? '✓' : ''}</span>
          <span>터치 소리·진동</span>
        </button>
        <button type="button" className={`wp-check${showTails ? ' is-on' : ''}`} style={{ width: '100%' }} data-testid="menu-tails" onClick={() => onShowTails(!showTails)}>
          <span className="wp-box">{showTails ? '✓' : ''}</span>
          <span>빈에 송장 끝 4자리 표시</span>
        </button>
        {showDevToggle && (
          <button type="button" className={`wp-check${devOn ? ' is-on' : ''}`} style={{ width: '100%' }} data-testid="menu-dev" onClick={() => onDev(!devOn)}>
            <span className="wp-box">{devOn ? '✓' : ''}</span>
            <span>개발 도구 (Mock)</span>
          </button>
        )}
        <div className="wp-dialog-actions" style={{ flexWrap: 'wrap' }}>
          <button type="button" className="wp-btn is-small" onClick={onFullscreen}>
            전체화면
          </button>
          {canStopSingle && (
            <button type="button" className="wp-btn is-small is-warn" data-testid="menu-stop-single" onClick={onStopSingle}>
              단건 수거 중지
            </button>
          )}
          <button type="button" className="wp-btn is-small" data-testid="menu-switch-worker" onClick={onSwitchWorker}>
            작업자 전환
          </button>
        </div>
        <div className="wp-dialog-actions">
          <button type="button" className="wp-btn is-primary" onClick={onClose}>
            닫기
          </button>
        </div>
      </div>
    </Overlay>
  );
}
