'use client';

import { useEffect, useState } from 'react';
import PageHeader from '@/components/ui/page-header';
import { Card } from '@/components/Card';
import { Alert } from '@/components/Alert';
import { getLive, liveStreamUrl, type LiveBatch, type WarehouseLive } from '@/lib/picking/pc-api';

const BIN_COLOR: Record<string, string> = {
  idle: '#e5e7eb',
  lit: '#f59e0b',
  done: '#16a34a',
  held: '#dc2626',
};

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <Card title={label}>
      <div style={{ fontSize: 28, fontWeight: 700 }}>{value}</div>
    </Card>
  );
}

function BatchCard({ batch }: { batch: LiveBatch }) {
  const mark =
    batch.markStart != null && batch.markEnd != null ? `${batch.markStart}~${batch.markEnd}` : '-';
  return (
    <div style={{ border: '1px solid #e5e7eb', borderRadius: 8, padding: 12, marginBottom: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <strong>
          카트 {batch.cartId} · {batch.batchNo || batch.batchId}
        </strong>
        <span>{batch.stageLabel}</span>
      </div>
      <p style={{ margin: '8px 0' }}>
        작업자 {batch.worker || '-'} · 마킹 {mark} · 상품 {batch.productIndex.current}/{batch.productIndex.total} ·
        투입 {batch.progress.doneUnits}/{batch.progress.totalUnits}
      </p>
      {batch.productName ? (
        <p style={{ margin: '0 0 8px' }}>
          현재 {batch.productName} · {batch.barcode} · {batch.location || '-'}
        </p>
      ) : null}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
        {batch.bins.map((bin) => (
          <span
            key={bin.no}
            title={`빈 ${bin.no} · 마킹 ${bin.markNo ?? '-'}`}
            style={{
              width: 28,
              height: 28,
              borderRadius: 4,
              background: BIN_COLOR[bin.status] || '#e5e7eb',
              color: bin.status === 'idle' ? '#111' : '#fff',
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 11,
              fontWeight: 700,
            }}
          >
            {bin.no}
          </span>
        ))}
      </div>
      {batch.totes.length > 0 && (
        <p style={{ margin: '8px 0 0' }}>
          수거함 {batch.totes.map((tote) => `${tote.label} ${tote.filled}/${tote.capacity}`).join(' · ')}
        </p>
      )}
    </div>
  );
}

export default function WarehouseLivePage() {
  const [live, setLive] = useState<WarehouseLive | null>(null);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let closed = false;
    void getLive()
      .then((data) => {
        if (!closed) setLive(data);
      })
      .catch((err: Error) => {
        if (!closed) setError(err.message);
      });

    const source = new EventSource(liveStreamUrl());
    source.addEventListener('live', (event) => {
      try {
        setLive(JSON.parse((event as MessageEvent).data) as WarehouseLive);
        setConnected(true);
        setError('');
      } catch {
        setError('진행 현황을 읽지 못했습니다.');
      }
    });
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);
    return () => {
      closed = true;
      source.close();
    };
  }, []);

  const outbound = live?.outbound;
  const reverse = live?.reverse;

  return (
    <div>
      <PageHeader
        title="창고 진행 현황"
        subtitle="출고 준비, 태블릿 피킹, 단건 역발행이 바뀔 때마다 바로 갱신됩니다."
        actions={<span data-testid="live-status">{connected ? '실시간 연결됨' : '연결 확인 중'}</span>}
      />

      {error && (
        <Alert type="error" onClose={() => setError('')}>
          {error}
        </Alert>
      )}

      <div
        data-testid="live-stats"
        style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 12, marginBottom: 16 }}
      >
        <Stat label="미처리 합포장" value={outbound?.comboOpen ?? '-'} />
        <Stat label="피킹 중 합포장" value={outbound?.comboAssigned ?? '-'} />
        <Stat label="피킹 완료 합포장" value={outbound?.comboPicked ?? '-'} />
        <Stat label="마킹된 합포장" value={outbound?.markedOpen ?? '-'} />
        <Stat label="긴급 미처리" value={outbound?.urgentOpen ?? outbound?.urgentOrders ?? '-'} />
        <Stat label="미처리 단건" value={outbound?.singleOpen ?? '-'} />
        <Stat label="수거된 단건" value={outbound?.singlePicked ?? '-'} />
        <Stat label="역발행 대기" value={reverse?.pendingCount ?? '-'} />
        <Stat label="역발행 완료" value={reverse?.issuedCount ?? '-'} />
        <Stat label="확인 필요" value={outbound?.gaps?.openCount ?? '-'} />
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr', gap: 16 }}>
        <Card title={`태블릿 피킹 ${live?.picking.activeCount ?? 0}건`}>
          {(live?.picking.batches ?? []).length === 0 ? (
            <p>진행 중인 태블릿 작업이 없습니다.</p>
          ) : (
            live?.picking.batches.map((batch) => <BatchCard key={batch.batchId} batch={batch} />)
          )}
        </Card>

        <div>
          <Card title="단건 역발행">
            <p>
              대기 {reverse?.pendingCount ?? 0} · 처리 중 {reverse?.claimedCount ?? 0} · 완료 {reverse?.issuedCount ?? 0}
            </p>
            <table style={{ width: '100%' }} data-testid="live-reverse-table">
              <thead>
                <tr>
                  <th>송장</th>
                  <th>상품</th>
                  <th>상태</th>
                </tr>
              </thead>
              <tbody>
                {(reverse?.claimed ?? []).map((item) => (
                  <tr key={`c-${item.invoiceNo}`}>
                    <td>{item.invoiceNo}</td>
                    <td>{item.name || '-'}</td>
                    <td>처리 중</td>
                  </tr>
                ))}
                {(reverse?.pending ?? []).slice(0, 8).map((item) => (
                  <tr key={`p-${item.invoiceNo}`}>
                    <td>{item.invoiceNo}</td>
                    <td>{item.name || '-'}</td>
                    <td>대기</td>
                  </tr>
                ))}
                {(reverse?.issued ?? []).slice(0, 5).map((item) => (
                  <tr key={`i-${item.invoiceNo}`}>
                    <td>{item.invoiceNo}</td>
                    <td>{item.name || '-'}</td>
                    <td>완료</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          <Card title="최근 작업" style={{ marginTop: 16 }}>
            <ul data-testid="live-events" style={{ margin: 0, paddingLeft: 18 }}>
              {(live?.events ?? []).length === 0 ? <li>아직 작업 기록이 없습니다.</li> : null}
              {(live?.events ?? []).map((event) => (
                <li key={`${event.createdAt}-${event.message}`}>
                  {event.createdAt.replace('T', ' ')} · {event.message}
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </div>
  );
}
