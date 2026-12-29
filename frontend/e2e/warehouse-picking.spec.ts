import { expect, test, type Page } from '@playwright/test';
import { installApi, seedSession, STAFF } from './support/api';

const URL = '/warehouse/picking?adapter=mock&print=0&latency=0&dev=1';

async function open(page: Page, url = URL) {
  await seedSession(page, STAFF);
  await installApi(page, STAFF);
  await page.goto(url);
  await expect(page.getByTestId('start-panel')).toBeVisible();
}

async function start(page: Page, mode?: 'multi_only' | 'multi_single' | 'single_only') {
  if (mode) await page.getByTestId(`mode-${mode}`).click();
  await expect(page.getByTestId('start-button')).toBeEnabled();
  await page.getByTestId('start-button').click();
  await expect(page.getByTestId('print-gate')).toBeVisible();
  await expect(page.getByTestId('begin-button')).toBeEnabled();
  await page.getByTestId('begin-button').click();
  await expect(page.getByTestId('picking-body')).toBeVisible();
}

const scanCurrent = (page: Page) => page.getByTestId('dev-scan-ok').click();
const mockCalls = (page: Page) =>
  page.evaluate(() => (window as unknown as { __pickingMock: { calls: Record<string, number> } }).__pickingMock.calls);

/** 점등된 목적지를 모두 터치해 현재 상품을 끝낸다. */
async function finishProduct(page: Page) {
  const lit = page.locator('[data-status="lit"]');
  await expect(lit.first()).toBeVisible();
  for (let i = 0; i < 40 && (await lit.count()) > 0; i++) {
    // 직전 터치가 반영되는 사이 사라질 수 있으므로 짧게만 기다린다.
    await lit.first().click({ timeout: 1500 }).catch(() => {});
    await page.waitForTimeout(40);
  }
}

