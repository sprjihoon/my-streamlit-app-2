import type { PickingAdapter } from './adapter';
import {
  MOCK_CART_DEFAULT_BINS,
  MOCK_CART_ID,
  MOCK_CART_MAX_BINS,
  MOCK_COLUMNS,
  MOCK_PRODUCTS,
  MOCK_URGENT_BINS,
  mockInvoiceTail,
  type MockProduct,
} from './mock-data';
import { comparePickRoute, levelDelta, moveKind, stopKey } from './location';
import {
  PickingApiError,
  type BinState,
  type CartInfo,
  type DestinationRef,
  type HandoffPart,
  type HoldRequest,
  type PickStage,
  type PickingSnapshot,
  type PreviewResult,
  type PutRequest,
  type PutResponse,
  type ScanResponse,
  type StartRequest,
  type StopSingleRequest,
  type ToteState,
  type UndoRequest,
} from './types';

/**
 * Mock 서버. 서버가 해야 할 일(멱등 처리, 버전 검증, 상태 전이, 수량 분배, 복원)을
 * 브라우저 localStorage 위에서 그대로 흉내 낸다. UI는 이 결과(스냅샷)만 렌더링한다.
 */

const STORAGE_KEY = 'wp_mock_batch_v1';
const BATCH_NO_KEY = 'wp_mock_batch_no';
const SEEN_LIMIT = 30;

/** 개발용 제어판. 지연·실패 주입과 호출 횟수 확인에 쓴다. */
export const mockControl = {
  latencyMs: 120,
  /** 다음 변경 요청 1회를 실패시킨다. before=전송 전 실패, after=서버는 처리했으나 응답 유실 */
  failNext: null as null | 'before' | 'after',
  /** 라벨 1장당 출력 시뮬레이션 시간(ms). 0이면 즉시 완료 */
  printMsPerLabel: 40,
  /** 서버에 실제로 도달해 처리된 요청 수 */
  calls: { start: 0, scan: 0, put: 0, undo: 0, hold: 0, handoff: 0, stopSingle: 0 },
  /** 요청 시도 수(실패 포함) */
  attempts: 0,
};

if (typeof window !== 'undefined') {
  (window as unknown as { __pickingMock?: typeof mockControl }).__pickingMock = mockControl;
}

// ─── 내부 모델 ────────────────────────────────────────────

interface Dest {
  key: string;
  ref: DestinationRef;
  target: number;
  done: number;
  status: 'lit' | 'done' | 'held';
}

interface ProductRun {
  scanned: boolean;
  dests: Dest[];
}

interface MockTote {
  id: string;
  label: string;
  capacity: number;
  filled: number;
}

interface Batch {
  id: string;
  cart: CartInfo;
  stage: PickStage;
  print: { done: number; total: number };
  printStartedAt: number;
  products: MockProduct[];
  currentIndex: number;
  runs: ProductRun[];
  totes: MockTote[];
  singleStopped: boolean;
  handedOff: { top: boolean; bottom: boolean };
  version: number;
  seen: Record<string, unknown>;
  seenOrder: string[];
}

// ─── 저장소 ──────────────────────────────────────────────

function load(batchId?: string): Batch | null {
  if (typeof window === 'undefined') return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const batch = JSON.parse(raw) as Batch;
    if (batchId && batch.id !== batchId) return null;
    return batch;
  } catch {
    return null;
  }
}

function save(batch: Batch) {
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(batch));
}

function remember<T>(batch: Batch, requestId: string, response: T): T {
  batch.seen[requestId] = response;
  batch.seenOrder.push(requestId);
  while (batch.seenOrder.length > SEEN_LIMIT) {
    const old = batch.seenOrder.shift();
    if (old) delete batch.seen[old];
  }
  return response;
}

function nextBatchNo(): string {
  const current = Number(window.localStorage.getItem(BATCH_NO_KEY) || '0') + 1;
  window.localStorage.setItem(BATCH_NO_KEY, String(current));
  return String(current).padStart(3, '0');
}

// ─── 계획(배치 구성) ─────────────────────────────────────

type PlanInput = Pick<StartRequest, 'mode' | 'markStart' | 'markEnd' | 'singleToteCount' | 'singleToteCapacity'>;

function rangeCount(req: PlanInput): number {
  if (req.mode === 'single_only') return 0;
  return Math.max(0, req.markEnd - req.markStart + 1);
}

