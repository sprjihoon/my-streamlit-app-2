'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import PageHeader from '@/components/ui/page-header';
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
import './desk.css';

const ORDER_PAGE_SIZE = 10;

type GapTab = WarehouseGapItem['kind'];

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

function statusClass(status: string) {
  if (status === 'issued') return 'is-issued';
  if (status === 'picked') return 'is-picked';
  if (status === 'open') return 'is-open';
  return 'is-assigned';
}

function gapLabel(kind: GapTab) {
  if (kind === 'missing_location') return '로케이션 없음';
  if (kind === 'excel_only') return '엑셀에만 있음';
  return 'PDF에만 있음';
}

export default function WarehouseDeskPage() {
  const [dashboard, setDashboard] = useState<WarehouseDashboard | null>(null);
  const [orders, setOrders] = useState<WarehouseOrder[]>([]);
  const [orderPage, setOrderPage] = useState(1);
  const [orderTotal, setOrderTotal] = useState(0);
  const [urgentItems, setUrgentItems] = useState<UrgentItem[]>([]);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState('');
  const [urgentQuery, setUrgentQuery] = useState('');
  const [candidates, setCandidates] = useState<UrgentCandidate[]>([]);
  const [printKind, setPrintKind] = useState<'all' | 'range' | 'pdf' | 'vendor'>('all');
  const [pdfFileId, setPdfFileId] = useState<number | ''>('');
  const [vendorName, setVendorName] = useState('');
  const [markRangeKey, setMarkRangeKey] = useState('');
  const [gapTab, setGapTab] = useState<GapTab>('missing_location');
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
    setGapTab(item.kind);
    setSelectedGap(item);
    setGapBarcode('');
  };

  const pageCount = Math.max(1, Math.ceil(orderTotal / ORDER_PAGE_SIZE));
  const pageStart = orderTotal === 0 ? 0 : (orderPage - 1) * ORDER_PAGE_SIZE + 1;
  const pageEnd = Math.min(orderTotal, orderPage * ORDER_PAGE_SIZE);
  const gaps = dashboard?.gaps;
  const markText =
    dashboard?.markMin != null && dashboard?.markMax != null
      ? `${dashboard.markMin}~${dashboard.markMax} · ${dashboard.markedOpen ?? 0}장`
      : dashboard?.lastMarkMax != null
        ? `남은 마킹 없음 · 마지막 ${dashboard.lastMarkMax}`
        : '마킹 전';
  const printHelp =
    printKind === 'all'
      ? '저장된 합포장을 한 번에 마킹하고 인쇄합니다.'
      : printKind === 'range'
        ? (dashboard?.markRanges ?? []).length
          ? '이미 매긴 번호 중 한 구간만 다시 인쇄합니다.'
          : '번호가 없으면 인쇄할 때 먼저 마킹합니다.'
        : printKind === 'pdf'
          ? '송장 PDF를 올린 묶음입니다. 마킹 번호와는 다릅니다.'
          : '선택한 업체의 합포장만 인쇄합니다.';

  return (
    <div className="desk">
      <PageHeader
        title="창고 출고 준비"
        subtitle="엑셀과 PDF를 저장한 뒤 합포장만 인쇄합니다. 단건은 PC 역발행 프로그램에서 스캔합니다."
        actions={
          <a className="btn btn-secondary" href="/warehouse/live">
            진행 현황
          </a>
        }
      />

      {message && (
        <Alert type={message.type} onClose={() => setMessage(null)}>
          {message.text}
        </Alert>
      )}

      <section className="desk-stats">
        {[
          ['미처리', dashboard?.openOrders ?? '-', ''],
          ['긴급', dashboard?.urgentOrders ?? '-', (dashboard?.urgentOrders ?? 0) > 0 ? 'is-danger' : ''],
          ['마킹됨', dashboard?.markedOpen ?? '-', ''],
          ['미마킹', dashboard?.unmarkedCombo ?? '-', (dashboard?.unmarkedCombo ?? 0) > 0 ? 'is-warn' : ''],
          ['확인 필요', gaps?.openCount ?? '-', (gaps?.openCount ?? 0) > 0 ? 'is-warn' : ''],
        ].map(([label, value, tone]) => (
          <div key={String(label)} className={`desk-stat ${tone}`}>
            <span>{label}</span>
            <b>{value}</b>
          </div>
        ))}
      </section>

      <section className="desk-work">
        <article className="desk-panel">
          <div className="desk-panel-head">
            <h2>자료 올리기</h2>
          </div>
          <div className="desk-upload">
            <div className="desk-upload-row">
              <div>
                <strong>주문 엑셀</strong>
                <span>송장, 바코드, 수량, 로케이션</span>
              </div>
              <input
                ref={excelInputRef}
                data-testid="excel-input"
                type="file"
                accept=".xlsx,.xls,.csv"
                disabled={Boolean(busy)}
                hidden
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
              <button type="button" className="btn btn-secondary" data-testid="excel-pick" disabled={Boolean(busy)} onClick={() => excelInputRef.current?.click()}>
                엑셀 선택
              </button>
            </div>
            <div className="desk-upload-row">
              <div>
                <strong>송장 PDF</strong>
                <span>페이지의 송장번호로 주문과 연결</span>
              </div>
              <input
                ref={pdfInputRef}
                data-testid="pdf-input"
                type="file"
                accept="application/pdf"
                disabled={Boolean(busy)}
                hidden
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
              <button type="button" className="btn btn-secondary" data-testid="pdf-pick" disabled={Boolean(busy)} onClick={() => pdfInputRef.current?.click()}>
                PDF 선택
              </button>
            </div>
          </div>
        </article>

        <article className="desk-panel">
          <div className="desk-panel-head">
            <h2>합포장 인쇄</h2>
            <span className="desk-mark">{markText}</span>
          </div>
          <div className="desk-controls">
            <label className="desk-field">
              인쇄 범위
              <select data-testid="print-kind" value={printKind} onChange={(e) => setPrintKind(e.target.value as 'all' | 'range' | 'pdf' | 'vendor')}>
                <option value="all">전체 합포장</option>
                <option value="range">마킹 번호</option>
                <option value="pdf">송장 PDF 차수</option>
                <option value="vendor">업체명</option>
              </select>
            </label>
            {printKind === 'range' && (
              <label className="desk-field">
                마킹 번호
                <select data-testid="print-mark-range" value={markRangeKey} onChange={(e) => setMarkRangeKey(e.target.value)}>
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
              <label className="desk-field">
                PDF 차수
                <select data-testid="print-pdf-batch" value={pdfFileId} onChange={(e) => setPdfFileId(Number(e.target.value) || '')}>
                  {(dashboard?.pdfBatches ?? []).map((batch) => (
                    <option key={batch.fileId} value={batch.fileId}>
                      {markSpan(batch.markMin, batch.markMax)} · {batch.seq}차 · {batch.filename} · {batch.comboCount}장
                    </option>
                  ))}
                </select>
              </label>
            )}
            {printKind === 'vendor' && (
              <label className="desk-field">
                업체명
                <select data-testid="print-vendor" value={vendorName} onChange={(e) => setVendorName(e.target.value)}>
                  {(dashboard?.vendors ?? []).map((vendor) => (
                    <option key={vendor.name} value={vendor.name}>
                      {markSpan(vendor.markMin, vendor.markMax)} · {vendor.name} · {vendor.comboCount}장
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <p className="desk-note" style={{ marginTop: 8 }}>
            {printHelp} 단건은 여기서 뽑지 않습니다.
          </p>
          <div className="desk-actions">
            <button
              type="button"
              className="btn btn-primary"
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
                    text: `합포장 ${result.invoiceCount}장을 마킹 ${result.startNo}~${result.endNo} 순으로 인쇄 창을 열었습니다.`,
                  });
                })
              }
            >
              프린터 인쇄
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              data-testid="mark-assign"
              disabled={Boolean(busy)}
              onClick={() =>
                void run('mark', async () => {
                  const result = await assignMarks(printKind === 'range' ? {} : printScope());
                  const skipped = result.skippedNoPdf.length ? ` PDF 없음 ${result.skippedNoPdf.length}건.` : '';
                  setMessage({
                    type: 'success',
                    text: `마킹 ${result.assignedCount}장.${skipped} ${result.markMin ?? '-'}~${result.markMax ?? '-'}`,
                  });
                })
              }
            >
              합포장 마킹
            </button>
          </div>
        </article>
      </section>

      <section className="desk-split">
        <article className="desk-panel">
          <div className="desk-panel-head">
            <h2>긴급 등록</h2>
            <p>이름, 연락처, 바코드, 송장번호</p>
          </div>
          <div className="desk-search-row">
            <input
              className="desk-search"
              data-testid="urgent-query"
              placeholder="검색어 입력"
              value={urgentQuery}
              onChange={(e) => setUrgentQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  (e.currentTarget.nextElementSibling as HTMLButtonElement | null)?.click();
                }
              }}
            />
            <button
              type="button"
              className="btn btn-secondary"
              data-testid="urgent-search"
              disabled={Boolean(busy) || !urgentQuery.trim()}
              onClick={() =>
                void run('search', async () => {
                  const result = await searchUrgent({ query: urgentQuery.trim() });
                  setCandidates(result.candidates);
                  if (!result.candidates.length) setMessage({ type: 'error', text: '일치하는 미처리 주문이 없습니다.' });
                })
              }
            >
              찾기
            </button>
          </div>
          {candidates.length > 0 && (
            <div className="desk-scroll" style={{ marginTop: 10 }}>
              <table>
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
                          className="btn btn-primary"
                          data-testid={`urgent-register-${item.invoiceNo}`}
                          disabled={Boolean(busy) || item.urgent}
                          onClick={() =>
                            void run('urgent', async () => {
                              await registerUrgent({ invoiceNo: item.invoiceNo, name: urgentQuery.trim() });
                              setCandidates([]);
                              setMessage({ type: 'success', text: `${item.invoiceNo} 긴급 등록 완료` });
                            })
                          }
                        >
                          {item.urgent ? '등록됨' : '등록'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {urgentItems.length === 0 ? (
            <p className="desk-empty" data-testid="urgent-empty">
              등록된 긴급 송장이 없습니다.
            </p>
          ) : (
            <div className="desk-scroll" style={{ marginTop: 10 }}>
              <table data-testid="urgent-list">
                <thead>
                  <tr>
                    <th>송장</th>
                    <th>수령자</th>
                    <th>상태</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {urgentItems.map((item) => (
                    <tr key={item.invoiceNo}>
                      <td>
                        {item.invoiceNo}
                        <div className="desk-note">{item.vendorName || item.orderPhone || item.phone || '-'}</div>
                      </td>
                      <td>{item.recipientName || item.name || '-'}</td>
                      <td>
                        <span className={`desk-pill ${statusClass(item.status)}`}>{orderStatus(item.status)}</span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-ghost"
                          data-testid={`urgent-delete-${item.invoiceNo}`}
                          disabled={Boolean(busy)}
                          onClick={() =>
                            void run('urgent-delete', async () => {
                              const result = await deleteUrgent(item.invoiceNo);
                              setUrgentItems(result.items);
                              setMessage({
                                type: 'success',
                                text: result.marked
                                  ? `${item.invoiceNo} 긴급을 해제했습니다. 이미 마킹된 번호는 다시 마킹해야 순서가 바뀝니다.`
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
            </div>
          )}
        </article>

        <article className="desk-panel">
          <div className="desk-panel-head">
            <h2>확인 필요</h2>
            <p>행을 누른 뒤 제품 바코드를 스캔합니다.</p>
          </div>
          <div className="desk-tabs">
            {(
              [
                ['missing_location', gaps?.missingLocation.length ?? 0],
                ['excel_only', gaps?.excelOnly.length ?? 0],
                ['pdf_only', gaps?.pdfOnly.length ?? 0],
              ] as const
            ).map(([kind, count]) => (
              <button key={kind} type="button" className={gapTab === kind ? 'is-on' : ''} onClick={() => setGapTab(kind)}>
                {gapLabel(kind)} {count}
              </button>
            ))}
          </div>
          {selectedGap && (
            <div className="desk-scan" data-testid="gap-scan-panel">
              <span>
                {selectedGap.invoiceNo || '송장번호 없음'} · {gapLabel(selectedGap.kind)}
              </span>
              <input
                ref={gapInputRef}
                data-testid="gap-barcode"
                placeholder="제품 바코드"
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
                className="btn btn-primary"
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
                스캔
              </button>
            </div>
          )}
          {(
            [
              ['missing_location', gaps?.missingLocation ?? [], 'gap-location-table'],
              ['excel_only', gaps?.excelOnly ?? [], 'gap-excel-table'],
              ['pdf_only', gaps?.pdfOnly ?? [], 'gap-pdf-table'],
            ] as const
          ).map(([kind, items, tableId]) => {
            if (!items.length && gapTab !== kind) return null;
            return (
              <div key={kind} hidden={gapTab !== kind}>
                {items.length === 0 ? (
                  <p className="desk-empty">이 항목은 없습니다.</p>
                ) : (
                  <div className="desk-scroll">
                    <table className="desk-gap-table" data-testid={tableId}>
                      <thead>
                        <tr>
                          <th>송장</th>
                          <th>{kind === 'pdf_only' ? '파일' : '수령자'}</th>
                          <th>{kind === 'pdf_only' ? '쪽' : '바코드'}</th>
                          <th>상태</th>
                        </tr>
                      </thead>
                      <tbody>
                        {items.map((item) => {
                          const selected =
                            selectedGap?.kind === item.kind &&
                            selectedGap.invoiceNo === item.invoiceNo &&
                            (item.kind !== 'pdf_only' || selectedGap.pageIndex === item.pageIndex);
                          const barcode =
                            item.kind === 'missing_location'
                              ? (item.emptyBarcodes || []).join(', ')
                              : item.kind === 'excel_only'
                                ? (item.barcodes || []).join(', ')
                                : String((item.pageIndex ?? 0) + 1);
                          return (
                            <tr
                              key={`${item.kind}-${item.invoiceNo}-${item.fileId ?? ''}-${item.pageIndex ?? ''}`}
                              data-testid={item.kind === 'missing_location' ? `gap-location-${item.invoiceNo}` : item.kind === 'excel_only' ? `gap-excel-${item.invoiceNo}` : `gap-pdf-${item.invoiceNo}`}
                              className={selected ? 'is-selected' : undefined}
                              onClick={() => selectGap(item)}
                            >
                              <td>{item.invoiceNo || '-'}</td>
                              <td>{kind === 'pdf_only' ? item.filename || '-' : item.recipientName || '-'}</td>
                              <td>{barcode || '-'}</td>
                              <td>
                                <span className={`desk-pill ${item.status === 'scanned' ? 'is-ok' : 'is-missing'}`}>
                                  {item.status === 'scanned' ? '완료' : '대기'}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            );
          })}
        </article>
      </section>

      <article className="desk-panel">
        <div className="desk-panel-head">
          <h2>저장된 주문</h2>
        </div>
        <div className="desk-pager">
          <span data-testid="order-page-info">{orderTotal === 0 ? '저장된 주문이 없습니다.' : `${pageStart}-${pageEnd} / ${orderTotal}건`}</span>
          <div>
            <button type="button" className="btn btn-secondary" data-testid="order-page-prev" disabled={orderPage <= 1} onClick={() => setOrderPage((page) => Math.max(1, page - 1))}>
              이전
            </button>
            <span>
              {orderPage} / {pageCount}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              data-testid="order-page-next"
              disabled={orderPage >= pageCount}
              onClick={() => setOrderPage((page) => Math.min(pageCount, page + 1))}
            >
              다음
            </button>
          </div>
        </div>
        <div className="desk-scroll" style={{ maxHeight: 420 }}>
          <table data-testid="order-table">
            <thead>
              <tr>
                <th>마킹</th>
                <th>송장</th>
                <th>구분</th>
                <th>업체</th>
                <th>수령자</th>
                <th>상태</th>
                <th>PDF</th>
                <th>로케이션</th>
                <th>수량</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr key={order.invoiceNo} style={{ cursor: 'default' }}>
                  <td>{order.markNo ?? '-'}</td>
                  <td>{order.invoiceNo}</td>
                  <td>{order.isSingle ? '단건' : '합포장'}</td>
                  <td>{order.vendorName || '-'}</td>
                  <td>
                    {order.recipientName || '-'}
                    <div className="desk-note">{order.phone || ''}</div>
                  </td>
                  <td>
                    <span className={`desk-pill ${statusClass(order.status)}`}>{orderStatus(order.status)}</span>
                    {order.urgent ? <span className="desk-pill is-urgent">긴급</span> : null}
                  </td>
                  <td>
                    <span className={`desk-pill ${order.hasPdf ? 'is-ok' : 'is-missing'}`}>{order.hasPdf ? '연결' : '없음'}</span>
                  </td>
                  <td>{locationText(order)}</td>
                  <td>{order.qty}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>

      <div className="desk-foot">
        <span>단건 송장은 이 화면에서 인쇄하지 않습니다. 이지오토 PC에서 상품을 스캔하면 송장이 나옵니다.</span>
        <span>TillionReverse.exe</span>
      </div>
    </div>
  );
}