test.describe('창고 하이브리드 카트피킹 (Mock)', () => {
  test('기획안 그림 1·2 시나리오: 스캔 → 점등 → 터치 소등 → 진행률', async ({ page }) => {
    await open(page);
    await start(page);

    // 스캔 전에는 모두 꺼져 있고 총 수량만 보인다.
    await expect(page.getByTestId('product-name')).toHaveText('베이직 티셔츠 / BLACK / M');
    await expect(page.getByTestId('product-location')).toContainText('A-02-01');
    await expect(page.getByTestId('total-qty')).toHaveText('20개');
    await expect(page.getByTestId('route-guide')).toBeVisible();
    await expect(page.getByTestId('route-guide')).toHaveAttribute('data-move', 'same_cell');
    await expect(page.getByTestId('route-current-qty')).toHaveText('20개');
    await expect(page.getByTestId('route-next-qty')).toHaveText('2개');
    await expect(page.getByTestId('route-move')).toContainText('같은 칸');
    await expect(page.locator('[data-status="lit"]')).toHaveCount(0);
    await expect(page.getByTestId('guide')).toContainText('바코드를 스캔');

    await scanCurrent(page);

    for (const [no, qty] of [[2, 1], [7, 2], [19, 2], [24, 3]]) {
      await expect(page.getByTestId(`bin-${no}`)).toHaveAttribute('data-status', 'lit');
      await expect(page.getByTestId(`bin-${no}`)).toHaveAttribute('data-target', String(qty));
    }
    await expect(page.getByTestId('bin-1')).toHaveAttribute('data-status', 'idle');
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-status', 'lit');
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-target', '12');
    await expect(page.getByTestId('progress-text')).toContainText('0 / 20개');

    await page.getByTestId('bin-2').click();
    await expect(page.getByTestId('bin-2')).toHaveAttribute('data-status', 'done');
    await page.getByTestId('bin-7').click();
    await expect(page.getByTestId('bin-7')).toHaveAttribute('data-status', 'done');
    await expect(page.getByTestId('progress-text')).toContainText('3 / 20개');
    await expect(page.getByTestId('bin-19')).toHaveAttribute('data-status', 'lit');

    // 이미 끝난 빈 터치는 투입이 아니라 취소 확인창이다 → 서버 투입 수 변화 없음
    await page.getByTestId('bin-2').click();
    await expect(page.getByTestId('confirm-dialog')).toBeVisible();
    await page.getByRole('button', { name: '닫기' }).click();
    expect((await mockCalls(page)).put).toBe(2);
  });

  test('상품을 끝내면 완료 연출 후 다음 상품으로 자동 전환하고 단건은 수거함을 채운다', async ({ page }) => {
    await open(page);
    await start(page);
    await expect(page.getByTestId('product-index')).toHaveText('상품 1/6');
    await expect(page.getByTestId('next-preview')).toContainText('캡모자');

    await scanCurrent(page);
    await finishProduct(page);
    await expect(page.getByTestId('transition-banner')).toBeVisible();
    await expect(page.getByTestId('product-name')).toHaveText('캡모자 / NAVY / FREE');
    await expect(page.getByTestId('product-index')).toHaveText('상품 2/6');
    await expect(page.getByTestId('route-current-qty')).toHaveText('2개');
    await expect(page.getByTestId('next-preview')).toContainText('후드집업');
    await expect(page.getByTestId('guide')).toContainText('바코드를 스캔');
    await expect(page.getByTestId('tote-1-filled')).toContainText('12/50');
    await expect(page.getByTestId('bin-1')).toHaveAttribute('data-status', 'idle');
  });

  test('전체 흐름: 수거함 선채움 분배 → 피킹 완료 → 인계', async ({ page }) => {
    await open(page);
    await start(page);

    const names: string[] = [];
    for (let i = 0; i < 6; i++) {
      const name = (await page.getByTestId('product-name').textContent()) || '';
      names.push(name);
      await scanCurrent(page);
      if (name.startsWith('양말')) {
        // 12 + 5 = 17 → 수거함1 남은 33, 나머지 7은 수거함2
        await expect(page.getByTestId('tote-1')).toHaveAttribute('data-target', '33');
        await expect(page.getByTestId('tote-2')).toHaveAttribute('data-target', '7');
      }
      if (name.startsWith('USB')) {
        // 1~30번 송장에 없지만 동선에 있는 단건은 지시한다 (수거함2에 20)
        await expect(page.locator('[data-testid^="bin-"][data-status="lit"]')).toHaveCount(0);
        await expect(page.getByTestId('tote-2')).toHaveAttribute('data-target', '20');
      }
      await finishProduct(page);
      if (i < 5) await expect(page.getByTestId('product-name')).not.toHaveText(name);
    }
    expect(names.some((n) => n.startsWith('에코백'))).toBe(true);
    expect(names[0].startsWith('베이직')).toBe(true);
    expect(names[1].startsWith('캡모자')).toBe(true);

    await expect(page.getByTestId('done-screen')).toBeVisible();
    await expect(page.getByTestId('done-units')).toHaveText('108');
    await expect(page.getByTestId('done-held')).toHaveText('0');

    await page.getByTestId('handoff-top').click();
    await expect(page.getByTestId('handoff-top')).toContainText('인계됨');
    await page.getByTestId('handoff-bottom').click();
    await expect(page.getByTestId('handoff-bottom')).toContainText('인계됨');
    await page.getByTestId('new-batch').click();
    await expect(page.getByTestId('start-panel')).toBeVisible();
  });

  test('다른 상품 바코드(오스캔)는 경고만 하고 점등하지 않는다', async ({ page }) => {
    await open(page);
    await start(page);
    await page.getByTestId('dev-scan-wrong').click();
    await expect(page.getByTestId('guide')).toContainText('다른 상품');
    await expect(page.locator('[data-status="lit"]')).toHaveCount(0);
    await scanCurrent(page);
    await expect(page.getByTestId('bin-2')).toHaveAttribute('data-status', 'lit');
  });

  test('스캐너 입력(키보드 웨지)으로 스캔하고 포커스 표시가 켜진다', async ({ page }) => {
    await open(page);
    await start(page);
    await expect(page.getByTestId('scanner-status')).toHaveAttribute('data-focused', 'true');
    await page.keyboard.type('8801234567890');
    await page.keyboard.press('Enter');
    await expect(page.getByTestId('bin-24')).toHaveAttribute('data-status', 'lit');
  });

  test('투입 취소: 완료한 빈을 다시 점등한다', async ({ page }) => {
    await open(page);
    await start(page);
    await scanCurrent(page);
    await page.getByTestId('tote-1').click();
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-status', 'done');
    await expect(page.getByTestId('tote-1-filled')).toContainText('12/50');
    await page.getByTestId('tote-1').click();
    await page.getByTestId('confirm-ok').click();
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-status', 'lit');
    await expect(page.getByTestId('tote-1-filled')).toContainText('0/50');
  });

  test('결품/보류: 부족 수량만큼 단건 수거함부터 추천하고 보류 처리한다', async ({ page }) => {
    await open(page);
    await start(page);
    await scanCurrent(page);
    await page.getByTestId('hold-button').click();
    await expect(page.getByTestId('hold-dialog')).toBeVisible();
    for (let i = 0; i < 8; i++) await page.getByRole('button', { name: '수량 감소' }).click();
    // 필요 20, 집은 12 → 부족 8 → 단건 수거함(12)이 추천된다
    await expect(page.getByTestId('hold-item-tote:T1')).toHaveClass(/is-on/);
    await expect(page.getByTestId('hold-item-bin:2')).not.toHaveClass(/is-on/);
    await page.getByTestId('hold-submit').click();
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-status', 'held');
    await expect(page.getByTestId('progress-text')).toContainText('보류 12');
    await expect(page.getByTestId('tote-1-filled')).toContainText('0/50');

    // 남은 빈을 끝내면 보류가 있어도 다음 상품으로 넘어간다
    await finishProduct(page);
    await expect(page.getByTestId('product-name')).toHaveText('캡모자 / NAVY / FREE');
  });

  test('저장 실패(응답 유실) 후 재시도해도 한 번만 처리된다', async ({ page }) => {
    await open(page);
    await start(page);
    await scanCurrent(page);

    await page.getByTestId('dev-fail-after').click();
    await page.getByTestId('bin-2').click();
    await expect(page.getByTestId('error-toast')).toBeVisible();
    await expect(page.getByTestId('net-status')).toContainText('오프라인');

    await page.getByTestId('error-retry').click();
    await expect(page.getByTestId('bin-2')).toHaveAttribute('data-status', 'done');
    await expect(page.getByTestId('net-status')).toContainText('온라인');
    expect((await mockCalls(page)).put).toBe(1);
    await expect(page.getByTestId('progress-text')).toContainText('1 / 20개');
  });

  test('저장 실패(전송 전) 후 재시도하면 처리된다', async ({ page }) => {
    await open(page);
    await start(page);
    await scanCurrent(page);
    await page.getByTestId('dev-fail-before').click();
    await page.getByTestId('bin-7').click();
    await expect(page.getByTestId('error-toast')).toBeVisible();
    expect((await mockCalls(page)).put).toBe(0);
    await page.getByTestId('error-retry').click();
    await expect(page.getByTestId('bin-7')).toHaveAttribute('data-status', 'done');
    expect((await mockCalls(page)).put).toBe(1);
  });

  test('새로고침하면 서버 상태를 복원한다', async ({ page }) => {
    await open(page);
    await start(page);
    await scanCurrent(page);
    await page.getByTestId('bin-2').click();
    await expect(page.getByTestId('bin-2')).toHaveAttribute('data-status', 'done');
    page.on('dialog', (d) => void d.accept());
    await page.reload();
    await expect(page.getByTestId('picking-body')).toBeVisible();
    await expect(page.getByTestId('bin-2')).toHaveAttribute('data-status', 'done');
    await expect(page.getByTestId('bin-7')).toHaveAttribute('data-status', 'lit');
    await expect(page.getByTestId('progress-text')).toContainText('1 / 20개');
  });

  test('단건만 모드: 상단 빈 없이 하단 수거함만 쓴다', async ({ page }) => {
    await open(page);
    await start(page, 'single_only');
    await expect(page.getByTestId('bin-grid')).toHaveCount(0);
    await expect(page.getByTestId('product-index')).toHaveText('상품 1/4');
    await scanCurrent(page);
    await expect(page.getByTestId('total-qty')).toHaveText('12개');
    await finishProduct(page);
    await expect(page.getByTestId('product-name')).toHaveText('후드집업 / GRAY / L');
    await expect(page.getByTestId('total-qty')).toHaveText('5개');
  });

  test('합포장만 모드: 하단 수거함이 없고 단건 상품은 건너뛴다', async ({ page }) => {
    await open(page);
    await start(page, 'multi_only');
    await expect(page.getByTestId('tote-row')).toHaveCount(0);
    // 단건 전용 상품(USB 케이블)은 제외 → 4종
    await expect(page.getByTestId('product-index')).toHaveText('상품 1/5');
    await scanCurrent(page);
    await expect(page.getByTestId('total-qty')).toHaveText('8개');
  });

  test('단건 수거 중지: 이후 상품에서 하단 예약이 해제된다', async ({ page }) => {
    await open(page);
    await start(page);
    await page.getByTestId('menu-button').click();
    await page.getByTestId('menu-stop-single').click();
    await page.getByTestId('confirm-ok').click();
    await expect(page.getByTestId('product-index')).toHaveText('상품 1/5');
    await scanCurrent(page);
    await expect(page.getByTestId('total-qty')).toHaveText('8개');
    await expect(page.getByTestId('tote-1')).toHaveAttribute('data-status', 'idle');
  });

  test('1024×600 기준 화면에 모든 요소가 들어간다 (스크린샷)', async ({ page }) => {
    await page.setViewportSize({ width: 1024, height: 600 });
    await open(page, '/warehouse/picking?adapter=mock&print=0&latency=0');
    await start(page);
    await page.keyboard.type('8801234567890');
    await page.keyboard.press('Enter');
    await page.getByTestId('bin-2').click();
    await page.getByTestId('bin-7').click();
    await expect(page.getByTestId('progress-text')).toContainText('3 / 20개');
    const box = await page.getByTestId('picking-root').boundingBox();
    expect(box?.width).toBe(1024);
    const footer = await page.getByTestId('hold-button').boundingBox();
    expect((footer?.y ?? 0) + (footer?.height ?? 0)).toBeLessThanOrEqual(600);
    if (process.env.PICKING_SHOTS) {
      await page.screenshot({ path: '../docs/warehouse/screens/active-1024x600.png' });
    }
  });

  test('피킹 화면에서 서비스 워커가 등록되고 주문 데이터를 캐시하지 않는다', async ({ page }) => {
    await open(page, '/warehouse/picking?adapter=mock&print=0&latency=0');
    const sw = await page.evaluate(async () => {
      const reg = await navigator.serviceWorker.ready;
      const keys = await caches.keys();
      return { scope: reg.scope, script: reg.active?.scriptURL || '', caches: keys };
    });
    expect(sw.scope).toContain('/warehouse/picking');
    expect(sw.script).toContain('/warehouse-picking-sw.js');
    expect(sw.caches).toEqual([]);
  });
});

