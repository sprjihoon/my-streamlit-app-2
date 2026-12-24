import type {
  HandoffPart,
  HoldRequest,
  PickingSnapshot,
  PreviewResult,
  PutRequest,
  PutResponse,
  ScanResponse,
  StartRequest,
  StopSingleRequest,
  UndoRequest,
  WorkScopeOption,
} from './types';

/**
 * UI와 서버 사이의 유일한 경계.
 * 1단계에서는 MockPickingAdapter, 백엔드 연동 단계에서는 ApiPickingAdapter를 쓴다.
 * 모든 변경 요청은 requestId(멱등 키)와 expectedVersion을 함께 보낸다.
 */
export interface PickingAdapter {
  readonly kind: 'mock' | 'api';

  /** 시작 화면의 미리보기 (예상 송장·단건 수량 등) */
  preview(req: Omit<StartRequest, 'requestId'>): Promise<PreviewResult>;
  /** PDF 차수·업체명 선택 목록 */
  workOptions(): Promise<WorkScopeOption>;
  /** 배치 확정(원자적 예약) 후 스냅샷 */
  start(req: StartRequest): Promise<PickingSnapshot>;
  /** 새로고침/재접속 시 서버 상태 복원. 없으면 null */
  restore(batchId: string): Promise<PickingSnapshot | null>;
  /** 출력 완료 후 피킹 시작 */
  beginPicking(batchId: string, requestId: string, expectedVersion: number): Promise<PickingSnapshot>;

  scan(batchId: string, barcode: string, requestId: string, expectedVersion: number): Promise<ScanResponse>;
  put(req: PutRequest): Promise<PutResponse>;
  undo(req: UndoRequest): Promise<PickingSnapshot>;
  hold(req: HoldRequest): Promise<PutResponse>;
  stopSingle(req: StopSingleRequest): Promise<PickingSnapshot>;
  handoff(
    batchId: string,
    part: HandoffPart,
    requestId: string,
    expectedVersion: number,
  ): Promise<PickingSnapshot>;
  /** 작업 종료(배치 화면 닫기) */
  close(batchId: string): Promise<void>;
}
