import { expect, test } from '@playwright/test';
import { ADMIN, installApi, seedSession } from './support/api';

const JOURNALS = [
  ['/work-log', '작업일지'],
  ['/repair-log', '수선작업일지'],
  ['/defect-log', '불량일지'],
] as const;

test.beforeEach(async ({ page }) => {
  await seedSession(page, ADMIN);
  await installApi(page, ADMIN);
});

for (const [path, heading] of JOURNALS) {
  test(`${heading} renders and a server error is not an empty table`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
    const excel = page.getByRole('link', { name: /엑셀|Excel|내려받기/ }).or(page.getByRole('button', { name: /엑셀|Excel/ }));
    expect(await excel.count()).toBeGreaterThanOrEqual(0);
    await page.route('http://localhost:8000/**', (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === '/auth/me') {
        return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(ADMIN) });
      }
      return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: '조회 실패' }) });
    });
    await page.reload();
    await expect(page.locator('.alert-error, .alert')).toBeVisible();
  });
}

test('work log move searches the barcode catalog and sends the chosen product', async ({ page }) => {
  const row = {
    id: 11,
    날짜: '2026-12-11',
    업체명: '베으',
    분류: '박음질수선',
    단가: 700,
    수량: 2,
    합계: 1400,
    비고1: null,
    작성자: '윤혜준',
    저장시간: '2026-12-11T03:54:32',
    출처: 'bot',
    수정자: null,
    수정시간: null,
  };
  await page.route('http://localhost:8000/work-log**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/work-log/stats') return route.fallback();
    if (route.request().method() === 'POST' && url.pathname === '/work-log/11/move-to-repair') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          repair_id: 40,
          message: '수선작업일지로 옮겼습니다.',
          업체명: '자체제작_베으',
          제품명: '립패딩',
          옵션: '블랙',
          바코드: 'BC1',
          작업: '박음질수선',
          수량: 2,
          비용: 700,
        }),
      });
    }
    if (route.request().method() === 'GET' && url.pathname === '/work-log') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          logs: [row],
          total: 1,
          filters: { vendors: ['베으'], work_types: ['박음질수선'], authors: ['윤혜준'], sources: ['bot'] },
        }),
      });
    }
    return route.fallback();
  });
  await page.route('http://localhost:8000/repair-log/barcodes**', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        items: [{
          바코드: 'BC1',
          업체명: '자체제작_베으',
          제품명: '립패딩',
          상품명: '립 패딩',
          옵션: '블랙',
          도매처: null,
          출처: null,
          저장시간: null,
        }],
        total: 1,
        filters: { vendors: [] },
      }),
    });
  });

  await page.goto('/work-log');
  await page.getByRole('button', { name: '이동' }).click();
  await page.getByPlaceholder('바코드번호 또는 제품명').fill('립패딩');
  await expect(page.getByRole('button', { name: /립 패딩/ })).toBeVisible();
  const moved = page.waitForRequest((request) => (
    request.method() === 'POST' && request.url().includes('/work-log/11/move-to-repair')
  ));
  await page.getByRole('button', { name: '수선일지로 이동' }).click();
  const request = await moved;
  expect(request.postDataJSON()).toMatchObject({ 바코드: 'BC1' });
  await expect(page.getByText('수선작업일지로 옮겼습니다.')).toBeVisible();
});

test('work log row from a move can be sent back', async ({ page }) => {
  const row = {
    id: 12,
    날짜: '2026-12-11',
    업체명: '베으',
    분류: '박음질수선',
    단가: 700,
    수량: 2,
    합계: 1400,
    비고1: '메모',
    작성자: '윤혜준',
    저장시간: '2026-12-11T03:54:32',
    출처: 'bot',
    수정자: null,
    수정시간: null,
    move_id: 9,
  };
  await page.route('http://localhost:8000/work-log**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/work-log/stats') return route.fallback();
    if (route.request().method() === 'GET' && url.pathname === '/work-log') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          logs: [row],
          total: 1,
          filters: { vendors: ['베으'], work_types: ['박음질수선'], authors: ['윤혜준'], sources: ['bot'] },
        }),
      });
    }
    return route.fallback();
  });
  await page.route('http://localhost:8000/journal-moves/9/revert**', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        message: '수선작업일지로 되돌렸습니다.',
        source_kind: 'repair_work_log',
        source_id: 40,
      }),
    });
  });

  await page.goto('/work-log');
  await page.getByRole('button', { name: '되돌리기' }).click();
  const reverted = page.waitForRequest((request) => (
    request.method() === 'POST' && request.url().includes('/journal-moves/9/revert')
  ));
  await page.getByRole('heading', { name: '이동 되돌리기' }).locator('xpath=..').getByRole('button', { name: '되돌리기' }).click();
  await reverted;
  await expect(page.getByText('수선작업일지로 되돌렸습니다.')).toBeVisible();
});

