/**
 * 위치 코드 해석.
 *  - 실제 코드: `3A-1-5-1` = 3층 · A열 · 1번 랙 · 5단 · 1번 셀
 *  - 기획안 예시 코드: `A-02-01` (열 · 랙 · 단)
 * 화면에는 항상 원본 문자열을 보여 주고, 이 해석은 정렬·동선 계산용이다.
 */
export interface ParsedLocation {
  raw: string;
  floor: number | null;
  aisle: string;
  rack: number;
  level: number;
  cell: number;
}

const FULL = /^(\d+)([A-Za-z]+)-(\d+)-(\d+)-(\d+)$/;
const SHORT = /^([A-Za-z]+)-(\d+)-(\d+)$/;

export function parseLocation(raw: string): ParsedLocation | null {
  const text = raw.trim();
  const full = FULL.exec(text);
  if (full) {
    return {
      raw: text,
      floor: Number(full[1]),
      aisle: full[2].toUpperCase(),
      rack: Number(full[3]),
      level: Number(full[4]),
      cell: Number(full[5]),
    };
  }
  const short = SHORT.exec(text);
  if (short) {
    return { raw: text, floor: null, aisle: short[1].toUpperCase(), rack: Number(short[2]), level: Number(short[3]), cell: 1 };
  }
  return null;
}

/** 서서 집는 한 정지점 = 층-열-랙. 같은 랙의 다른 단은 같은 정지점이다. */
export function stopKey(raw: string): string {
  const p = parseLocation(raw);
  if (!p) return raw;
  return `${p.floor ?? ''}${p.aisle}-${p.rack}`;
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

export interface LocationTile {
  key: string;
  label: string;
  value: string;
}

function locationSortTuple(raw: string): [number, string, number, string, number, number, number] {
  const text = (raw || '').trim();
  if (!text) return [2, '', 0, '', 0, 0, 0];
  const parsed = parseLocation(text);
  if (!parsed) return [1, text, 0, '', 0, 0, 0];
  return [0, '', parsed.floor ?? 0, parsed.aisle, parsed.rack, parsed.level, parsed.cell];
}

/** 동선 정렬용 비교 (층 → 열 → 랙 → 단 → 셀). 빈 위치는 맨 뒤. */
export function compareLocation(a: string, b: string): number {
  const ka = locationSortTuple(a);
  const kb = locationSortTuple(b);
  for (let i = 0; i < ka.length; i++) {
    if (ka[i] < kb[i]) return -1;
    if (ka[i] > kb[i]) return 1;
  }
  return 0;
}

/** 로케이션 순이 먼저이고, 같은 위치에서는 수량이 많은 상품이 앞이다. */
export function comparePickRoute(aLoc: string, aQty: number, bLoc: string, bQty: number, aSku = '', bSku = ''): number {
  return compareLocation(aLoc, bLoc) || bQty - aQty || aSku.localeCompare(bSku);
}

export function locationTiles(raw: string): LocationTile[] {
  const text = (raw || '').trim();
  if (!text) return [{ key: 'missing', label: '위치', value: '없음' }];
  const parsed = parseLocation(text);
  if (!parsed) return [{ key: 'raw', label: '위치', value: text }];
  const tiles: LocationTile[] = [];
  if (parsed.floor != null) tiles.push({ key: 'floor', label: '층', value: String(parsed.floor) });
  tiles.push({ key: 'aisle', label: '열', value: parsed.aisle });
  tiles.push({ key: 'rack', label: '랙', value: String(parsed.rack) });
  tiles.push({ key: 'level', label: '단', value: String(parsed.level) });
  if (parsed.floor != null) tiles.push({ key: 'cell', label: '셀', value: String(parsed.cell) });
  return tiles;
}

export function moveKind(current: string, next: string | null | undefined): RouteMove {
  if (next == null) return 'last';
  const cur = (current || '').trim();
  const dest = (next || '').trim();
  if (!cur || !dest) return 'missing';
  if (cur === dest) return 'same_cell';
  const a = parseLocation(cur);
  const b = parseLocation(dest);
  if (!a || !b) return 'unknown';
  if (a.floor === b.floor && a.aisle === b.aisle && a.rack === b.rack && a.level === b.level && a.cell === b.cell) {
    return 'same_cell';
  }
  if (a.floor === b.floor && a.aisle === b.aisle && a.rack === b.rack && a.level === b.level) return 'same_level';
  if (a.floor === b.floor && a.aisle === b.aisle && a.rack === b.rack) return 'same_rack';
  if (a.floor === b.floor && a.aisle === b.aisle) return 'same_aisle';
  if (a.floor === b.floor) return 'same_floor';
  return 'next_floor';
}

export function levelDelta(current: string, next: string | null | undefined): number {
  if (!next) return 0;
  const a = parseLocation(current || '');
  const b = parseLocation(next);
  if (!a || !b) return 0;
  if (a.floor === b.floor && a.aisle === b.aisle && a.rack === b.rack) return b.level - a.level;
  return 0;
}

export function changedTileKeys(current: string, next: string | null | undefined): Set<string> {
  const changed = new Set<string>();
  if (!next) return changed;
  const from = locationTiles(current);
  const to = locationTiles(next);
  const keys = new Set([...from.map((t) => t.key), ...to.map((t) => t.key)]);
  for (const key of keys) {
    const a = from.find((t) => t.key === key)?.value;
    const b = to.find((t) => t.key === key)?.value;
    if (a !== b) changed.add(key);
  }
  return changed;
}
