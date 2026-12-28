import { API_BASE } from '@/lib/api/client';

function token(): string {
  if (typeof window === 'undefined') return '';
  return window.localStorage.getItem('token') || '';
}

async function parseError(response: Response): Promise<string> {
  const text = await response.text();
  try {
    const body = JSON.parse(text) as { detail?: string | { message?: string } };
    if (typeof body.detail === 'string') return body.detail;
    if (body.detail && typeof body.detail === 'object' && body.detail.message) return body.detail.message;
  } catch {
    /* 원문 사용 */
  }
  return text || `요청 실패 (${response.status})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const auth = token();
  const url = new URL(`${API_BASE}${path}`);
  if (auth) url.searchParams.set('token', auth);
  const headers = new Headers(init?.headers);
  if (auth) headers.set('Authorization', `Bearer ${auth}`);
  if (init?.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(url.toString(), { ...init, headers });
  if (!response.ok) throw new Error(await parseError(response));
  return response.json() as Promise<T>;
}

export type WarehouseGapItem = {
  kind: 'excel_only' | 'pdf_only' | 'missing_location';
  invoiceNo: string;
  recipientName?: string;
  vendorName?: string;
  isSingle?: boolean;
  barcodes?: string[];
  emptyBarcodes?: string[];
  missingLocation?: boolean;
  hasPdf?: boolean;
  fileId?: number;
  pageIndex?: number;
  filename?: string;
  status: 'open' | 'scanned';
  scannedBarcode?: string;
  scannedAt?: string;
};

export type WarehouseGaps = {
  excelOnly: WarehouseGapItem[];
  pdfOnly: WarehouseGapItem[];
  missingLocation: WarehouseGapItem[];
  excelOnlyOpen: number;
  pdfOnlyOpen: number;
  missingLocationOpen: number;
  openCount: number;
};

export type WarehouseDashboard = {
  openOrders: number;
  urgentOrders: number;
  pdfMatched: number;
  missingPdf: number;
  missingPdfInvoices?: { invoiceNo: string; recipientName: string; vendorName: string }[];
  pendingPrintJobs: number;
  markedOpen?: number;
  markMin?: number | null;
  markMax?: number | null;
  lastMarkMin?: number | null;
  lastMarkMax?: number | null;
  unmarkedCombo?: number;
  pdfBatches?: {
    fileId: number;
    seq: number;
    filename: string;
    pageCount: number;
    createdAt: string;
    comboCount: number;
    markedCount?: number;
    markMin?: number | null;
    markMax?: number | null;
  }[];
  vendors?: { name: string; comboCount: number; markedCount?: number; markMin?: number | null; markMax?: number | null }[];
  comboOpen?: number;
  markRanges?: { startNo: number; endNo: number; count: number }[];
  gaps?: WarehouseGaps;
};

export type WarehouseOrder = {
  invoiceNo: string;
  orderedAt: string;
  status: string;
  urgent: boolean;
  recipientName: string;
  phone: string;
  orderNo: string;
  lines: number;
  qty: number;
  hasPdf: boolean;
  markNo: number | null;
  isSingle: boolean;
  vendorName?: string;
  pdfFileId?: number | null;
  missingLocation?: boolean;
  locations?: string[];
};

export type UrgentItem = {
  invoiceNo: string;
  registeredBy: string;
  createdAt: string;
  name: string;
  phone: string;
  barcode: string;
  recipientName: string;
  orderPhone: string;
  vendorName: string;
  status: string;
  markNo: number | null;
  urgent: boolean;
};

export type PrintScope = {
  pdfFileId?: number | null;
  vendorName?: string | null;
  startNo?: number | null;
  endNo?: number | null;
};

export type UrgentCandidate = {
  invoiceNo: string;
  recipientName: string;
  phone: string;
  urgent: boolean;
  reasons: string[];
  score: number;
};

export type PrintJob = {
  batchId: string;
  status: string;
  invoiceCount: number;
  createdAt: string;
  completedAt: string | null;
  stage: string | null;
  cartId: string | null;
};

export type LiveBin = {
  no: number;
  status: string;
  markNo?: number | null;
  invoiceTail?: string | null;
};

export type LiveBatch = {
  batchId: string;
  cartId: string;
  batchNo?: string;
  worker: string;
  stage: string;
  stageLabel: string;
  markStart?: number | null;
  markEnd?: number | null;
  binCount: number;
  productName: string;
  barcode: string;
  location: string;
  productIndex: { current: number; total: number };
  progress: { doneProducts: number; totalProducts: number; doneUnits: number; totalUnits: number };
  bins: LiveBin[];
  totes: { id: string; label: string; filled: number; capacity: number }[];
};

export type LiveReverseItem = {
  invoiceNo: string;
  barcode?: string;
  name?: string;
  recipientName?: string;
  reverseStatus?: string;
  status?: string;
};

export type WarehouseLive = {
  revision: number;
  kind: string;
  updatedAt: string;
  outbound: {
    openOrders: number;
    urgentOrders: number;
    missingPdf: number;
    gaps?: WarehouseGaps;
    markedOpen?: number;
    unmarkedCombo?: number;
    comboOpen: number;
    comboAssigned: number;
    comboPicked?: number;
    singleOpen: number;
    singleAssigned: number;
    singlePicked: number;
    singleIssued: number;
    markMin?: number | null;
    markMax?: number | null;
  };
  picking: { activeCount: number; batches: LiveBatch[] };
  reverse: {
    pendingCount: number;
    claimedCount: number;
    issuedCount: number;
    pending: LiveReverseItem[];
    claimed: LiveReverseItem[];
    issued: LiveReverseItem[];
  };
  events: { kind: string; message: string; createdAt: string }[];
};

export function getDashboard() {
  return request<WarehouseDashboard>('/picking/dashboard');
}

export function getLive() {
  return request<WarehouseLive>('/picking/live');
}

export function liveStreamUrl() {
  const auth = token();
  const url = new URL(`${API_BASE}/picking/live/stream`);
  if (auth) url.searchParams.set('token', auth);
  return url.toString();
}

export function getOrders(page?: number, pageSize = 20) {
  const query = page ? `?page=${page}&pageSize=${pageSize}` : '';
  return request<{ orders: WarehouseOrder[]; total: number; page: number; pageSize: number }>(`/picking/orders${query}`);
}

export function getUrgentList() {
  return request<{ items: UrgentItem[] }>('/picking/urgent');
}

export function getPrintJobs() {
  return request<{ jobs: PrintJob[] }>('/picking/print-jobs');
}

export async function uploadExcel(file: File) {
  const body = new FormData();
  body.append('file', file);
  return request<{ invoices: number; lines: number; skippedAssigned: number; warnings: string[] }>(
    '/picking/orders/excel',
    { method: 'POST', body },
  );
}

export async function uploadPdf(file: File) {
  const body = new FormData();
  body.append('file', file);
  return request<{ fileId: number; pages: number; matched: number; unmatched: number; filename: string }>(
    '/picking/orders/pdf',
    { method: 'POST', body },
  );
}

export function scanGap(payload: {
  kind: WarehouseGapItem['kind'];
  invoiceNo: string;
  barcode: string;
  fileId?: number;
  pageIndex?: number;
}) {
  return request<{
    ok: boolean;
    kind: string;
    invoiceNo: string;
    barcode: string;
    printed: boolean;
    fileId?: number;
    pageIndex?: number;
    message: string;
  }>('/picking/gaps/scan', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchGapPdfBlob(fileId: number, pageIndex: number) {
  const auth = token();
  const url = new URL(`${API_BASE}/picking/gaps/pdf`);
  url.searchParams.set('fileId', String(fileId));
  url.searchParams.set('pageIndex', String(pageIndex));
  if (auth) url.searchParams.set('token', auth);
  const headers = new Headers();
  if (auth) headers.set('Authorization', `Bearer ${auth}`);
  const response = await fetch(url.toString(), { headers });
  if (!response.ok) throw new Error(await parseError(response));
  return response.blob();
}

export function searchUrgent(payload: { query?: string; name?: string; phone?: string; barcode?: string; invoiceNo?: string }) {
  return request<{ candidates: UrgentCandidate[] }>('/picking/urgent/search', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function registerUrgent(payload: { name?: string; phone?: string; barcode?: string; invoiceNo: string }) {
  return request<{ ok: boolean; invoiceNo: string; items: UrgentItem[] }>('/picking/urgent', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteUrgent(invoiceNo: string) {
  return request<{ ok: boolean; invoiceNo: string; marked: boolean; items: UrgentItem[] }>(
    `/picking/urgent/${encodeURIComponent(invoiceNo)}`,
    { method: 'DELETE' },
  );
}

export function completePrintJob(batchId: string) {
  return request(`/picking/print-jobs/${encodeURIComponent(batchId)}/complete`, { method: 'POST' });
}

export function printPdfUrl(batchId: string) {
  const auth = token();
  const url = new URL(`${API_BASE}/picking/print-jobs/${encodeURIComponent(batchId)}/pdf`);
  if (auth) url.searchParams.set('token', auth);
  return url.toString();
}

export function assignMarks(scope: PrintScope = {}) {
  return request<{
    assignedCount: number;
    markedOpen: number;
    markMin: number | null;
    markMax: number | null;
    unmarkedCombo: number;
    skippedNoPdf: string[];
  }>('/picking/marks/assign', { method: 'POST', body: JSON.stringify(scope) });
}

export function printMarkedInvoices(scope: PrintScope = {}) {
  return request<{ startNo: number; endNo: number; invoiceCount: number; invoices: { invoiceNo: string; markNo: number }[] }>(
    '/picking/marks/print',
    {
      method: 'POST',
      body: JSON.stringify(scope),
    },
  );
}

export function markPdfUrl(scope: PrintScope = {}) {
  const auth = token();
  const url = new URL(`${API_BASE}/picking/marks/pdf`);
  if (scope.pdfFileId) url.searchParams.set('pdfFileId', String(scope.pdfFileId));
  if (scope.vendorName) url.searchParams.set('vendorName', scope.vendorName);
  if (scope.startNo) url.searchParams.set('startNo', String(scope.startNo));
  if (scope.endNo) url.searchParams.set('endNo', String(scope.endNo));
  if (auth) url.searchParams.set('token', auth);
  return url.toString();
}

export async function fetchMarkPdfBlob(scope: PrintScope = {}) {
  const auth = token();
  const url = new URL(markPdfUrl(scope));
  const headers = new Headers();
  if (auth) headers.set('Authorization', `Bearer ${auth}`);
  const response = await fetch(url.toString(), { headers });
  if (!response.ok) throw new Error(await parseError(response));
  return response.blob();
}

export function printPdfBlob(blob: Blob) {
  const blobUrl = URL.createObjectURL(blob);
  const iframe = document.createElement('iframe');
  iframe.setAttribute('data-testid', 'invoice-print-frame');
  iframe.style.position = 'fixed';
  iframe.style.right = '0';
  iframe.style.bottom = '0';
  iframe.style.width = '0';
  iframe.style.height = '0';
  iframe.style.border = '0';
  document.body.appendChild(iframe);
  const cleanup = () => {
    window.setTimeout(() => {
      iframe.remove();
      URL.revokeObjectURL(blobUrl);
    }, 60_000);
  };
  iframe.onload = () => {
    try {
      iframe.contentWindow?.focus();
      iframe.contentWindow?.print();
    } catch {
      window.open(blobUrl, '_blank', 'noopener,noreferrer');
    }
    cleanup();
  };
  iframe.src = blobUrl;
}