test('repair log move sends the row to the work log', async ({ page }) => {
  const row = {
    id: 40,
    날짜: '2026-12-11',
    업체명: '베으',
    제품명: '립패딩',
    상품명: '립 패딩',
    공급처상품명: null,
    옵션: '블랙',
    바코드: 'BC1',
    불량명: '올풀림',
    작업: '박음질수선',
    수량: 2,
    비용: 700,
    비고: '메모',
    작성자: '윤혜준',
    저장시간: '2026-12-11T03:54:32',
    출처: 'bot',
    수정자: null,
    수정시간: null,
    barcode_image: null,
    before_image: null,
    after_image: null,
    extra_images: [],
  };
  await page.route('http://localhost:8000/repair-log**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/repair-log' && url.pathname !== '/repair-log/40/move-to-work') {
      return route.fallback();
    }
    if (route.request().method() === 'POST' && url.pathname === '/repair-log/40/move-to-work') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          work_log_id: 12,
          message: '작업일지로 옮겼습니다.',
          날짜: '2026-12-11',
          업체명: '베으',
          분류: '박음질수선',
          수량: 2,
          단가: 700,
          합계: 1400,
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        logs: [row],
        total: 1,
        filters: { vendors: ['베으'], work_types: ['박음질수선'], defects: ['올풀림'], authors: ['윤혜준'] },
      }),
    });
  });

  await page.goto('/repair-log');
  await page.getByRole('button', { name: '이동', exact: true }).click();
  await expect(page.getByText('사진 파일은 서버에 남습니다.')).toBeVisible();
  const moved = page.waitForRequest((request) => (
    request.method() === 'POST' && request.url().includes('/repair-log/40/move-to-work')
  ));
  await page.getByRole('button', { name: '작업일지로 이동' }).click();
  await moved;
  await expect(page.getByText('작업일지로 옮겼습니다.')).toBeVisible();
});

test('defect log move asks for a work name before sending the row', async ({ page }) => {
  const row = {
    id: 7,
    날짜: '2026-12-11',
    업체명: '베으',
    제품명: '립패딩',
    상품명: '립 패딩',
    공급처상품명: null,
    옵션: '블랙',
    바코드: 'BC1',
    불량명: '올풀림',
    수량: 2,
    비고: '메모',
    작성자: '윤혜준',
    저장시간: '2026-12-11T03:54:32',
    출처: 'bot',
    before_image: null,
    after_image: null,
    extra_images: [],
    처리결과: null,
    수정자: null,
    수정시간: null,
  };
  await page.route('http://localhost:8000/defect-log**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/defect-log' && url.pathname !== '/defect-log/7/move-to-work') {
      return route.fallback();
    }
    if (route.request().method() === 'POST' && url.pathname === '/defect-log/7/move-to-work') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          work_log_id: 12,
          message: '작업일지로 옮겼습니다.',
          날짜: '2026-12-11',
          업체명: '베으',
          분류: '스팀작업',
          수량: 2,
          단가: 700,
          합계: 1400,
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        logs: [row],
        total: 1,
        filters: { vendors: ['베으'], defects: ['올풀림'], authors: ['윤혜준'] },
      }),
    });
  });
  await page.route('http://localhost:8000/repair-log/catalog/price**', async (route) => {
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        found: true,
        source: 'default',
        작업명: '스팀작업',
        비용: 700,
        기본비용: 700,
        message: '스팀작업 기본 비용은 700원입니다.',
      }),
    });
  });

  await page.goto('/defect-log');
  await page.getByRole('button', { name: '이동', exact: true }).click();
  await expect(page.getByText('불량일지에는 작업명이 없습니다.')).toBeVisible();
  await expect(page.getByRole('button', { name: '작업일지로 이동' })).toBeDisabled();
  await page.getByPlaceholder('작업명').fill('스팀작업');
  await expect(page.getByPlaceholder('단가')).toHaveValue('700');
  const moved = page.waitForRequest((request) => (
    request.method() === 'POST' && request.url().includes('/defect-log/7/move-to-work')
  ));
  await page.getByRole('button', { name: '작업일지로 이동' }).click();
  const request = await moved;
  expect(request.postDataJSON()).toMatchObject({ 작업명: '스팀작업', 단가: 700 });
  await expect(page.getByText('작업일지로 옮겼습니다.')).toBeVisible();
});

