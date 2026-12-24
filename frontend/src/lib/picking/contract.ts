/**
 * 태블릿 어댑터와 백엔드가 공유하는 HTTP 경로.
 * OpenAPI 초안: docs/warehouse/picking-api.openapi.yaml
 */
export const PICKING_API = {
  preview: { method: 'POST', path: '/picking/preview' },
  start: { method: 'POST', path: '/picking/batches' },
  restore: { method: 'GET', path: '/picking/batches/{batchId}' },
  begin: { method: 'POST', path: '/picking/batches/{batchId}/begin' },
  scan: { method: 'POST', path: '/picking/batches/{batchId}/scan' },
  put: { method: 'POST', path: '/picking/batches/{batchId}/put' },
  undo: { method: 'POST', path: '/picking/batches/{batchId}/undo' },
  hold: { method: 'POST', path: '/picking/batches/{batchId}/hold' },
  stopSingle: { method: 'POST', path: '/picking/batches/{batchId}/stop-single' },
  handoff: { method: 'POST', path: '/picking/batches/{batchId}/handoff' },
  close: { method: 'POST', path: '/picking/batches/{batchId}/close' },
} as const;

export function pickingPath(template: string, batchId: string): string {
  return template.replace('{batchId}', encodeURIComponent(batchId));
}

export const PICKING_CONTRACT_PATHS = Object.values(PICKING_API).map(
  (item) => `${item.method} ${item.path}`,
);