function assertRange(req: PlanInput) {
  if (req.mode === 'single_only') return;
  if (req.markStart < 1 || req.markEnd < req.markStart) {
    throw new PickingApiError('validation', '시작번호와 끝번호를 확인하세요.');
  }
  if (rangeCount(req) > MOCK_CART_MAX_BINS) {
    throw new PickingApiError('validation', `한 번에 사용할 수 있는 빈은 최대 ${MOCK_CART_MAX_BINS}개입니다.`);
  }
}

function planProducts(req: PlanInput): MockProduct[] {
  const useTop = req.mode !== 'single_only';
  const useSingle = req.mode !== 'multi_only' && req.singleToteCount > 0;
  let remainingCap = useSingle ? req.singleToteCount * req.singleToteCapacity : 0;
  const out: MockProduct[] = [];
  for (const product of MOCK_PRODUCTS) {
    const bins: Record<number, number> = {};
    if (useTop) {
      for (const [no, qty] of Object.entries(product.bins)) {
        const markNo = Number(no);
        if (markNo >= req.markStart && markNo <= req.markEnd) bins[markNo - req.markStart + 1] = qty;
      }
    }
    let singles = 0;
    if (useSingle) {
      singles = Math.min(product.singles, remainingCap);
      remainingCap -= singles;
    }
    if (Object.keys(bins).length === 0 && singles === 0) continue;
    out.push({ ...product, bins, singles });
  }
  out.sort((a, b) =>
    comparePickRoute(a.recommendedLocation, mockQty(a), b.recommendedLocation, mockQty(b), a.sku, b.sku),
  );
  return out;
}

function mockQty(product: MockProduct): number {
  return Object.values(product.bins).reduce((acc, qty) => acc + qty, 0) + product.singles;
}

function binTotals(products: MockProduct[]): Map<number, number> {
  const totals = new Map<number, number>();
  for (const p of products) {
    for (const [no, qty] of Object.entries(p.bins)) {
      totals.set(Number(no), (totals.get(Number(no)) || 0) + qty);
    }
  }
  return totals;
}

function isRelevant(b: Batch, product: MockProduct): boolean {
  return Object.keys(product.bins).length > 0 || (product.singles > 0 && !b.singleStopped && b.totes.length > 0);
}

function relevantIndexes(b: Batch): number[] {
  return b.products.map((p, i) => (isRelevant(b, p) ? i : -1)).filter((i) => i >= 0);
}

/** 현재 상태 기준 목적지 계획. 단건은 앞 수거함부터 용량만큼 채운다. */
function planDests(b: Batch, index: number): Dest[] {
  const product = b.products[index];
  const dests: Dest[] = [];
  Object.entries(product.bins)
    .map(([no, qty]) => [Number(no), qty] as const)
    .sort((a, c) => a[0] - c[0])
    .forEach(([no, qty]) => {
      dests.push({ key: `bin:${no}`, ref: { type: 'bin', id: no }, target: qty, done: 0, status: 'lit' });
    });
  if (product.singles > 0 && !b.singleStopped) {
    let remaining = product.singles;
    for (const tote of b.totes) {
      const take = Math.min(Math.max(0, tote.capacity - tote.filled), remaining);
      if (take > 0) {
        dests.push({ key: `tote:${tote.id}`, ref: { type: 'tote', id: tote.id }, target: take, done: 0, status: 'lit' });
        remaining -= take;
      }
    }
  }
  return dests;
}

// ─── 스냅샷 ──────────────────────────────────────────────

function currentDests(b: Batch): Dest[] {
  if (b.stage !== 'await_scan' && b.stage !== 'active') return [];
  const run = b.runs[b.currentIndex];
  return run?.scanned ? run.dests : planDests(b, b.currentIndex);
}

