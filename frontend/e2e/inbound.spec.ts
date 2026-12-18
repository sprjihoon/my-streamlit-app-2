import { expect, test } from '@playwright/test';
import { ADMIN, STAFF, installApi, seedSession } from './support/api';

const SAMPLE_BATCH = {
  id: 'batch-1',
  vendor: '스프링',
  inbound_date: '2026-12-10',
  status: 'confirming',
  status_label: '수량 확인 중',
  memo: null,
  receipt_id: null,
  janggi_filename: null,
  janggi_date: null,
  janggi_no: null,
  wholesale: '도매',
  total_janggi_qty: 3,
  total_actual_qty: 2,
  total_missing_qty: 1,
  created_by: '관리자',
  closed_by: null,
  closed_at: null,
  created_at: '2026-12-10T01:00:00',
  updated_at: '2026-12-10T01:00:00',
};

async function stubInboundList(page: import('@playwright/test').Page, total = 1) {
  await page.route('http://localhost:8000/inbound/batches**', async (route) => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'GET' || url.pathname !== '/inbound/batches') {
      return route.fallback();
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ items: [SAMPLE_BATCH], total }),
    });
  });
}

test.beforeEach(async ({ page }) => {
  await seedSession(page, ADMIN);
  await installApi(page, ADMIN);
});

test('inbound list, overview, and share shell', async ({ page }) => {
  await page.goto('/inbound-log');
  await expect(page.getByRole('heading', { name: '입고일지' })).toBeVisible();
  await page.goto('/inbound-overview');
  await expect(page.getByRole('heading', { name: '통합 현황' })).toBeVisible();
  await page.goto('/share/demo-token');
  await expect(page.locator('aside.sidebar')).toHaveCount(0);
});

test('inbound item and photo endpoints are not called until the user asks', async ({ page }) => {
  const calls = await installApi(page, ADMIN);
  await page.goto('/inbound-log');
  await expect(page.getByRole('heading', { name: '입고일지' })).toBeVisible();
  expect(calls.some((call) => call.path.includes('/ocr-preview'))).toBe(false);
  expect(calls.some((call) => call.method === 'PATCH')).toBe(false);
  expect(calls.some((call) => call.path.includes('/close'))).toBe(false);
});

test('closing and grading buttons are absent on an empty inbound list', async ({ page }) => {
  await page.goto('/inbound-log');
  await expect(page.getByRole('button', { name: '마감' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '양품화' })).toHaveCount(0);
});

test('a row opens the batch and same-day view stays a separate button', async ({ page }) => {
  await stubInboundList(page);
  await page.goto('/inbound-log');
  await expect(page.getByRole('button', { name: '삭제' })).toBeVisible();
  await page.getByRole('button', { name: '같은 날' }).click();
  await expect(page).toHaveURL(/\/inbound-overview\/detail\?vendor=%EC%8A%A4%ED%94%84%EB%A7%81&date=2026-12-10/);
  await page.goto('/inbound-log');
  await page.getByRole('cell', { name: '스프링' }).click();
  await expect(page).toHaveURL(/\/inbound\/batch-1$/);
});

test('work screen records actual, normal, and defect on one line', async ({ page }) => {
  const batch = {
    ...SAMPLE_BATCH,
    items: [{
      id: 'item-1',
      batch_id: 'batch-1',
      line_no: 1,
      confirmed_by: null,
      item_wholesale: null,
      item_name: '티셔츠',
      option_text: null,
      unit_price: null,
      janggi_qty: 2,
      actual_qty: 0,
      normal_qty: 0,
      defect_qty: 0,
      missing_qty: 2,
      status: 'pending',
      status_label: '확인 전',
      matched_barcode: null,
      matched_vendor: null,
      matched_product: null,
      matched_option: null,
      match_confidence: 0,
      needs_matching: false,
      memo: null,
      supplier_location: null,
      supplier_contact: null,
      created_at: '2026-12-10T01:00:00',
      updated_at: null,
      actual_qty_confirmed: false,
      photo_decision: null,
      photos: [],
    }],
  };
  await page.route('http://localhost:8000/inbound/batches/batch-1', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(batch) });
  });
  await page.route('http://localhost:8000/inbound/batches/batch-1/inbox', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ photos: [], total: 0, unmatched: 0 }),
    });
  });
  await page.goto('/inbound/batch-1');
  await expect(page.getByText('티셔츠')).toBeVisible();
  await expect(page.getByRole('button', { name: '검품·양품화 완료' })).toHaveCount(0);
  await expect(page.getByText('실입고 2 = 정상 2 + 불량 0')).toBeVisible();
  await expect(page.locator('div').filter({ hasText: /^미입고$/ }).last().locator('xpath=following-sibling::div[1]')).toHaveText('0');

  const inputs = page.locator('input[inputmode="numeric"]');
  await inputs.nth(0).fill('2');
  await inputs.nth(1).fill('1');
  await inputs.nth(2).fill('1');
  await expect(page.getByText('실입고 2 = 정상 1 + 불량 1')).toBeVisible();
  await expect(page.locator('div').filter({ hasText: /^미입고$/ }).last().locator('xpath=following-sibling::div[1]')).toHaveText('0');

  const saved = page.waitForRequest((request) => request.method() === 'PATCH' && request.url().includes('/inbound/items/item-1'));
  await page.getByRole('button', { name: '수량 저장' }).click();
  const request = await saved;
  expect(request.postDataJSON()).toMatchObject({ actual_qty: 2, normal_qty: 1, defect_qty: 1 });
});

