import type { PickingAdapter } from './adapter';
import { PICKING_API, pickingPath } from './contract';
import {
  PickingApiError,
  type HandoffPart,
  type HoldRequest,
  type PickingErrorCode,
  type PickingSnapshot,
  type PreviewResult,
  type PutRequest,
  type PutResponse,
  type ScanResponse,
  type StartRequest,
  type StopSingleRequest,
  type UndoRequest,
  type WorkScopeOption,
} from './types';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

type Json = Record<string, unknown>;

function token(): string {
  if (typeof window === 'undefined') return '';
  return window.localStorage.getItem('token') || '';
}

function codeFromStatus(status: number): PickingErrorCode {
  if (status === 401 || status === 403) return 'unauthorized';
  if (status === 409) return 'version_conflict';
  if (status >= 500) return 'server';
  return 'validation';
}

function readError(status: number, body: unknown): PickingApiError {
  const fallback = status === 401 ? '로그인이 필요합니다.' : '요청을 처리하지 못했습니다.';
  if (body && typeof body === 'object') {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) {
      return new PickingApiError(codeFromStatus(status), detail);
    }
    if (detail && typeof detail === 'object') {
      const item = detail as { code?: PickingErrorCode; message?: string; latest?: PickingSnapshot };
      return new PickingApiError(item.code || codeFromStatus(status), item.message || fallback, item.latest);
    }
    const message = (body as { message?: string }).message;
    if (message) return new PickingApiError(codeFromStatus(status), message);
  }
  return new PickingApiError(codeFromStatus(status), fallback);
}

async function request<T>(method: string, path: string, body?: Json, allow404 = false): Promise<T | null> {
  const auth = token();
  const url = new URL(`${API_URL}${path}`);
  if (auth) url.searchParams.set('token', auth);

  let response: Response;
  try {
    response = await fetch(url.toString(), {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(auth ? { Authorization: `Bearer ${auth}` } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new PickingApiError('network', '서버에 연결할 수 없습니다. 다시 시도해 주세요.');
  }

  if (allow404 && response.status === 404) return null;

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { message: text };
    }
  }
  if (!response.ok) throw readError(response.status, parsed);
  return parsed as T;
}

/** 실제 FastAPI `/picking` 서버와 통신한다. 화면은 Mock과 같은 스냅샷만 받는다. */
export function createApiAdapter(): PickingAdapter {
  return {
    kind: 'api',

    preview(req) {
      return request<PreviewResult>(PICKING_API.preview.method, PICKING_API.preview.path, req as unknown as Json) as Promise<PreviewResult>;
    },

    async workOptions() {
      const data = (await request<{
        markMin?: number | null;
        markMax?: number | null;
        markRanges?: WorkScopeOption['markRanges'];
        pdfBatches?: WorkScopeOption['pdfBatches'];
        vendors?: WorkScopeOption['vendors'];
      }>('GET', '/picking/dashboard')) as {
        markMin?: number | null;
        markMax?: number | null;
        markRanges?: WorkScopeOption['markRanges'];
        pdfBatches?: WorkScopeOption['pdfBatches'];
        vendors?: WorkScopeOption['vendors'];
      };
      return {
        markMin: data.markMin ?? null,
        markMax: data.markMax ?? null,
        markRanges: data.markRanges || [],
        pdfBatches: data.pdfBatches || [],
        vendors: data.vendors || [],
      };
    },

    start(req: StartRequest) {
      return request<PickingSnapshot>(PICKING_API.start.method, PICKING_API.start.path, req as unknown as Json) as Promise<PickingSnapshot>;
    },

    restore(batchId: string) {
      return request<PickingSnapshot>(
        PICKING_API.restore.method,
        pickingPath(PICKING_API.restore.path, batchId),
        undefined,
        true,
      );
    },

    beginPicking(batchId, requestId, expectedVersion) {
      return request<PickingSnapshot>(PICKING_API.begin.method, pickingPath(PICKING_API.begin.path, batchId), {
        requestId,
        expectedVersion,
      }) as Promise<PickingSnapshot>;
    },

    scan(batchId, barcode, requestId, expectedVersion) {
      return request<ScanResponse>(PICKING_API.scan.method, pickingPath(PICKING_API.scan.path, batchId), {
        barcode,
        requestId,
        expectedVersion,
      }) as Promise<ScanResponse>;
    },

    put(req: PutRequest) {
      return request<PutResponse>(PICKING_API.put.method, pickingPath(PICKING_API.put.path, req.batchId), {
        destination: req.destination,
        qty: req.qty,
        requestId: req.requestId,
        expectedVersion: req.expectedVersion,
      }) as Promise<PutResponse>;
    },

    undo(req: UndoRequest) {
      return request<PickingSnapshot>(PICKING_API.undo.method, pickingPath(PICKING_API.undo.path, req.batchId), {
        destination: req.destination,
        requestId: req.requestId,
        expectedVersion: req.expectedVersion,
      }) as Promise<PickingSnapshot>;
    },

    hold(req: HoldRequest) {
      return request<PutResponse>(PICKING_API.hold.method, pickingPath(PICKING_API.hold.path, req.batchId), {
        destinations: req.destinations,
        pickedQty: req.pickedQty,
        reason: req.reason,
        requestId: req.requestId,
        expectedVersion: req.expectedVersion,
      }) as Promise<PutResponse>;
    },

    stopSingle(req: StopSingleRequest) {
      return request<PickingSnapshot>(
        PICKING_API.stopSingle.method,
        pickingPath(PICKING_API.stopSingle.path, req.batchId),
        { requestId: req.requestId, expectedVersion: req.expectedVersion },
      ) as Promise<PickingSnapshot>;
    },

    handoff(batchId: string, part: HandoffPart, requestId: string, expectedVersion: number) {
      return request<PickingSnapshot>(PICKING_API.handoff.method, pickingPath(PICKING_API.handoff.path, batchId), {
        part,
        requestId,
        expectedVersion,
      }) as Promise<PickingSnapshot>;
    },

    async close(batchId: string) {
      await request(PICKING_API.close.method, pickingPath(PICKING_API.close.path, batchId), {});
    },
  };
}