function snapshotOf(b: Batch, notice: PickingSnapshot['notice'] = null): PickingSnapshot {
  const dests = currentDests(b);
  const scanned = b.stage === 'active';
  const product = b.stage === 'await_scan' || b.stage === 'active' ? b.products[b.currentIndex] : null;
  const totals = binTotals(b.products);
  const binCount = b.cart.mode === 'single_only' ? 0 : b.cart.binCount;
  const markStart = b.cart.markStart ?? 1;

  const bins: BinState[] = [];
  for (let no = 1; no <= binCount; no++) {
    const dest = dests.find((d) => d.key === `bin:${no}`);
    const markNo = markStart + no - 1;
    bins.push({
      no,
      status: scanned && dest ? dest.status : 'idle',
      target: dest?.target ?? 0,
      done: dest?.done ?? 0,
      urgent: MOCK_URGENT_BINS.has(markNo),
      invoiceTail: mockInvoiceTail(markNo),
      markNo,
      overCapacity: b.cart.binCapacity != null && (totals.get(no) || 0) > b.cart.binCapacity,
    });
  }

  const totes: ToteState[] = b.totes.map((t) => {
    const dest = dests.find((d) => d.key === `tote:${t.id}`);
    return {
      id: t.id,
      label: t.label,
      status: scanned && dest ? dest.status : 'idle',
      target: dest?.target ?? 0,
      done: dest?.done ?? 0,
      filled: t.filled,
      capacity: t.capacity,
    };
  });

  const sum = (list: Dest[], pick: (d: Dest) => number) => list.reduce((acc, d) => acc + pick(d), 0);
  const top = dests.filter((d) => d.ref.type === 'bin');
  const bottom = dests.filter((d) => d.ref.type === 'tote');

  const all = b.runs.flatMap((r) => r.dests);
  const heldDests = all.filter((d) => d.status === 'held');

  const rel = relevantIndexes(b);
  const pos = rel.indexOf(b.currentIndex);
  const nextIndex = rel.find((i) => i > b.currentIndex);
  const nextProduct = nextIndex !== undefined ? b.products[nextIndex] : null;

  return {
    batchId: b.id,
    version: b.version,
    stage: b.stage,
    cart: b.cart,
    print: b.print,
    product: product
      ? {
          sku: product.sku,
          barcode: product.barcode,
          name: product.name,
          locations: product.locations,
          recommendedLocation: product.recommendedLocation,
        }
      : null,
    next: nextProduct
      ? { name: nextProduct.name, location: nextProduct.recommendedLocation, qty: mockQty(nextProduct) }
      : null,
    route: product
      ? {
          move: moveKind(product.recommendedLocation, nextProduct?.recommendedLocation ?? null),
          levelDelta: levelDelta(product.recommendedLocation, nextProduct?.recommendedLocation ?? null),
          upcoming: rel
            .slice(Math.max(0, rel.indexOf(b.currentIndex)))
            .slice(0, 5)
            .map((i) => {
              const item = b.products[i];
              return {
                name: item.name,
                location: item.recommendedLocation,
                qty: mockQty(item),
                stop: stopKey(item.recommendedLocation),
              };
            }),
        }
      : null,
    productIndex: {
      current: b.stage === 'batch_done' ? rel.length : pos >= 0 ? pos + 1 : 0,
      total: rel.length,
    },
    bins,
    totes,
    progress: {
      done: sum(dests, (d) => d.done),
      held: sum(dests.filter((d) => d.status === 'held'), (d) => d.target),
      total: sum(dests, (d) => d.target),
      topDone: sum(top, (d) => d.done),
      topTotal: sum(top, (d) => d.target),
      bottomDone: sum(bottom, (d) => d.done),
      bottomTotal: sum(bottom, (d) => d.target),
    },
    singleStopped: b.singleStopped,
    handedOff: b.handedOff,
    summary: {
      doneUnits: sum(all, (d) => d.done),
      heldUnits: sum(heldDests, (d) => d.target),
      heldInvoices: heldDests.filter((d) => d.ref.type === 'bin').length,
      products: rel.length,
    },
    notice,
  };
}

// ─── 상태 전이 ───────────────────────────────────────────

function tick(b: Batch) {
  if (b.stage !== 'printing') return;
  const ms = mockControl.printMsPerLabel;
  const done = ms <= 0 ? b.print.total : Math.min(b.print.total, Math.floor((Date.now() - b.printStartedAt) / ms));
  b.print.done = done;
  if (done >= b.print.total) b.stage = 'print_ready';
}

function advance(b: Batch) {
  const next = relevantIndexes(b).find((i) => i > b.currentIndex);
  if (next === undefined) {
    b.stage = 'batch_done';
  } else {
    b.currentIndex = next;
    b.stage = 'await_scan';
  }
}

