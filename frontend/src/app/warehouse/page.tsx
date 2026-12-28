'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import PageHeader from '@/components/ui/page-header';
import { Card } from '@/components/Card';
import { Alert } from '@/components/Alert';
import {
  assignMarks,
  deleteUrgent,
  fetchGapPdfBlob,
  fetchMarkPdfBlob,
  getDashboard,
  getOrders,
  getUrgentList,
  printMarkedInvoices,
  printPdfBlob,
  registerUrgent,
  scanGap,
  searchUrgent,
  uploadExcel,
  uploadPdf,
  type PrintScope,
  type UrgentCandidate,
  type UrgentItem,
  type WarehouseDashboard,
  type WarehouseGapItem,
  type WarehouseOrder,
} from '@/lib/picking/pc-api';

const ORDER_PAGE_SIZE = 10;

function locationText(order: WarehouseOrder) {
  const locations = (order.locations || []).filter(Boolean);
  if (!locations.length) return order.missingLocation ? '로케이션 없음' : '-';
  return order.missingLocation ? `${locations.join(', ')} · 빈 칸 있음` : locations.join(', ');
}

function orderStatus(status: string) {
  if (status === 'issued') return '역발행완료';
  if (status === 'picked') return '수거됨';
  if (status === 'open') return '미처리';
  return '배정됨';
}

