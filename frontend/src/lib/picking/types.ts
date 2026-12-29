/**
 * 틸리언 하이브리드 카트피킹 - 화면/서버 공용 계약 타입
 *
 * 화면은 서버(또는 Mock 서버)가 돌려주는 스냅샷만 렌더링한다.
 * 수량·진행률·상태 전이는 어댑터 쪽에서 계산하고, UI는 계산하지 않는다.
 * 경로와 필드는 기획안 v2.0 §06의 제안이며 백엔드 연동 단계에서 확정한다.
 */

/** 피킹 모드: 합포장만 / 합포장+단건 / 단건만 */
export type PickMode = 'multi_only' | 'multi_single' | 'single_only';

export const PICK_MODE_LABEL: Record<PickMode, string> = {
  multi_only: '합포장만',
  multi_single: '합포장 + 단건',
  single_only: '단건만',
};

/** 작업 시작(배치 생성) 요청. 작업자가 태블릿에서 정한다. 카트 번호는 고르지 않는다. */
export interface StartRequest {
  cartId?: string;
  mode: PickMode;
  /** 출력된 마킹 송장의 시작번호 */
  markStart: number;
  /** 출력된 마킹 송장의 끝번호. 구간 길이 = 사용할 상단 빈 수 */
  markEnd: number;
  /** 단건 수거함 개수 (0~2). 합포장만 모드에서는 0 */
  singleToteCount: number;
  /** 단건 수거함 1개의 수량 용량 (기본 50) */
  singleToteCapacity: number;
  /** 상단 빈 1개의 수량 한도. null이면 제한 없음(기본) */
  binCapacity: number | null;
  /** 송장 PDF 업로드 차수. 없으면 전체 */
  pdfFileId?: number | null;
  /** 업체명. 없으면 전체 */
  vendorName?: string | null;
  /** 요청 ID(멱등 키) */
  requestId: string;
}

export interface MarkRangeOption {
  startNo: number;
  endNo: number;
  count: number;
}

export interface WorkScopeOption {
  markMin?: number | null;
  markMax?: number | null;
  markRanges?: MarkRangeOption[];
  pdfBatches: {
    fileId: number;
    seq: number;
    filename: string;
    comboCount: number;
    markedCount: number;
    markMin: number | null;
    markMax: number | null;
  }[];
  vendors: {
    name: string;
    comboCount: number;
    markedCount: number;
    markMin: number | null;
    markMax: number | null;
  }[];
}

export interface PreviewResult {
  invoices: number;
  products: number;
  /** 하단으로 예약되는 단건 수량 */
  singles: number;
  /** 방문 정지점(층-열-랙) 수 */
  stops: number;
  /** 상단 빈 한도를 넘는 주문 수 (경고용) */
  overCapacityInvoices: number;
}

export type BinStatus = 'idle' | 'lit' | 'done' | 'held';

export interface BinState {
  no: number;
  status: BinStatus;
  /** 현재 상품에서 이 빈에 넣을 수량. 해당 없으면 0 */
  target: number;
  /** 투입 완료 수량 */
  done: number;
  /** 긴급 주문 여부 (점등 시 표시) */
  urgent?: boolean;
  /** 송장 끝 4자리 (선택 표시) */
  invoiceTail?: string;
  /** 서버가 송장에 찍은 마킹 번호 */
  markNo?: number | null;
  /** 빈 한도 초과 경고 */
  overCapacity?: boolean;
}

export type ToteStatus = 'idle' | 'lit' | 'done' | 'held';

export interface ToteState {
  id: string;
  label: string;
  status: ToteStatus;
  /** 현재 상품에서 이 수거함에 넣을 수량 */
  target: number;
  done: number;
  /** 누적 수거 수량 / 용량 */
  filled: number;
  capacity: number;
}

export interface ProductInfo {
  sku: string;
  barcode: string;
  name: string;
  /** 위치 목록. 여러 곳에 있어도 한 곳에서 집으면 된다. */
  locations: string[];
  /** 동선상 추천 위치 */
  recommendedLocation: string;
}