/** 모든 활성 목적지가 완료/보류면 다음 상품으로 전환한다. */
function completeIfDone(b: Batch): { completed: boolean; before: PickingSnapshot | null } {
  const run = b.runs[b.currentIndex];
  if (!run || !run.scanned || run.dests.some((d) => d.status === 'lit')) return { completed: false, before: null };
  const before = snapshotOf(b);
  advance(b);
  return { completed: true, before };
}

function findDest(b: Batch, ref: DestinationRef): Dest {
  const run = b.runs[b.currentIndex];
  const dest = run?.dests.find((d) => d.key === `${ref.type}:${ref.id}`);
  if (!dest) throw new PickingApiError('validation', '현재 상품에 해당하는 목적지가 아닙니다.', snapshotOf(b));
  return dest;
}

function ensureVersion(b: Batch, expected: number) {
  if (expected !== b.version) {
    throw new PickingApiError('version_conflict', '다른 곳에서 상태가 바뀌었습니다. 최신 상태로 갱신합니다.', snapshotOf(b));
  }
}

function applyTote(b: Batch, ref: DestinationRef, delta: number) {
  if (ref.type !== 'tote') return;
  const tote = b.totes.find((t) => t.id === ref.id);
  if (tote) tote.filled = Math.max(0, tote.filled + delta);
}

// ─── 통신 시뮬레이션 ─────────────────────────────────────

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function simulate<T>(mutating: boolean, work: () => T): Promise<T> {
  mockControl.attempts += 1;
  await sleep(mockControl.latencyMs);
  if (mutating && mockControl.failNext === 'before') {
    mockControl.failNext = null;
    throw new PickingApiError('network', '서버에 연결할 수 없습니다. 다시 시도해 주세요.');
  }
  const result = work();
  if (mutating && mockControl.failNext === 'after') {
    mockControl.failNext = null;
    throw new PickingApiError('network', '응답을 받지 못했습니다. 다시 시도해 주세요.');
  }
  return result;
}

function need(batchId: string): Batch {
  const b = load(batchId);
  if (!b) throw new PickingApiError('validation', '작업을 찾을 수 없습니다.');
  tick(b);
  return b;
}

// ─── 어댑터 ──────────────────────────────────────────────

