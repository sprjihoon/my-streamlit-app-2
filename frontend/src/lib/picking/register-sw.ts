/** 피킹 화면에서만 서비스 워커를 등록한다. 실패해도 피킹 자체는 계속한다. */
export function registerPickingServiceWorker() {
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;
  void navigator.serviceWorker
    .register('/warehouse-picking-sw.js', { scope: '/warehouse/picking' })
    .catch(() => {
      /* 설치 실패는 무시 */
    });
}