test('bot inbox photos sit below the item and the finish button', async ({ page }) => {
  await page.route('http://localhost:8000/inbound/batches/batch-1', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...SAMPLE_BATCH,
        items: [{
          id: 'item-1',
          batch_id: 'batch-1',
          line_no: 1,
          item_name: '티셔츠',
          janggi_qty: 2,
          actual_qty: 0,
          normal_qty: 0,
          defect_qty: 0,
          missing_qty: 2,
          status: 'pending',
          status_label: '확인 전',
          actual_qty_confirmed: false,
          photo_decision: null,
          photos: [],
        }],
      }),
    });
  });
  await page.route('http://localhost:8000/inbound/batches/batch-1/inbox', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        photos: [
          { id: 'photo-1', sha256: 'abc', filename: 'shirt.jpg', stored_filename: 'shirt.jpg', url: '/inbound/photos/shirt.jpg', item_id: null, matched: false, created_at: '2026-12-10T01:00:00' },
          { id: 'photo-2', sha256: 'def', filename: 'pants.jpg', stored_filename: 'pants.jpg', url: '/inbound/photos/pants.jpg', item_id: 'item-9', matched: true, created_at: '2026-12-10T01:00:00' },
        ],
        total: 2,
        unmatched: 1,
      }),
    });
  });
  await page.goto('/inbound/batch-1');
  const item = page.getByText('티셔츠');
  const finish = page.getByRole('button', { name: '입고 확인 완료' });
  const inbox = page.getByText(/봇 수집 제품사진/);
  await expect(item).toBeVisible();
  await expect(finish).toBeVisible();
  await expect(inbox).toBeVisible();
  const order = await page.evaluate(() => {
    const textOf = (selector: string) => document.body.innerText.indexOf(selector);
    return {
      item: textOf('티셔츠'),
      finish: textOf('입고 확인 완료'),
      inbox: textOf('봇 수집 제품사진'),
    };
  });
  expect(order.item).toBeGreaterThanOrEqual(0);
  expect(order.finish).toBeGreaterThan(order.item);
  expect(order.inbox).toBeGreaterThan(order.finish);
  await expect(page.getByRole('button', { name: /연결할 사진 \(1장\)/ })).toBeVisible();
  await expect(page.getByText('선택', { exact: true })).toHaveCount(1);
  await expect(page.getByText('다른품목')).toHaveCount(0);
  await expect(page.locator('.ops-photo-cap', { hasText: '미매칭' })).toBeVisible();
  await expect(page.locator('.ops-photo-cap', { hasText: '매칭완료' })).toBeVisible();
});

test('a bot link key unlocks edit buttons without a site login', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    localStorage.removeItem('isAdmin');
  });
  const batch = {
    ...SAMPLE_BATCH,
    items: [{
      id: 'item-1',
      batch_id: 'batch-1',
      line_no: 1,
      item_name: '티셔츠',
      janggi_qty: 2,
      actual_qty: 2,
      normal_qty: 2,
      defect_qty: 0,
      missing_qty: 0,
      status: 'confirmed',
      status_label: '확인',
      actual_qty_confirmed: true,
      photo_decision: 'none',
      photos: [],
    }],
  };
  await page.route('http://localhost:8000/inbound/batches/batch-1', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback();
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(batch) });
  });
  await page.route('http://localhost:8000/inbound/batches/batch-1/inbox', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ photos: [], total: 0, unmatched: 0 }),
    });
  });

  await page.goto('/inbound/batch-1');
  await expect(page.getByText('티셔츠')).toBeVisible();
  await expect(page.getByRole('button', { name: '수정', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /품목 추가/ })).toHaveCount(0);

  const payload = Buffer.from(JSON.stringify({ b: 'batch-1', u: 'works-1', n: '김입고', e: 9999999999 }), 'utf8').toString('base64url');
  const key = `${payload}.screen-only`;
  const authed = page.waitForRequest((request) => (
    request.method() === 'GET' && request.url().includes('/inbound/batches/batch-1') && !request.url().includes('/inbox')
  ));
  await page.goto(`/inbound/batch-1?key=${encodeURIComponent(key)}`);
  const request = await authed;
  expect(request.headers().authorization).toBe(`Inbound ${key}`);
  await expect(page.getByRole('button', { name: '수정', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '삭제', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /품목 추가/ })).toBeVisible();
  await expect(page.getByText('장끼 재분석')).toBeVisible();
  await expect(page.getByText('수량 전부 장끼와 동일')).toBeVisible();
  await expect(page.getByPlaceholder('이름을 입력하세요')).toHaveCount(0);
});

test('staff cannot see inbound delete and the next page asks for the following fifty', async ({ page }) => {
  await seedSession(page, STAFF);
  await installApi(page, STAFF);
  await stubInboundList(page, 51);
  await page.goto('/inbound-log');
  await expect(page.getByRole('button', { name: '삭제' })).toHaveCount(0);
  await expect(page.getByText('총 51건')).toBeVisible();
  const nextList = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return url.pathname === '/inbound/batches' && url.searchParams.get('offset') === '50';
  });
  await page.getByRole('button', { name: '다음' }).click();
  await nextList;
});