export interface NextProductInfo {
  name: string;
  location: string;
  qty?: number;
}

export type RouteMove =
  | 'same_cell'
  | 'same_level'
  | 'same_rack'
  | 'same_aisle'
  | 'same_floor'
  | 'next_floor'
  | 'missing'
  | 'unknown'
  | 'last';

export interface RouteStop {
  name: string;
  location: string;
  qty: number;
  stop: string;
}

export interface RouteInfo {
  move: RouteMove;
  levelDelta: number;
  upcoming: RouteStop[];
}

export interface ProgressInfo {
  done: number;
  held: number;
  total: number;
  topDone: number;
  topTotal: number;
  bottomDone: number;
  bottomTotal: number;
}

export type PickStage =
  | 'printing' // 합포장 라벨 출력 중
  | 'print_ready' // PC 출력 송장을 빈에 꽂고 피킹 시작 대기
  | 'await_scan' // 현재 상품 스캔 대기
  | 'active' // 스캔 완료, 점등 상태
  | 'batch_done'; // 모든 상품 완료, 인계 대기

export interface CartInfo {
  cartId: string;
  batchNo: string;
  mode: PickMode;
  binCount: number;
  columns: number;
  singleToteCount: number;
  singleToteCapacity: number;
  binCapacity: number | null;
  markStart?: number | null;
  markEnd?: number | null;
}

export interface PickingSnapshot {
  batchId: string;
  /** 서버 버전. 변경 요청 시 예상 버전으로 전달한다. */
  version: number;
  stage: PickStage;
  cart: CartInfo;
  print: { done: number; total: number };
  /** 현재 상품 (batch_done이면 null) */
  product: ProductInfo | null;
  next: NextProductInfo | null;
  route?: RouteInfo | null;
  productIndex: { current: number; total: number };
  bins: BinState[];
  totes: ToteState[];
  progress: ProgressInfo;
  /** 단건 수거 중지 여부 */
  singleStopped: boolean;
  /** 인계 완료 여부 */
  handedOff: { top: boolean; bottom: boolean };
  /** 완료/보류 요약 (batch_done) */
  summary: { doneUnits: number; heldUnits: number; heldInvoices: number; products: number };
  /** 직전 스캔의 결과 알림 등 */
  notice?: { level: 'info' | 'warn' | 'error'; text: string } | null;
}

export type DestinationRef = { type: 'bin'; id: number } | { type: 'tote'; id: string };

export function destKey(ref: DestinationRef): string {
  return `${ref.type}:${ref.id}`;
}

export interface ScanResponse {
  snapshot: PickingSnapshot;
  result: 'ok' | 'mismatch' | 'duplicate' | 'not_ready';
  message: string;
}

export interface PutRequest {
  batchId: string;
  destination: DestinationRef;
  qty: number;
  requestId: string;
  expectedVersion: number;
}

export interface PutResponse {
  snapshot: PickingSnapshot;
  /** 이 투입으로 현재 상품이 모두 완료/보류되어 다음 상품으로 전환되었는가 */
  productCompleted: boolean;
  /** 전환 전 화면(완료 연출용) */
  completedSnapshot: PickingSnapshot | null;
}

export interface UndoRequest {
  batchId: string;
  destination: DestinationRef;
  requestId: string;
  expectedVersion: number;
}

export interface HoldRequest {
  batchId: string;
  destinations: DestinationRef[];
  /** 실제로 집은 수량 (기록용) */
  pickedQty: number;
  reason: string;
  requestId: string;
  expectedVersion: number;
}

export type HandoffPart = 'top' | 'bottom';

export interface StopSingleRequest {
  batchId: string;
  requestId: string;
  expectedVersion: number;
}

export type PickingErrorCode = 'network' | 'version_conflict' | 'validation' | 'unauthorized' | 'server';

export class PickingApiError extends Error {
  constructor(
    public code: PickingErrorCode,
    message: string,
    public latest?: PickingSnapshot,
  ) {
    super(message);
    this.name = 'PickingApiError';
  }
}
