'use client';

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { domesticLabelPdfUrl, getDomesticShipment, type DomesticShipment } from '@/lib/api';

function parseApiError(err: unknown): string {
  if (err instanceof Error) {
    try {
      const parsed = JSON.parse(err.message);
      if (typeof parsed?.detail === 'string') return parsed.detail;
    } catch {
      /* ignore */
    }
    return err.message;
  }
  return String(err);
}

export default function DomesticPrintPage() {
  const { id } = useParams<{ id: string }>();
  const [item, setItem] = useState<DomesticShipment | null>(null);
  const [pdfUrl, setPdfUrl] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [viaBotLink, setViaBotLink] = useState(false);

  useEffect(() => {
    // 배송봇이 채팅으로 보낸 링크(?g=)는 로그인 없이 이 송장 한 건만 열린다. 없으면 로그인 세션을 쓴다.
    const grant = new URLSearchParams(window.location.search).get('g') || '';
    const token = grant || localStorage.getItem('token') || '';
    const shipmentId = Number(id);
    setViaBotLink(Boolean(grant));
    if (!token || !shipmentId) {
      setError(token ? '접수 번호가 없습니다.' : '로그인이 필요합니다.');
      setLoading(false);
      return;
    }
    setPdfUrl(domesticLabelPdfUrl(token, shipmentId));
    getDomesticShipment(token, shipmentId)
      .then(setItem)
      .catch((err) => setError(parseApiError(err)))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) return <p style={{ padding: '2rem', textAlign: 'center' }}>송장을 불러오는 중...</p>;
  if (error || !item || !pdfUrl) {
    return (
      <div style={{ padding: '2rem', textAlign: 'center' }}>
        <p style={{ color: '#b91c1c' }}>{error || '송장을 찾을 수 없습니다.'}</p>
        <a href="/domestic-shipping-list">← 접수목록 (로그인 필요)</a>
      </div>
    );
  }

  return (
    <div style={{ height: '100vh', display: 'flex', flexDirection: 'column' }}>
      <div style={{ background: '#111827', color: '#d1d5db', padding: '8px 16px', fontSize: 13 }}>
        {viaBotLink ? null : <a href="/domestic-shipping-list" style={{ color: '#d1d5db' }}>← 접수목록</a>}
        <span style={{ marginLeft: viaBotLink ? 0 : 12 }}>
          {item.tracking_no || item.order_no} · {item.print_sender_name}
        </span>
      </div>
      <iframe title="국내 출고 송장" src={pdfUrl} style={{ flex: 1, width: '100%', border: 'none', background: '#fff' }} />
    </div>
  );
}
