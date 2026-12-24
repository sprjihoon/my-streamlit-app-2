/* 틸리언 피킹 PWA. 주문·피킹 데이터는 캐시하지 않고 네트워크로만 통과시킨다. */
self.addEventListener('install', (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('fetch', (event) => {
  event.respondWith(fetch(event.request));
});
