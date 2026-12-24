'use client';

import { useCallback, useEffect, useState } from 'react';
import PageHeader from '@/components/ui/page-header';
import { Card } from '@/components/Card';
import { Alert } from '@/components/Alert';
import {
  completePrintJob,
  getDashboard,
  getOrders,
  getPrintJobs,
  printPdfUrl,
  registerUrgent,
  searchUrgent,
  uploadExcel,
  uploadPdf,
  type PrintJob,
  type UrgentCandidate,
  type WarehouseDashboard,
  type WarehouseOrder,
} from '@/lib/picking/pc-api';

export default function WarehouseDeskPage() {
  const [dashboard, setDashboard] = useState<WarehouseDashboard | null>(null);
  const [orders, setOrders] = useState<WarehouseOrder[]>([]);
  const [jobs, setJobs] = useState<PrintJob[]>([]);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [urgent, setUrgent] = useState({ name: '', phone: '', barcode: '', invoiceNo: '' });
  const [candidates, setCandidates] = useState<UrgentCandidate[]>([]);

  const refresh = useCallback(async () => {
    const [nextDashboard, nextOrders, nextJobs] = await Promise.all([getDashboard(), getOrders(), getPrintJobs()]);
    setDashboard(nextDashboard);
    setOrders(nextOrders.orders);
    setJobs(nextJobs.jobs);
  }, []);

  useEffect(() => {
    void refresh().catch((error: Error) => setMessage({ type: 'error', text: error.message }));
    const timer = window.setInterval(() => {
      void refresh().catch(() => {});
    }, 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const run = async (label: string, work: () => Promise<void>) => {
    setBusy(label);
    setMessage(null);
    try {
      await work();
      await refresh();
    } catch (error) {
      setMessage({ type: 'error', text: error instanceof Error ? error.message : '처리하지 못했습니다.' });
    } finally {
      setBusy('');
    }
  };

  return (
    <div>
      <PageHeader
        title="창고 출고 준비"
        subtitle="PC에서 주문 엑셀·송장 PDF·긴급 주문을 저장하면 태블릿 피킹이 같은 데이터를 사용합니다."
      />

      {message && (
        <Alert type={message.type} onClose={() => setMessage(null)}>
          {message.text}
        </Alert>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, minmax(0, 1fr))', gap: 12, marginBottom: 16 }}>
        {[
          ['미처리 주문', dashboard?.openOrders ?? '-'],
          ['긴급', dashboard?.urgentOrders ?? '-'],
          ['PDF 연결', dashboard?.pdfMatched ?? '-'],
          ['PDF 없음', dashboard?.missingPdf ?? '-'],
          ['출력 대기', dashboard?.pendingPrintJobs ?? '-'],
        ].map(([label, value]) => (
          <Card key={String(label)} title={String(label)}>
            <div style={{ fontSize: 28, fontWeight: 700 }}>{value}</div>
          </Card>
        ))}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <Card title="주문정보 엑셀 저장">
          <p>송장번호, 바코드, 상품명, 수량, 로케이션이 있는 엑셀을 저장합니다. 기존 입고 업로드와는 별도입니다.</p>
          <input
            data-testid="excel-input"
            type="file"
            accept=".xlsx,.xls,.csv"
            disabled={Boolean(busy)}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              void run('excel', async () => {
                const result = await uploadExcel(file);
                setMessage({
                  type: 'success',
                  text: `엑셀 저장 완료: 송장 ${result.invoices}건, 상품행 ${result.lines}건`,
                });
              });
              event.target.value = '';
            }}
          />
        </Card>

        <Card title="송장 PDF 저장">
          <p>이지어드민에서 받은 송장 PDF를 저장하고, 페이지의 송장번호로 주문과 연결합니다.</p>
          <input
            data-testid="pdf-input"
            type="file"
            accept="application/pdf"
            disabled={Boolean(busy)}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              void run('pdf', async () => {
                const result = await uploadPdf(file);
                setMessage({
                  type: 'success',
                  text: `PDF 저장 완료: ${result.pages}쪽, 주문 연결 ${result.matched}건, 미연결 ${result.unmatched}건`,
                });
              });
              event.target.value = '';
            }}
          />
        </Card>
      </div>

      <Card title="긴급·우선순위 등록" style={{ marginTop: 16 }}>
        <p>이름, 연락처, 바코드, 송장번호로 저장된 주문을 찾아 긴급으로 표시합니다. 태블릿 배치에서 앞 번호를 받습니다.</p>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }}>
          <input data-testid="urgent-name" placeholder="이름" value={urgent.name} onChange={(e) => setUrgent({ ...urgent, name: e.target.value })} />
          <input data-testid="urgent-phone" placeholder="연락처" value={urgent.phone} onChange={(e) => setUrgent({ ...urgent, phone: e.target.value })} />
          <input data-testid="urgent-barcode" placeholder="바코드" value={urgent.barcode} onChange={(e) => setUrgent({ ...urgent, barcode: e.target.value })} />
          <input data-testid="urgent-invoice" placeholder="송장번호" value={urgent.invoiceNo} onChange={(e) => setUrgent({ ...urgent, invoiceNo: e.target.value })} />
        </div>
        <button
          type="button"
          data-testid="urgent-search"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('search', async () => {
              const result = await searchUrgent(urgent);
              setCandidates(result.candidates);
              if (!result.candidates.length) setMessage({ type: 'error', text: '일치하는 미처리 주문이 없습니다.' });
            })
          }
          style={{ marginTop: 8 }}
        >
          주문 찾기
        </button>
        {candidates.length > 0 && (
          <table style={{ width: '100%', marginTop: 12 }}>
            <thead>
              <tr>
                <th>송장</th>
                <th>이름</th>
                <th>연락처</th>
                <th>일치</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((item) => (
                <tr key={item.invoiceNo}>
                  <td>{item.invoiceNo}</td>
                  <td>{item.recipientName || '-'}</td>
                  <td>{item.phone || '-'}</td>
                  <td>{item.reasons.join(', ')}</td>
                  <td>
                    <button
                      type="button"
                      data-testid={`urgent-register-${item.invoiceNo}`}
                      disabled={Boolean(busy) || item.urgent}
                      onClick={() =>
                        void run('urgent', async () => {
                          await registerUrgent({ ...urgent, invoiceNo: item.invoiceNo });
                          setCandidates([]);
                          setMessage({ type: 'success', text: `${item.invoiceNo} 긴급 등록 완료` });
                        })
                      }
                    >
                      {item.urgent ? '등록됨' : '긴급 등록'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="합포장 라벨 출력 대기" style={{ marginTop: 16 }}>
        <p>태블릿에서 배치를 시작하면 빈 번호가 찍힌 PDF가 여기에 나타납니다. 실제 프린터 전송은 승인 후에 연결합니다. 출력 확인 후 완료를 누르면 태블릿이 피킹을 시작합니다.</p>
        {jobs.length === 0 ? (
          <p>대기 중인 출력 작업이 없습니다.</p>
        ) : (
          <table style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>배치</th>
                <th>카트</th>
                <th>송장</th>
                <th>상태</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.batchId}>
                  <td>{job.batchId}</td>
                  <td>{job.cartId || '-'}</td>
                  <td>{job.invoiceCount}</td>
                  <td>{job.status === 'pending' ? '출력 대기' : '출력 완료'}</td>
                  <td>
                    <a href={printPdfUrl(job.batchId)} target="_blank" rel="noreferrer">
                      PDF 열기
                    </a>
                    {job.status === 'pending' && (
                      <button
                        type="button"
                        data-testid={`print-complete-${job.batchId}`}
                        disabled={Boolean(busy)}
                        onClick={() =>
                          void run('print', async () => {
                            await completePrintJob(job.batchId);
                            setMessage({ type: 'success', text: `${job.batchId} 출력 완료. 태블릿에서 피킹을 시작할 수 있습니다.` });
                          })
                        }
                        style={{ marginLeft: 8 }}
                      >
                        출력 완료
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="저장된 주문" style={{ marginTop: 16 }}>
        <table data-testid="order-table" style={{ width: '100%' }}>
          <thead>
            <tr>
              <th>송장</th>
              <th>수령자</th>
              <th>연락처</th>
              <th>상태</th>
              <th>긴급</th>
              <th>PDF</th>
              <th>수량</th>
            </tr>
          </thead>
          <tbody>
            {orders.map((order) => (
              <tr key={order.invoiceNo}>
                <td>{order.invoiceNo}</td>
                <td>{order.recipientName || '-'}</td>
                <td>{order.phone || '-'}</td>
                <td>{order.status === 'open' ? '미처리' : '배정됨'}</td>
                <td>{order.urgent ? '긴급' : '-'}</td>
                <td>{order.hasPdf ? '연결' : '없음'}</td>
                <td>{order.qty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