export default function WarehouseDeskPage() {
  const [dashboard, setDashboard] = useState<WarehouseDashboard | null>(null);
  const [orders, setOrders] = useState<WarehouseOrder[]>([]);
  const [orderPage, setOrderPage] = useState(1);
  const [orderTotal, setOrderTotal] = useState(0);
  const [urgentItems, setUrgentItems] = useState<UrgentItem[]>([]);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [urgent, setUrgent] = useState({ name: '', phone: '', barcode: '', invoiceNo: '' });
  const [candidates, setCandidates] = useState<UrgentCandidate[]>([]);
  const [printKind, setPrintKind] = useState<'all' | 'range' | 'pdf' | 'vendor'>('all');
  const [pdfFileId, setPdfFileId] = useState<number | ''>('');
  const [vendorName, setVendorName] = useState('');
  const [markRangeKey, setMarkRangeKey] = useState('');
  const [selectedGap, setSelectedGap] = useState<WarehouseGapItem | null>(null);
  const [gapBarcode, setGapBarcode] = useState('');
  const gapInputRef = useRef<HTMLInputElement | null>(null);
  const excelInputRef = useRef<HTMLInputElement | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);

  const markSpan = (min?: number | null, max?: number | null) => {
    if (min == null || max == null) return '마킹 없음';
    return min === max ? `마킹 ${min}` : `마킹 ${min}~${max}`;
  };

  const printScope = (rangeKey = markRangeKey): PrintScope => {
    if (printKind === 'range' && rangeKey) {
      const [startNo, endNo] = rangeKey.split('-').map(Number);
      return { startNo, endNo };
    }
    if (printKind === 'pdf' && pdfFileId) return { pdfFileId };
    if (printKind === 'vendor' && vendorName) return { vendorName };
    return {};
  };

  const refresh = useCallback(async () => {
    const [nextDashboard, nextOrders, nextUrgent] = await Promise.all([
      getDashboard(),
      getOrders(orderPage, ORDER_PAGE_SIZE),
      getUrgentList(),
    ]);
    setDashboard(nextDashboard);
    setOrders(nextOrders.orders);
    setOrderTotal(nextOrders.total);
    setUrgentItems(nextUrgent.items);
    if (!pdfFileId && nextDashboard.pdfBatches?.length) {
      setPdfFileId(nextDashboard.pdfBatches[0].fileId);
    }
    if (!vendorName && nextDashboard.vendors?.length) {
      setVendorName(nextDashboard.vendors[0].name);
    }
    if (!markRangeKey && nextDashboard.markRanges?.length) {
      const first = nextDashboard.markRanges[0];
      setMarkRangeKey(`${first.startNo}-${first.endNo}`);
    }
  }, [pdfFileId, vendorName, markRangeKey, orderPage]);

  useEffect(() => {
    void refresh().catch((error: Error) => setMessage({ type: 'error', text: error.message }));
    const timer = window.setInterval(() => {
      void refresh().catch(() => {});
    }, 2000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (selectedGap) gapInputRef.current?.focus();
  }, [selectedGap]);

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

  const selectGap = (item: WarehouseGapItem) => {
    setSelectedGap(item);
    setGapBarcode('');
  };

  const pageCount = Math.max(1, Math.ceil(orderTotal / ORDER_PAGE_SIZE));
  const pageStart = orderTotal === 0 ? 0 : (orderPage - 1) * ORDER_PAGE_SIZE + 1;
  const pageEnd = Math.min(orderTotal, orderPage * ORDER_PAGE_SIZE);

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

      {(dashboard?.gaps?.openCount ?? 0) > 0 && (
        <Alert type="error">
          확인 필요: 엑셀에만 {dashboard?.gaps?.excelOnlyOpen ?? 0}건, PDF에만 {dashboard?.gaps?.pdfOnlyOpen ?? 0}건, 로케이션 없음{' '}
          {dashboard?.gaps?.missingLocationOpen ?? 0}건. 해당 건을 누른 뒤 제품 바코드를 스캔하세요.
        </Alert>
      )}

      {((dashboard?.gaps?.excelOnly.length ?? 0) > 0 ||
        (dashboard?.gaps?.pdfOnly.length ?? 0) > 0 ||
        (dashboard?.gaps?.missingLocation.length ?? 0) > 0) && (
        <Card title="확인 필요 송장" style={{ marginBottom: 16 }}>
          <p>엑셀에만 있거나 PDF에만 있는 송장, 로케이션이 빈 송장을 기록합니다. 건을 누른 뒤 제품 바코드를 스캔하면 처리됩니다.</p>
          {(dashboard?.gaps?.missingLocation.length ?? 0) > 0 && (
            <>
              <h3>로케이션 없음</h3>
              <table data-testid="gap-location-table" style={{ width: '100%', marginBottom: 12 }}>
                <thead>
                  <tr>
                    <th>송장</th>
                    <th>업체</th>
                    <th>수령자</th>
                    <th>스캔 바코드</th>
                    <th>상태</th>
                  </tr>
                </thead>
                <tbody>
                  {dashboard?.gaps?.missingLocation.map((item) => (
                    <tr
                      key={`loc-${item.invoiceNo}`}
                      data-testid={`gap-location-${item.invoiceNo}`}
                      onClick={() => selectGap(item)}
                      style={{ cursor: 'pointer', background: selectedGap?.kind === 'missing_location' && selectedGap.invoiceNo === item.invoiceNo ? '#fff4d6' : undefined }}
                    >
                      <td>{item.invoiceNo}</td>
                      <td>{item.vendorName || '-'}</td>
                      <td>{item.recipientName || '-'}</td>
                      <td>{(item.emptyBarcodes || []).join(', ') || '-'}</td>
                      <td>{item.status === 'scanned' ? '스캔 완료' : '스캔 대기'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {(dashboard?.gaps?.excelOnly.length ?? 0) > 0 && (
            <>
              <h3>엑셀에만 있음</h3>
              <table data-testid="gap-excel-table" style={{ width: '100%', marginBottom: 12 }}>
                <thead>
                  <tr>
                    <th>송장</th>
                    <th>업체</th>
                    <th>수령자</th>
                    <th>바코드</th>
                    <th>상태</th>
                  </tr>
                </thead>
                <tbody>
                  {dashboard?.gaps?.excelOnly.map((item) => (
                    <tr
                      key={`excel-${item.invoiceNo}`}
                      data-testid={`gap-excel-${item.invoiceNo}`}
                      onClick={() => selectGap(item)}
                      style={{ cursor: 'pointer', background: selectedGap?.kind === 'excel_only' && selectedGap.invoiceNo === item.invoiceNo ? '#fff4d6' : undefined }}
                    >
                      <td>{item.invoiceNo}</td>
                      <td>{item.vendorName || '-'}</td>
                      <td>{item.recipientName || '-'}</td>
                      <td>{(item.barcodes || []).join(', ') || '-'}</td>
                      <td>{item.status === 'scanned' ? '스캔 완료' : '스캔 대기'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {(dashboard?.gaps?.pdfOnly.length ?? 0) > 0 && (
            <>
              <h3>PDF에만 있음</h3>
              <table data-testid="gap-pdf-table" style={{ width: '100%', marginBottom: 12 }}>
                <thead>
                  <tr>
                    <th>송장</th>
                    <th>파일</th>
                    <th>쪽</th>
                    <th>상태</th>
                  </tr>
                </thead>
                <tbody>
                  {dashboard?.gaps?.pdfOnly.map((item) => (
                    <tr
                      key={`pdf-${item.fileId}-${item.pageIndex}`}
                      data-testid={`gap-pdf-${item.invoiceNo}`}
                      onClick={() => selectGap(item)}
                      style={{ cursor: 'pointer', background: selectedGap?.kind === 'pdf_only' && selectedGap.invoiceNo === item.invoiceNo && selectedGap.pageIndex === item.pageIndex ? '#fff4d6' : undefined }}
                    >
                      <td>{item.invoiceNo || '-'}</td>
                      <td>{item.filename || '-'}</td>
                      <td>{(item.pageIndex ?? 0) + 1}</td>
                      <td>{item.status === 'scanned' ? '스캔 완료' : '스캔 대기'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {selectedGap && (
            <div data-testid="gap-scan-panel" style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <span>
                선택: {selectedGap.invoiceNo || '송장번호 없음'} ·{' '}
                {selectedGap.kind === 'missing_location' ? '로케이션 없음' : selectedGap.kind === 'excel_only' ? '엑셀에만 있음' : 'PDF에만 있음'}
              </span>
              <input
                ref={gapInputRef}
                data-testid="gap-barcode"
                placeholder="제품 바코드 스캔"
                value={gapBarcode}
                onChange={(e) => setGapBarcode(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    (e.currentTarget.nextElementSibling as HTMLButtonElement | null)?.click();
                  }
                }}
              />
              <button
                type="button"
                data-testid="gap-scan"
                disabled={Boolean(busy) || !gapBarcode.trim()}
                onClick={() =>
                  void run('gap', async () => {
                    const result = await scanGap({
                      kind: selectedGap.kind,
                      invoiceNo: selectedGap.invoiceNo,
                      barcode: gapBarcode.trim(),
                      fileId: selectedGap.fileId,
                      pageIndex: selectedGap.pageIndex,
                    });
                    if (result.printed && result.fileId != null && result.pageIndex != null) {
                      const blob = await fetchGapPdfBlob(result.fileId, result.pageIndex);
                      printPdfBlob(blob);
                    }
                    setGapBarcode('');
                    setMessage({ type: 'success', text: result.message });
                  })
                }
              >
                스캔 처리
              </button>
            </div>
          )}
        </Card>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 16 }}>
        <Card title="주문정보 엑셀 저장">
          <p>송장번호, 바코드, 상품명, 수량, 로케이션이 있는 엑셀을 저장합니다. 업체명·판매처 컬럼이 있으면 업체별 출력에 사용합니다.</p>
          <input
            ref={excelInputRef}
            data-testid="excel-input"
            type="file"
            accept=".xlsx,.xls,.csv"
            disabled={Boolean(busy)}
            style={{ display: 'none' }}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              void run('excel', async () => {
                const result = await uploadExcel(file);
                const shown = (result.warnings || []).slice(0, 6);
                const warning = shown.length ? ` 확인 필요: ${shown.join(' ')}` : '';
                setMessage({
                  type: 'success',
                  text: `엑셀 저장 완료: 송장 ${result.invoices}건, 상품행 ${result.lines}건.${warning}`,
                });
              });
              event.target.value = '';
            }}
          />
          <button type="button" data-testid="excel-pick" disabled={Boolean(busy)} onClick={() => excelInputRef.current?.click()}>
            엑셀 파일 선택
          </button>
        </Card>

        <Card title="송장 PDF 저장">
          <p>이지어드민에서 받은 송장 PDF를 저장하고, 페이지의 송장번호로 주문과 연결합니다.</p>
          <input
            ref={pdfInputRef}
            data-testid="pdf-input"
            type="file"
            accept="application/pdf"
            disabled={Boolean(busy)}
            style={{ display: 'none' }}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              void run('pdf', async () => {
                const result = await uploadPdf(file);
                setMessage({
                  type: result.unmatched ? 'error' : 'success',
                  text: `PDF 저장 완료: ${result.pages}쪽, 주문 연결 ${result.matched}건, 미연결 ${result.unmatched}건`,
                });
              });
              event.target.value = '';
            }}
          />
          <button type="button" data-testid="pdf-pick" disabled={Boolean(busy)} onClick={() => pdfInputRef.current?.click()}>
            PDF 파일 선택
          </button>
        </Card>
      </div>

      <Card title="합포장 송장 인쇄" style={{ marginTop: 16 }}>
        <p>
          이 칸은 단건을 뺀 합포장 송장을 어떤 묶음으로 마킹·인쇄할지 고릅니다. 단건 송장은 여기서 뽑지 않습니다.
          서버가 합포장에 로케이션 동선 순으로 마킹하고, 송장은 마킹 번호 순서대로 출력됩니다.
        </p>
        <p>
          현재 마킹:{' '}
          {dashboard?.markMin != null && dashboard?.markMax != null
            ? `${dashboard.markMin} ~ ${dashboard.markMax} (${dashboard.markedOpen ?? 0}장)`
            : dashboard?.lastMarkMax != null
              ? `남은 마킹 없음 · 마지막 번호 ${dashboard.lastMarkMax}`
              : '아직 없음'}
        </p>
        <div style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
          <label>
            인쇄할 합포장
            <select
              data-testid="print-kind"
              value={printKind}
              onChange={(e) => setPrintKind(e.target.value as 'all' | 'range' | 'pdf' | 'vendor')}
              style={{ marginLeft: 6 }}
            >
              <option value="all">전체 합포장</option>
              <option value="range">마킹 번호</option>
              <option value="pdf">송장 PDF 차수</option>
              <option value="vendor">업체명</option>
            </select>
          </label>
          {printKind === 'range' && (
            <label>
              마킹 번호
              <select
                data-testid="print-mark-range"
                value={markRangeKey}
                onChange={(e) => setMarkRangeKey(e.target.value)}
                style={{ marginLeft: 6 }}
              >
                {(dashboard?.markRanges ?? []).length === 0 && <option value="">마킹 후 구간이 생깁니다</option>}
                {(dashboard?.markRanges ?? []).map((range) => (
                  <option key={`${range.startNo}-${range.endNo}`} value={`${range.startNo}-${range.endNo}`}>
                    {range.startNo}~{range.endNo} ({range.count}장)
                  </option>
                ))}
              </select>
            </label>
          )}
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
                    {markSpan(batch.markMin, batch.markMax)} · {batch.seq}차 · {batch.filename} · 합포장 {batch.comboCount}장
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
                    {markSpan(vendor.markMin, vendor.markMax)} · {vendor.name} · 합포장 {vendor.comboCount}장
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <p style={{ marginTop: 0 }}>
          {printKind === 'all' && '전체 합포장: 저장된 합포장 송장을 한 번에 마킹하고 인쇄합니다.'}
          {printKind === 'range' &&
            ((dashboard?.markRanges ?? []).length
              ? '마킹 번호: 이미 매긴 번호 중 1~30, 31~60처럼 한 구간만 다시 인쇄합니다.'
              : '마킹 번호: 아직 번호가 없습니다. 프린터 인쇄를 누르면 먼저 마킹한 뒤 첫 구간을 인쇄합니다.')}
          {printKind === 'pdf' && '송장 PDF 차수: 송장 PDF를 올린 묶음 단위입니다. 마킹 번호와는 다른 값입니다.'}
          {printKind === 'vendor' && '업체명: 선택한 업체의 합포장만 마킹하고 인쇄합니다.'}
        </p>
        <button
          type="button"
          data-testid="mark-print"
          disabled={Boolean(busy)}
          onClick={() =>
            void run('print', async () => {
              let rangeKey = markRangeKey;
              if (printKind === 'range' && !(dashboard?.markRanges ?? []).length) {
                await assignMarks({});
                const next = await getDashboard();
                setDashboard(next);
                const first = next.markRanges?.[0];
                if (!first) throw new Error('인쇄할 합포장 마킹이 없습니다.');
                rangeKey = `${first.startNo}-${first.endNo}`;
                setMarkRangeKey(rangeKey);
              }
              const scope = printScope(rangeKey);
              if (printKind === 'range' && (!scope.startNo || !scope.endNo)) throw new Error('출력할 마킹 번호를 선택하세요.');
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
              const result = await assignMarks(printKind === 'range' ? {} : printScope());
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

      <Card title="긴급·우선순위 등록" style={{ marginTop: 16 }}>
        <p>이름, 연락처, 바코드, 송장번호로 저장된 주문을 찾아 긴급으로 표시합니다. 마킹 전에 등록하면 앞 번호를 받습니다. 등록된 건은 아래 목록에서 바로 삭제할 수 있습니다.</p>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8 }}>
          <input data-testid="urgent-name" placeholder="이름" value={urgent.name} onChange={(e) => setUrgent({ ...urgent, name: e.target.value })} />
          <input data-testid="urgent-phone" placeholder="연락처" value={urgent.phone} onChange={(e) => setUrgent({ ...urgent, phone: e.target.value })} />
          <input data-testid="urgent-barcode" placeholder="바코드" value={urgent.barcode} onChange={(e) => setUrgent({ ...urgent, barcode: e.target.value })} />
          <input data-testid="urgent-invoice" placeholder="송장번호" value={urgent.invoiceNo} onChange={(e) => setUrgent({ ...urgent, invoiceNo: e.target.value })} />
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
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
          >
            주문 찾기
          </button>
          <button
            type="button"
            data-testid="urgent-register-direct"
            disabled={Boolean(busy) || !urgent.invoiceNo.trim()}
            onClick={() =>
              void run('urgent', async () => {
                await registerUrgent({ ...urgent, invoiceNo: urgent.invoiceNo.trim() });
                setCandidates([]);
                setMessage({ type: 'success', text: `${urgent.invoiceNo.trim()} 긴급 등록 완료` });
              })
            }
          >
            송장번호로 등록
          </button>
        </div>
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
        <h3 style={{ marginTop: 16 }}>등록된 긴급 송장</h3>
        {urgentItems.length === 0 ? (
          <p data-testid="urgent-empty">등록된 긴급 송장이 없습니다.</p>
        ) : (
          <table data-testid="urgent-list" style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>송장</th>
                <th>업체</th>
                <th>수령자</th>
                <th>연락처</th>
                <th>마킹</th>
                <th>상태</th>
                <th>등록</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {urgentItems.map((item) => (
                <tr key={item.invoiceNo}>
                  <td>{item.invoiceNo}</td>
                  <td>{item.vendorName || '-'}</td>
                  <td>{item.recipientName || item.name || '-'}</td>
                  <td>{item.orderPhone || item.phone || '-'}</td>
                  <td>{item.markNo ?? '-'}</td>
                  <td>{orderStatus(item.status)}</td>
                  <td>{item.registeredBy || '-'}</td>
                  <td>
                    <button
                      type="button"
                      data-testid={`urgent-delete-${item.invoiceNo}`}
                      disabled={Boolean(busy)}
                      onClick={() =>
                        void run('urgent-delete', async () => {
                          const result = await deleteUrgent(item.invoiceNo);
                          setUrgentItems(result.items);
                          setMessage({
                            type: 'success',
                            text: result.marked
                              ? `${item.invoiceNo} 긴급을 해제했습니다. 이미 마킹된 번호는 합포장 마킹을 다시 해야 순서가 바뀝니다.`
                              : `${item.invoiceNo} 긴급을 해제했습니다.`,
                          });
                        })
                      }
                    >
                      삭제
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="단건 송장 역발행" style={{ marginTop: 16 }}>
        <p>
          단건 송장은 여기서 미리 인쇄하지 않습니다. 이지오토가 설치된 PC에서 단건 역발행 프로그램을 실행하고,
          상품을 스캔하면 서버가 단건 송장을 찾아 출력한 뒤 이지오토에 송장번호와 바코드를 넘깁니다.
        </p>
        <p>실행 파일: desktop/reverse_issue/run.bat 또는 설치형 TillionReverse.exe</p>
      </Card>

      <Card title="저장된 주문" style={{ marginTop: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, gap: 8, flexWrap: 'wrap' }}>
          <span data-testid="order-page-info">
            {orderTotal === 0 ? '저장된 주문이 없습니다.' : `${pageStart}-${pageEnd} / ${orderTotal}건`}
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" data-testid="order-page-prev" disabled={orderPage <= 1} onClick={() => setOrderPage((page) => Math.max(1, page - 1))}>
              이전
            </button>
            <span>
              {orderPage} / {pageCount}
            </span>
            <button
              type="button"
              data-testid="order-page-next"
              disabled={orderPage >= pageCount}
              onClick={() => setOrderPage((page) => Math.min(pageCount, page + 1))}
            >
              다음
            </button>
          </div>
        </div>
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
              <th>로케이션</th>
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
                <td>{orderStatus(order.status)}</td>
                <td>{order.urgent ? '긴급' : '-'}</td>
                <td>{order.hasPdf ? '연결' : '없음'}</td>
                <td>{locationText(order)}</td>
                <td>{order.qty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
