'use client';

import { useCallback, useEffect, useState } from 'react';
import PageHeader from '@/components/ui/page-header';
import { Card } from '@/components/Card';
import { Alert } from '@/components/Alert';
import {
  assignMarks,
  fetchMarkPdfBlob,
  getDashboard,
  getOrders,
  printMarkedInvoices,
  printPdfBlob,
  registerUrgent,
  searchUrgent,
  uploadExcel,
  uploadPdf,
  type PrintScope,
  type UrgentCandidate,
  type WarehouseDashboard,
  type WarehouseOrder,
} from '@/lib/picking/pc-api';

export default function WarehouseDeskPage() {
  const [dashboard, setDashboard] = useState<WarehouseDashboard | null>(null);
  const [orders, setOrders] = useState<WarehouseOrder[]>([]);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [urgent, setUrgent] = useState({ name: '', phone: '', barcode: '', invoiceNo: '' });
  const [candidates, setCandidates] = useState<UrgentCandidate[]>([]);
  const [printKind, setPrintKind] = useState<'all' | 'pdf' | 'vendor'>('all');
  const [pdfFileId, setPdfFileId] = useState<number | ''>('');
  const [vendorName, setVendorName] = useState('');

  const printScope = (): PrintScope => {
    if (printKind === 'pdf' && pdfFileId) return { pdfFileId };
    if (printKind === 'vendor' && vendorName) return { vendorName };
    return {};
  };

  const refresh = useCallback(async () => {
    const [nextDashboard, nextOrders] = await Promise.all([getDashboard(), getOrders()]);
    setDashboard(nextDashboard);
    setOrders(nextOrders.orders);
    if (!pdfFileId && nextDashboard.pdfBatches?.length) {
      setPdfFileId(nextDashboard.pdfBatches[nextDashboard.pdfBatches.length - 1].fileId);
    }
    if (!vendorName && nextDashboard.vendors?.length) {
      setVendorName(nextDashboard.vendors[0].name);
    }
  }, [pdfFileId, vendorName]);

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
        subtitle="PC에서 주문·PDF·긴급을 저장하고, 합포장 송장을 동선 순으로 마킹해 한 번에 출력합니다. 태블릿 작업자가 출력된 시작·끝 번호를 입력합니다."
        actions={<a href="/warehouse/live">진행 현황</a>}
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
          ['마킹된 합포장', dashboard?.markedOpen ?? '-'],
          ['미마킹 합포장', dashboard?.unmarkedCombo ?? '-'],
          ['PDF 없음', dashboard?.missingPdf ?? '-'],
        ].map(([label, value]) => (
          <Card key={String(label)} title={String(label)}>
            <div style={{ fontSize: 28, fontWeight: 700 }}>{value}</div>
          </Card>
        ))}
      </div>

      {(dashboard?.missingPdfInvoices?.length ?? 0) > 0 && (
        <Card title="PDF 없는 합포장" style={{ marginBottom: 16 }}>
          <p>아래 합포장은 송장 PDF가 없어 마킹·인쇄에서 빠집니다. PDF를 다시 저장하면 다음 인쇄 때 포함됩니다.</p>
          <table data-testid="missing-pdf-table" style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>송장</th>
                <th>업체</th>
                <th>수령자</th>
              </tr>
            </thead>
            <tbody>
              {dashboard?.missingPdfInvoices?.map((item) => (
                <tr key={item.invoiceNo}>
                  <td>{item.invoiceNo}</td>
                  <td>{item.vendorName || '-'}</td>
                  <td>{item.recipientName || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <Card title="주문정보 엑셀 저장">
          <p>송장번호, 바코드, 상품명, 수량, 로케이션이 있는 엑셀을 저장합니다. 업체명·판매처 컬럼이 있으면 업체별 출력에 사용합니다.</p>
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
        <p>이름, 연락처, 바코드, 송장번호로 저장된 주문을 찾아 긴급으로 표시합니다. 마킹 전에 등록하면 앞 번호를 받습니다.</p>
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

      <Card title="합포장 송장 인쇄" style={{ marginTop: 16 }}>
        <p>
          단건 송장은 인쇄하지 않습니다. 서버가 합포장에 로케이션 동선 순으로 마킹하고, 송장은 마킹 번호 순서대로 출력됩니다.
          차수나 업체 단위로 100장 이상도 한 번에 뽑습니다. 태블릿 작업자가 출력된 시작번호와 끝번호를 입력하면 빈이 자동 배정됩니다.
        </p>
        <p>
          현재 마킹:{' '}
          {dashboard?.markMin != null && dashboard?.markMax != null
            ? `${dashboard.markMin} ~ ${dashboard.markMax} (${dashboard.markedOpen ?? 0}장)`
            : '아직 없음'}
        </p>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
          <label>
            출력 단위
            <select
              data-testid="print-kind"
              value={printKind}
              onChange={(e) => setPrintKind(e.target.value as 'all' | 'pdf' | 'vendor')}
              style={{ marginLeft: 6 }}
            >
              <option value="all">전체 합포장</option>
              <option value="pdf">송장 PDF 차수</option>
              <option value="vendor">업체명</option>
            </select>
          </label>
          {printKind === 'pdf' && (
            <label>
              PDF 차수
              <select
                data-testid="print-pdf-batch"
                value={pdfFileId}
                onChange={(e) => setPdfFileId(Number(e.target.value) || '')}
                style={{ marginLeft: 6 }}
              >
                {(dashboard?.pdfBatches ?? []).map((batch) => (
                  <option key={batch.fileId} value={batch.fileId}>
                    {batch.seq}차 · {batch.filename} · 합포장 {batch.comboCount}장
                  </option>
                ))}
              </select>
            </label>
          )}
          {printKind === 'vendor' && (
            <label>
              업체명
              <select
                data-testid="print-vendor"
                value={vendorName}
                onChange={(e) => setVendorName(e.target.value)}
                style={{ marginLeft: 6 }}
              >
                {(dashboard?.vendors ?? []).map((vendor) => (
                  <option key={vendor.name} value={vendor.name}>
                    {vendor.name} · 합포장 {vendor.comboCount}장
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <button
          type="button"
          data-testid="mark-print"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('print', async () => {
              const scope = printScope();
              if (printKind === 'pdf' && !scope.pdfFileId) throw new Error('출력할 PDF 차수를 선택하세요.');
              if (printKind === 'vendor' && !scope.vendorName) throw new Error('출력할 업체명을 선택하세요.');
              const result = await printMarkedInvoices(scope);
              const blob = await fetchMarkPdfBlob(scope);
              printPdfBlob(blob);
              setMessage({
                type: 'success',
                text: `단건을 제외한 합포장 송장 ${result.invoiceCount}장을 마킹 번호 ${result.startNo}~${result.endNo} 순으로 인쇄 창을 열었습니다. 태블릿 작업자가 작업할 시작·끝 번호를 입력합니다.`,
              });
            })
          }
        >
          프린터 인쇄
        </button>
        <button
          type="button"
          data-testid="mark-assign"
          disabled={Boolean(busy)}
          style={{ marginLeft: 8 }}
          onClick={() =>
            void run('mark', async () => {
              const result = await assignMarks(printScope());
              const skipped = result.skippedNoPdf.length ? ` PDF 없어 건너뜀 ${result.skippedNoPdf.length}건.` : '';
              setMessage({
                type: 'success',
                text: `마킹 완료: 새로 ${result.assignedCount}장.${skipped} 번호 ${result.markMin ?? '-'} ~ ${result.markMax ?? '-'}`,
              });
            })
          }
        >
          합포장 마킹
        </button>
        <p style={{ marginTop: 8 }}>프린터 인쇄가 마킹을 함께 합니다. 번호만 다시 매길 때 합포장 마킹을 사용합니다.</p>
      </Card>

      <Card title="단건 송장 역발행" style={{ marginTop: 16 }}>
        <p>
          단건 송장은 여기서 미리 인쇄하지 않습니다. 이지오토가 설치된 PC에서 단건 역발행 프로그램을 실행하고,
          상품을 스캔하면 서버가 단건 송장을 찾아 출력한 뒤 이지오토에 송장번호와 바코드를 넘깁니다.
        </p>
        <p>실행 파일: desktop/reverse_issue/run.bat 또는 설치형 TillionReverse.exe</p>
      </Card>

      <Card title="저장된 주문" style={{ marginTop: 16 }}>
        <table data-testid="order-table" style={{ width: '100%' }}>
          <thead>
            <tr>
              <th>마킹</th>
              <th>송장</th>
              <th>구분</th>
              <th>업체</th>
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
                <td>{order.markNo ?? '-'}</td>
                <td>{order.invoiceNo}</td>
                <td>{order.isSingle ? '단건' : '합포장'}</td>
                <td>{order.vendorName || '-'}</td>
                <td>{order.recipientName || '-'}</td>
                <td>{order.phone || '-'}</td>
                <td>
                  {order.status === 'issued'
                    ? '역발행완료'
                    : order.status === 'picked'
                      ? '수거됨'
                      : order.status === 'open'
                        ? '미처리'
                        : '배정됨'}
                </td>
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
