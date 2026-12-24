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

/** 동선 정렬용 비교 (층 → 열 → 랙 → 단 → 셀) */
export function compareLocation(a: string, b: string): number {
  const pa = parseLocation(a);
  const pb = parseLocation(b);
  if (!pa || !pb) return a.localeCompare(b);
  return (
    (pa.floor ?? 0) - (pb.floor ?? 0) ||
    pa.aisle.localeCompare(pb.aisle) ||
    pa.rack - pb.rack ||
    pa.level - pb.level ||
    pa.cell - pb.cell
  );
}