export function createMockAdapter(): PickingAdapter {
  return {
    kind: 'mock',

    async workOptions() {
      return {
        markMin: 1,
        markMax: MOCK_CART_DEFAULT_BINS,
        markRanges: [{ startNo: 1, endNo: MOCK_CART_DEFAULT_BINS, count: MOCK_CART_DEFAULT_BINS }],
        pdfBatches: [],
        vendors: [],
      };
    },

    async preview(req) {
      return simulate(false, (): PreviewResult => {
        assertRange(req);
        const products = planProducts(req);
        const totals = binTotals(products);
        const over =
          req.binCapacity != null ? [...totals.values()].filter((total) => total > (req.binCapacity as number)).length : 0;
        return {
          invoices: rangeCount(req),
          products: products.length,
          singles: products.reduce((acc, p) => acc + p.singles, 0),
          stops: new Set(products.map((p) => stopKey(p.recommendedLocation))).size,
          overCapacityInvoices: over,
        };
      });
    },

    async start(req) {
      return simulate(true, () => {
        const existing = load();
        if (existing?.seen[req.requestId]) return existing.seen[req.requestId] as PickingSnapshot;
        mockControl.calls.start += 1;

        assertRange(req);
        const products = planProducts(req);
        if (products.length === 0) {
          throw new PickingApiError('validation', '배정할 주문이 없습니다. 설정을 바꿔 다시 시도하세요.');
        }
        const useTop = req.mode !== 'single_only';
        const toteCount = req.mode === 'multi_only' ? 0 : req.singleToteCount;
        const invoiceCount = rangeCount(req);
        const batch: Batch = {
          id: `B-${Date.now()}`,
          cart: {
            cartId: req.cartId || MOCK_CART_ID,
            batchNo: nextBatchNo(),
            mode: req.mode,
            binCount: useTop ? invoiceCount : 0,
            columns: MOCK_COLUMNS,
            singleToteCount: toteCount,
            singleToteCapacity: req.singleToteCapacity,
            binCapacity: req.binCapacity,
            markStart: useTop ? req.markStart : null,
            markEnd: useTop ? req.markEnd : null,
          },
          stage: 'print_ready',
          print: { done: invoiceCount, total: invoiceCount },
          printStartedAt: Date.now(),
          products,
          currentIndex: 0,
          runs: products.map(() => ({ scanned: false, dests: [] })),
          totes: Array.from({ length: toteCount }, (_, i) => ({
            id: `T${i + 1}`,
            label: String(i + 1),
            capacity: req.singleToteCapacity,
            filled: 0,
          })),
          singleStopped: false,
          handedOff: { top: false, bottom: false },
          version: 1,
          seen: {},
          seenOrder: [],
        };
        tick(batch);
        const snapshot = snapshotOf(batch);
        remember(batch, req.requestId, snapshot);
        save(batch);
        return snapshot;
      });
    },

    async restore(batchId) {
      return simulate(false, () => {
        const b = load(batchId);
        if (!b) return null;
        tick(b);
        save(b);
        return snapshotOf(b);
      });
    },

    async beginPicking(batchId, requestId, expectedVersion) {
      return simulate(true, () => {
        const b = need(batchId);
        if (b.seen[requestId]) return b.seen[requestId] as PickingSnapshot;
        ensureVersion(b, expectedVersion);
        if (b.stage !== 'print_ready') {
          throw new PickingApiError('validation', '송장을 빈에 꽂은 뒤에 시작할 수 있습니다.', snapshotOf(b));
        }
        const first = relevantIndexes(b)[0];
        if (first === undefined) b.stage = 'batch_done';
        else {
          b.currentIndex = first;
          b.stage = 'await_scan';
        }
        b.version += 1;
        const snapshot = snapshotOf(b);
        remember(b, requestId, snapshot);
        save(b);
        return snapshot;
      });
    },

    async scan(batchId, barcode, requestId, expectedVersion): Promise<ScanResponse> {
      return simulate(true, () => {
        const b = need(batchId);
        if (b.seen[requestId]) return b.seen[requestId] as ScanResponse;
        mockControl.calls.scan += 1;
        const code = barcode.trim().toUpperCase();

        if (b.stage === 'active') {
          return {
            snapshot: snapshotOf(b),
            result: 'duplicate',
            message: '이미 스캔한 상품입니다. 점등된 빈에 넣고 터치하세요.',
          } satisfies ScanResponse;
        }
        if (b.stage !== 'await_scan') {
          return { snapshot: snapshotOf(b), result: 'not_ready', message: '지금은 스캔할 수 없습니다.' } satisfies ScanResponse;
        }
        const product = b.products[b.currentIndex];
        if (code !== product.barcode.toUpperCase()) {
          // 불일치: 경고만 하고 상태(버전)는 유지한다.
          return {
            snapshot: snapshotOf(b),
            result: 'mismatch',
            message: '다른 상품입니다. 현재 위치의 상품 바코드를 스캔하세요.',
          } satisfies ScanResponse;
        }
        ensureVersion(b, expectedVersion);
        const run = b.runs[b.currentIndex];
        run.dests = planDests(b, b.currentIndex);
        run.scanned = true;
        b.stage = 'active';
        b.version += 1;
        const response: ScanResponse = {
          snapshot: snapshotOf(b),
          result: 'ok',
          message: '점등된 빈에 상품을 넣고 터치하세요.',
        };
        remember(b, requestId, response);
        save(b);
        return response;
      });
    },

    async put(req: PutRequest): Promise<PutResponse> {
      return simulate(true, () => {
        const b = need(req.batchId);
        if (b.seen[req.requestId]) return b.seen[req.requestId] as PutResponse;
        ensureVersion(b, req.expectedVersion);
        if (b.stage !== 'active') {
          throw new PickingApiError('validation', '스캔 후에 투입할 수 있습니다.', snapshotOf(b));
        }
        const dest = findDest(b, req.destination);
        if (dest.status !== 'lit') {
          throw new PickingApiError('validation', '이미 처리된 목적지입니다.', snapshotOf(b));
        }
        if (req.qty !== dest.target) {
          throw new PickingApiError('validation', '투입 수량이 목표와 다릅니다.', snapshotOf(b));
        }
        mockControl.calls.put += 1;
        dest.status = 'done';
        dest.done = dest.target;
        applyTote(b, dest.ref, dest.done);
        const { completed, before } = completeIfDone(b);
        b.version += 1;
        const response: PutResponse = {
          snapshot: snapshotOf(b),
          productCompleted: completed,
          completedSnapshot: before ? { ...before, version: b.version } : null,
        };
        remember(b, req.requestId, response);
        save(b);
        return response;
      });
    },

    async undo(req: UndoRequest) {
      return simulate(true, () => {
        const b = need(req.batchId);
        if (b.seen[req.requestId]) return b.seen[req.requestId] as PickingSnapshot;
        ensureVersion(b, req.expectedVersion);
        if (b.stage !== 'active') {
          throw new PickingApiError('validation', '현재 상품에서만 투입을 취소할 수 있습니다.', snapshotOf(b));
        }
        const dest = findDest(b, req.destination);
        if (dest.status !== 'done') {
          throw new PickingApiError('validation', '완료된 목적지만 취소할 수 있습니다.', snapshotOf(b));
        }
        mockControl.calls.undo += 1;
        applyTote(b, dest.ref, -dest.done);
        dest.status = 'lit';
        dest.done = 0;
        b.version += 1;
        const snapshot = snapshotOf(b);
        remember(b, req.requestId, snapshot);
        save(b);
        return snapshot;
      });
    },

    async hold(req: HoldRequest): Promise<PutResponse> {
      return simulate(true, () => {
        const b = need(req.batchId);
        if (b.seen[req.requestId]) return b.seen[req.requestId] as PutResponse;
        ensureVersion(b, req.expectedVersion);
        if (b.stage !== 'active') {
          throw new PickingApiError('validation', '스캔한 상품에서만 보류할 수 있습니다.', snapshotOf(b));
        }
        if (req.destinations.length === 0) {
          throw new PickingApiError('validation', '보류할 빈을 선택하세요.', snapshotOf(b));
        }
        const targets = req.destinations.map((ref) => findDest(b, ref));
        if (targets.some((d) => d.status !== 'lit')) {
          throw new PickingApiError('validation', '이미 처리된 목적지가 포함되어 있습니다.', snapshotOf(b));
        }
        mockControl.calls.hold += 1;
        targets.forEach((d) => {
          d.status = 'held';
        });
        const { completed, before } = completeIfDone(b);
        b.version += 1;
        const response: PutResponse = {
          snapshot: snapshotOf(b),
          productCompleted: completed,
          completedSnapshot: before ? { ...before, version: b.version } : null,
        };
        remember(b, req.requestId, response);
        save(b);
        return response;
      });
    },

    async stopSingle(req: StopSingleRequest) {
      return simulate(true, () => {
        const b = need(req.batchId);
        if (b.seen[req.requestId]) return b.seen[req.requestId] as PickingSnapshot;
        ensureVersion(b, req.expectedVersion);
        mockControl.calls.stopSingle += 1;
        b.singleStopped = true;
        // 현재 상품에서 아직 수거하지 않은 하단 예약을 해제한다.
        const run = b.runs[b.currentIndex];
        if (run?.scanned) {
          run.dests.forEach((d) => {
            if (d.ref.type === 'tote' && d.status === 'lit') d.status = 'held';
          });
          completeIfDone(b);
        } else if (b.stage === 'await_scan' && !isRelevant(b, b.products[b.currentIndex])) {
          advance(b);
        }
        b.version += 1;
        const snapshot = snapshotOf(b, { level: 'info', text: '단건 수거를 중지했습니다. 미수거 예약을 해제했습니다.' });
        remember(b, req.requestId, snapshot);
        save(b);
        return snapshot;
      });
    },

    async handoff(batchId: string, part: HandoffPart, requestId: string, expectedVersion: number) {
      return simulate(true, () => {
        const b = need(batchId);
        if (b.seen[requestId]) return b.seen[requestId] as PickingSnapshot;
        ensureVersion(b, expectedVersion);
        if (b.stage !== 'batch_done') {
          throw new PickingApiError('validation', '모든 상품이 끝난 뒤에 인계할 수 있습니다.', snapshotOf(b));
        }
        mockControl.calls.handoff += 1;
        b.handedOff[part] = true;
        b.version += 1;
        const snapshot = snapshotOf(b);
        remember(b, requestId, snapshot);
        save(b);
        return snapshot;
      });
    },

    async close(batchId) {
      return simulate(false, () => {
        const b = load(batchId);
        if (b) window.localStorage.removeItem(STORAGE_KEY);
      });
    },
  };
}
