/**
 * 1단계 Mock 데이터. 기획안 그림 1·2의 20개 예시(상단 8 + 하단 12)를 첫 상품으로 둔다.
 * 실제 서버 연동 단계에서는 이 파일 대신 서버가 같은 모양의 응답을 준다.
 */

export interface MockProduct {
  sku: string;
  barcode: string;
  name: string;
  locations: string[];
  recommendedLocation: string;
  /** 빈 번호 → 수량 */
  bins: Record<number, number>;
  /** 하단 단건 수량 (동선에 있으면 1~30번 송장에 없어도 지시) */
  singles: number;
}

export const MOCK_CART_ID = 'A01';
export const MOCK_CART_DEFAULT_BINS = 30;
export const MOCK_CART_MAX_BINS = 60;
export const MOCK_COLUMNS = 10;

/** 긴급 주문 = 앞 번호. Mock에서는 1번 빈이 긴급이다. */
export const MOCK_URGENT_BINS = new Set([1]);

export function mockInvoiceTail(bin: number): string {
  return String(1000 + bin * 37).slice(-4);
}

export const MOCK_PRODUCTS: MockProduct[] = [
  {
    // 기획안 그림 1: 02번 1개, 07번 2개, 19번 2개, 24번 3개 + 하단 12개 = 20개
    sku: '8801234567890',
    barcode: '8801234567890',
    name: '베이직 티셔츠 / BLACK / M',
    locations: ['A-02-01'],
    recommendedLocation: 'A-02-01',
    bins: { 2: 1, 7: 2, 19: 2, 24: 3 },
    singles: 12,
  },
  {
    // 같은 위치의 소량. 대량(티셔츠 20개) 다음에 집는다.
    sku: '8801234567895',
    barcode: '8801234567895',
    name: '캡모자 / NAVY / FREE',
    locations: ['A-02-01'],
    recommendedLocation: 'A-02-01',
    bins: { 12: 2 },
    singles: 0,
  },
  {
    sku: '8801234567891',
    barcode: '8801234567891',
    name: '후드집업 / GRAY / L',
    locations: ['3A-1-6-1'],
    recommendedLocation: '3A-1-6-1',
    bins: { 1: 1, 3: 2, 12: 1, 30: 2 },
    singles: 5,
  },
  {
    // 여러 위치: 한 곳에서 집어 터치하면 끝
    sku: '8801234567892',
    barcode: '8801234567892',
    name: '에코백 / NATURAL / FREE',
    locations: ['3B-2-1-3', '3B-4-2-1'],
    recommendedLocation: '3B-2-1-3',
    bins: { 5: 3, 9: 1, 17: 2 },
    singles: 0,
  },
  {
    // 단건이 많아 첫 수거함이 차면 두 번째 수거함으로 넘어간다
    sku: '8801234567893',
    barcode: '8801234567893',
    name: '양말 세트 / MIX / 5P',
    locations: ['3C-1-2-2'],
    recommendedLocation: '3C-1-2-2',
    bins: { 4: 1, 8: 1, 15: 2, 22: 1, 26: 4 },
    singles: 40,
  },
  {
    // 1~30번 송장에는 없지만 동선에 있는 단건 전용 상품
    sku: '8801234567894',
    barcode: '8801234567894',
    name: 'USB 케이블 / WHITE / 1M',
    locations: ['3C-3-1-1'],
    recommendedLocation: '3C-3-1-1',
    bins: {},
    singles: 20,
  },
];

/** 오스캔 시뮬레이션용 (현재 상품이 아닌 바코드) */
export const MOCK_WRONG_BARCODE = '8809999999999';