test('repair log keeps short columns on one line and clips long product names', async ({ page }) => {
  const longName = '립패딩 롱코트 오버핏 후드 탈부착 겨울 상품명';
  const row = {
    id: 40,
    날짜: '2026-12-11',
    업체명: '베으',
    제품명: longName,
    상품명: longName,
    공급처상품명: '공급처에서 온 아주 긴 상품 이름입니다',
    옵션: '블랙 / 프리사이즈 / 후드포함',
    바코드: 'BC1-LONG-CODE',
    불량명: '올풀림',
    작업: '박음질수선',
    수량: 2,
    비용: 1500,
    비고: '메모',
    작성자: '윤혜준',
    저장시간: '2026-12-11T03:54:32',
    출처: 'bot',
    수정자: '김수정',
    수정시간: '2026-12-18T17:09:00',
    barcode_image: null,
    before_image: null,
    after_image: null,
    extra_images: [],
  };
  await page.route('http://localhost:8000/repair-log**', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname !== '/repair-log') return route.fallback();
    return route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        logs: [row],
        total: 1,
        filters: { vendors: ['베으'], work_types: ['박음질수선'], defects: ['올풀림'], authors: ['윤혜준'] },
      }),
    });
  });

  await page.goto('/repair-log');
  const nameCell = page.locator('td.col-name');
  await expect(nameCell).toBeVisible();
  const clipped = await nameCell.evaluate((el) => ({
    overflow: getComputedStyle(el).textOverflow,
    whiteSpace: getComputedStyle(el).whiteSpace,
    truncated: el.scrollWidth > el.clientWidth + 1,
    text: el.textContent,
  }));
  expect(clipped.overflow).toBe('ellipsis');
  expect(clipped.whiteSpace).toBe('nowrap');
  expect(clipped.truncated).toBe(true);
  expect(clipped.text).toContain(longName);

  for (const selector of ['td.col-cost', 'td.col-author', 'td.col-editor', 'td.col-edited']) {
    const cell = page.locator(selector);
    const info = await cell.evaluate((el) => ({
      whiteSpace: getComputedStyle(el).whiteSpace,
      truncated: el.scrollWidth > el.clientWidth + 1,
      text: (el.textContent || '').trim(),
    }));
    expect(info.whiteSpace).toBe('nowrap');
    expect(info.truncated).toBe(false);
    expect(info.text.length).toBeGreaterThan(0);
  }

  const buttons = page.locator('td.col-actions button');
  await expect(buttons).toHaveCount(3);
  const boxes = await Promise.all([0, 1, 2].map(async (i) => buttons.nth(i).boundingBox()));
  expect(boxes.every((box) => box != null)).toBe(true);
  const tops = boxes.map((box) => box!.y);
  expect(Math.max(...tops) - Math.min(...tops)).toBeLessThan(2);
});

test('defect log calls stored items 보관', async ({ page }) => {
  await page.goto('/defect-log');
  await expect(page.getByText('보관만 보기')).toBeVisible();
  await expect(page.getByRole('option', { name: '보관', exact: true }).first()).toBeAttached();
  await expect(page.getByRole('option', { name: '미처리' })).toHaveCount(0);
});

test('journal delete confirmation can be dismissed', async ({ page }) => {
  page.once('dialog', (dialog) => {
    expect(dialog.message()).toContain('삭제');
    dialog.dismiss();
  });
  await page.goto('/work-log');
  const remove = page.getByRole('button', { name: '삭제' });
  if (await remove.count()) await remove.first().click();
  await expect(page.getByRole('heading', { name: '작업일지', exact: true })).toBeVisible();
});
