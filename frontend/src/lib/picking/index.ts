import type { PickingAdapter } from './adapter';
import { createApiAdapter } from './api-adapter';
import { createMockAdapter, mockControl } from './mock-adapter';

/**
 * 화면이 쓸 어댑터를 고른다.
 * 기본은 서버 API. `?adapter=mock` 또는 `NEXT_PUBLIC_PICKING_ADAPTER=mock` 이면 Mock을 쓴다.
 *
 * Mock 전용 URL 파라미터(검토/테스트용):
 *   ?print=0    라벨 출력 시뮬레이션을 즉시 완료
 *   ?latency=0  응답 지연 제거
 */
export function createPickingAdapter(): PickingAdapter {
  const envMock = process.env.NEXT_PUBLIC_PICKING_ADAPTER === 'mock';
  let useApi = !envMock;
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search);
    const adapter = params.get('adapter');
    if (adapter === 'api') useApi = true;
    if (adapter === 'mock') useApi = false;
    if (!useApi) {
      const print = params.get('print');
      const latency = params.get('latency');
      if (print !== null && !Number.isNaN(Number(print))) mockControl.printMsPerLabel = Number(print);
      if (latency !== null && !Number.isNaN(Number(latency))) mockControl.latencyMs = Number(latency);
    }
  }
  return useApi ? createApiAdapter() : createMockAdapter();
}

export type { PickingAdapter } from './adapter';
export { PICKING_API, PICKING_CONTRACT_PATHS } from './contract';
