'use client';

import { useEffect, useState } from 'react';
import { MOCK_WRONG_BARCODE } from '@/lib/picking/mock-data';
import { mockControl } from '@/lib/picking/mock-adapter';
import type { PickingSnapshot } from '@/lib/picking/types';

/** Mock 검토용 도구. 실제 스캐너 없이 스캔·실패·지연을 재현한다. (한 줄, 화면을 가리지 않음) */
export function DevPanel({ snapshot, onScan }: { snapshot: PickingSnapshot | null; onScan: (code: string) => void }) {
  const [, force] = useState(0);
  useEffect(() => {
    const t = setInterval(() => force((n) => n + 1), 500);
    return () => clearInterval(t);
  }, []);

  const barcode = snapshot?.product?.barcode;
  return (
    <div className="wp-dev" data-testid="dev-panel">
      <h3>DEV</h3>
      <button type="button" data-testid="dev-scan-ok" disabled={!barcode} onClick={() => barcode && onScan(barcode)}>
        스캔(정상)
      </button>
      <button type="button" data-testid="dev-scan-wrong" onClick={() => onScan(MOCK_WRONG_BARCODE)}>
        스캔(오스캔)
      </button>
      <button type="button" data-testid="dev-fail-before" onClick={() => (mockControl.failNext = 'before')}>
        다음 저장 실패(전송 전)
      </button>
      <button type="button" data-testid="dev-fail-after" onClick={() => (mockControl.failNext = 'after')}>
        다음 저장 실패(응답 유실)
      </button>
      <button type="button" onClick={() => (mockControl.latencyMs = mockControl.latencyMs > 300 ? 120 : 1200)}>
        지연 {mockControl.latencyMs}ms
      </button>
      <button
        type="button"
        data-testid="dev-reset"
        onClick={() => {
          window.localStorage.removeItem('wp_mock_batch_v1');
          window.localStorage.removeItem('wp_active_batch');
          window.location.reload();
        }}
      >
        초기화
      </button>
      <span className="wp-dev-info">
        서버 처리 스캔 {mockControl.calls.scan} · 투입 {mockControl.calls.put} · 취소 {mockControl.calls.undo} · 보류 {mockControl.calls.hold}
        {mockControl.failNext ? ` · 실패 대기: ${mockControl.failNext}` : ''}
      </span>
    </div>
  );
}