test.describe('창고 하이브리드 카트피킹 (API 어댑터)', () => {
  test.use({ serviceWorkers: 'block' });

  test('adapter=api 이면 Mock 대신 /picking API 스냅샷을 그린다', async ({ page }) => {
    await seedSession(page, STAFF);
    await installApi(page, STAFF);

    const snapshot = {
      batchId: 'B-API',
      version: 2,
      stage: 'await_scan',
      cart: {
        cartId: 'A01',
        batchNo: '001',
        mode: 'multi_single',
        binCount: 30,
        columns: 10,
        singleToteCount: 2,
        singleToteCapacity: 50,
        binCapacity: null,
      },
      print: { done: 30, total: 30 },
      product: {
        sku: '8801234567890',
        barcode: '8801234567890',
        name: '베이직 티셔츠 / BLACK / M',
        locations: ['A-02-01'],
        recommendedLocation: 'A-02-01',
      },
      next: { name: '후드집업 / GRAY / L', location: '3A-1-6-1' },
      productIndex: { current: 1, total: 5 },
      bins: Array.from({ length: 30 }, (_, i) => ({
        no: i + 1,
        status: 'idle',
        target: 0,
        done: 0,
      })),
      totes: [
        { id: 'T1', label: '1', status: 'idle', target: 0, done: 0, filled: 0, capacity: 50 },
        { id: 'T2', label: '2', status: 'idle', target: 0, done: 0, filled: 0, capacity: 50 },
      ],
      progress: { done: 0, held: 0, total: 20, topDone: 0, topTotal: 8, bottomDone: 0, bottomTotal: 12 },
      singleStopped: false,
      handedOff: { top: false, bottom: false },
      summary: { doneUnits: 0, heldUnits: 0, heldInvoices: 0, products: 5 },
    };

    await page.route(/http:\/\/localhost:8000\/picking\//, async (route) => {
      const path = route.request().url().split('?')[0].replace(/^https?:\/\/localhost:8000/, '');
      const method = route.request().method();
      if (path === '/picking/preview' && method === 'POST') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ invoices: 30, products: 5, singles: 77, stops: 5, overCapacityInvoices: 0 }),
        });
      }
      if (path === '/picking/batches' && method === 'POST') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ ...snapshot, stage: 'print_ready', version: 1 }),
        });
      }
      if (path === '/picking/batches/B-API/begin' && method === 'POST') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(snapshot) });
      }
      if (path === '/picking/batches/B-API' && method === 'GET') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(snapshot) });
      }
      return route.fulfill({ status: 404, contentType: 'application/json', body: JSON.stringify({ detail: '없음' }) });
    });

    await page.goto('/warehouse/picking?adapter=api');
    await expect(page.getByTestId('start-panel')).toBeVisible();
    await expect(page.getByTestId('start-preview')).toContainText('30');
    await page.getByTestId('start-button').click();
    await expect(page.getByTestId('print-gate')).toBeVisible();
    await page.getByTestId('begin-button').click();
    await expect(page.getByTestId('product-name')).toHaveText('베이직 티셔츠 / BLACK / M');
    await expect(page.getByTestId('guide')).toContainText('바코드를 스캔');
  });
});

