"""위치 코드 해석과 동선 정렬.

실제 코드: 3A-1-5-1 = 3층 · A열 · 1번 랙 · 5단 · 1번 셀
기획안 예시: A-02-01
정지점(서서 집는 한 곳) = 층-열-랙
"""
from __future__ import annotations

import re
from dataclasses import dataclass

FULL = re.compile(r"^(\d+)([A-Za-z]+)-(\d+)-(\d+)-(\d+)$")
SHORT = re.compile(r"^([A-Za-z]+)-(\d+)-(\d+)$")


@dataclass(frozen=True)
class ParsedLocation:
    raw: str
    floor: int | None
    aisle: str
    rack: int
    level: int
    cell: int


def parse_location(raw: str) -> ParsedLocation | None:
    text = (raw or "").strip()
    full = FULL.match(text)
    if full:
        return ParsedLocation(
            raw=text,
            floor=int(full.group(1)),
            aisle=full.group(2).upper(),
            rack=int(full.group(3)),
            level=int(full.group(4)),
            cell=int(full.group(5)),
        )
    short = SHORT.match(text)
    if short:
        return ParsedLocation(
            raw=text,
            floor=None,
            aisle=short.group(1).upper(),
            rack=int(short.group(2)),
            level=int(short.group(3)),
            cell=1,
        )
    return None


def stop_key(raw: str) -> str:
    parsed = parse_location(raw)
    if not parsed:
        return raw
    floor = "" if parsed.floor is None else str(parsed.floor)
    return f"{floor}{parsed.aisle}-{parsed.rack}"


def location_sort_key(raw: str) -> tuple:
    text = (raw or "").strip()
    if not text:
        return (2, "", 0, "", 0, 0, 0)
    parsed = parse_location(text)
    if not parsed:
        return (1, text, 0, "", 0, 0, 0)
    return (0, "", parsed.floor or 0, parsed.aisle, parsed.rack, parsed.level, parsed.cell)


def compare_location(a: str, b: str) -> int:
    ka, kb = location_sort_key(a), location_sort_key(b)
    return (ka > kb) - (ka < kb)


def product_route_sort_key(location: str, qty: int, sku: str = "") -> tuple:
    """로케이션 동선이 먼저이고, 같은 위치에서는 수량이 많은 상품이 앞이다."""
    return (*location_sort_key(location), -int(qty), sku or "")


def move_kind(current: str, nxt: str | None) -> str:
    if nxt is None:
        return "last"
    cur = (current or "").strip()
    dest = (nxt or "").strip()
    if not cur or not dest:
        return "missing"
    if cur == dest:
        return "same_cell"
    a, b = parse_location(cur), parse_location(dest)
    if not a or not b:
        return "unknown"
    if (a.floor, a.aisle, a.rack, a.level, a.cell) == (b.floor, b.aisle, b.rack, b.level, b.cell):
        return "same_cell"
    if a.floor == b.floor and a.aisle == b.aisle and a.rack == b.rack and a.level == b.level:
        return "same_level"
    if a.floor == b.floor and a.aisle == b.aisle and a.rack == b.rack:
        return "same_rack"
    if a.floor == b.floor and a.aisle == b.aisle:
        return "same_aisle"
    if a.floor == b.floor:
        return "same_floor"
    return "next_floor"


def level_delta(current: str, nxt: str | None) -> int:
    if not nxt:
        return 0
    a, b = parse_location(current or ""), parse_location(nxt)
    if not a or not b:
        return 0
    if a.floor == b.floor and a.aisle == b.aisle and a.rack == b.rack:
        return b.level - a.level
    return 0
