"""배치 구성.

긴급 주문을 앞에 두고, 나머지는 오래된 주문부터 우선 창을 만든 뒤
방문 정지점이 적게 늘어나는 주문을 채워 넣는다.
빈 번호는 긴급 먼저, 그다음 위치 동선 순이다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from backend.app.services.picking.location_route import location_sort_key, stop_key


@dataclass
class OrderLine:
    invoice_no: str
    sku: str
    barcode: str
    name: str
    location: str
    qty: int
    ordered_at: str
    urgent: bool = False


@dataclass
class PlannedInvoice:
    invoice_no: str
    urgent: bool
    ordered_at: str
    location: str
    lines: list[OrderLine] = field(default_factory=list)

    @property
    def stops(self) -> set[str]:
        return {stop_key(line.location) for line in self.lines}


def is_single_invoice(lines: list[OrderLine]) -> bool:
    """단건: SKU 1종, 내품 수량 1."""
    skus = {line.sku for line in lines}
    qty = sum(line.qty for line in lines)
    return len(skus) == 1 and qty == 1


def _invoice_location(lines: list[OrderLine]) -> str:
    return sorted((line.location for line in lines), key=location_sort_key)[0]


def group_invoices(lines: list[OrderLine]) -> list[PlannedInvoice]:
    grouped: dict[str, list[OrderLine]] = {}
    for line in lines:
        grouped.setdefault(line.invoice_no, []).append(line)
    invoices = []
    for invoice_no, items in grouped.items():
        invoices.append(
            PlannedInvoice(
                invoice_no=invoice_no,
                urgent=any(item.urgent for item in items),
                ordered_at=min(item.ordered_at for item in items),
                location=_invoice_location(items),
                lines=items,
            )
        )
    return invoices


def _priority_key(inv: PlannedInvoice) -> tuple:
    return (0 if inv.urgent else 1, inv.ordered_at, location_sort_key(inv.location), inv.invoice_no)


def select_invoices(invoices: list[PlannedInvoice], count: int, window_factor: int = 3) -> list[PlannedInvoice]:
    if count <= 0 or not invoices:
        return []
    ordered = sorted(invoices, key=_priority_key)
    window = ordered[: max(count, count * window_factor)]
    selected: list[PlannedInvoice] = []
    remaining = window[:]
    while remaining and len(selected) < count:
        if not selected:
            selected.append(remaining.pop(0))
            continue
        used = set().union(*(inv.stops for inv in selected))
        remaining.sort(
            key=lambda inv: (
                0 if inv.urgent else 1,
                len(inv.stops - used),
                inv.ordered_at,
                location_sort_key(inv.location),
            )
        )
        selected.append(remaining.pop(0))
    return selected


def assign_bin_numbers(selected: list[PlannedInvoice]) -> list[tuple[int, PlannedInvoice]]:
    urgent = sorted([inv for inv in selected if inv.urgent], key=lambda inv: (inv.ordered_at, inv.invoice_no))
    rest = sorted(
        [inv for inv in selected if not inv.urgent],
        key=lambda inv: (location_sort_key(inv.location), inv.ordered_at, inv.invoice_no),
    )
    numbered = []
    for index, inv in enumerate(urgent + rest, start=1):
        numbered.append((index, inv))
    return numbered


def plan_batch(
    lines: list[OrderLine],
    *,
    mode: str,
    invoice_count: int,
    single_tote_count: int,
    single_tote_capacity: int,
) -> dict:
    invoices = group_invoices(lines)
    singles = [inv for inv in invoices if is_single_invoice(inv.lines)]
    multis = [inv for inv in invoices if not is_single_invoice(inv.lines)]

    selected_multi: list[PlannedInvoice] = []
    numbered: list[tuple[int, PlannedInvoice]] = []
    if mode != "single_only":
        selected_multi = select_invoices(multis, invoice_count)
        numbered = assign_bin_numbers(selected_multi)

    route_stops = set().union(*(inv.stops for inv in selected_multi)) if selected_multi else set()
    selected_singles: list[PlannedInvoice] = []
    if mode != "multi_only" and single_tote_count > 0:
        cap = single_tote_count * single_tote_capacity
        pool = singles
        if mode == "multi_single" and route_stops:
            pool = [inv for inv in singles if inv.stops & route_stops]
        pool = sorted(pool, key=_priority_key)
        qty = 0
        for inv in pool:
            if qty >= cap:
                break
            selected_singles.append(inv)
            qty += 1

    products: dict[str, dict] = {}

    def add_line(line: OrderLine, bin_no: int | None, single: bool) -> None:
        product = products.setdefault(
            line.sku,
            {
                "sku": line.sku,
                "barcode": line.barcode,
                "name": line.name,
                "locations": [],
                "bins": {},
                "singles": 0,
            },
        )
        if line.location not in product["locations"]:
            product["locations"].append(line.location)
        if bin_no is not None:
            product["bins"][bin_no] = product["bins"].get(bin_no, 0) + line.qty
        if single:
            product["singles"] += line.qty

    for bin_no, inv in numbered:
        for line in inv.lines:
            add_line(line, bin_no, False)
    for inv in selected_singles:
        for line in inv.lines:
            add_line(line, None, True)

    product_list = []
    for product in products.values():
        product["locations"] = sorted(product["locations"], key=location_sort_key)
        product["recommendedLocation"] = product["locations"][0]
        product_list.append(product)
    product_list.sort(key=lambda item: location_sort_key(item["recommendedLocation"]))

    stops = {stop_key(p["recommendedLocation"]) for p in product_list}
    return {
        "invoices": [{"bin": bin_no, "invoiceNo": inv.invoice_no, "urgent": inv.urgent} for bin_no, inv in numbered],
        "singles": [inv.invoice_no for inv in selected_singles],
        "products": product_list,
        "preview": {
            "invoices": len(numbered),
            "products": len(product_list),
            "singles": len(selected_singles),
            "stops": len(stops),
            "overCapacityInvoices": 0,
        },
    }
