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

export type WarehouseDashboard = {
  openOrders: number;
  urgentOrders: number;
  pdfMatched: number;
  missingPdf: number;
  pendingPrintJobs: number;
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

export function getDashboard() {
  return request<WarehouseDashboard>('/picking/dashboard');
}

export function getOrders() {
  return request<{ orders: WarehouseOrder[] }>('/picking/orders');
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

export function searchUrgent(payload: { name: string; phone: string; barcode: string; invoiceNo: string }) {
  return request<{ candidates: UrgentCandidate[] }>('/picking/urgent/search', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function registerUrgent(payload: { name: string; phone: string; barcode: string; invoiceNo: string }) {
  return request<{ ok: boolean; invoiceNo: string }>('/picking/urgent', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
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
