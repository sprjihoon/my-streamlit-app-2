"""우체국 반품소포 필드 정규화. Infront pickup-order / client 와 동일 계약."""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.services.holidays import PUBLIC_HOLIDAYS

KST = ZoneInfo("Asia/Seoul")
EPOST_PICKUP_DETAIL_MIN_LEN = 2
EPOST_DISPLAY_CENTER_NM = "스프링풀필먼트"
# 공급지관리의 스프링풀필먼트 공급지코드.
EPOST_OFFICE_SER = "260940699"
EPOST_LEGACY_INFOCUS_OFFICE_SER = "260537802"
EPOST_CONTRACT_COMP_NM = "스프링풀필먼트"
EPOST_ORD_COMP_NM = EPOST_CONTRACT_COMP_NM
LEGACY_CENTER_NAME_MARKERS = ("인프론트", "infront")
EPOST_ORD_COMP_NM_MAX_BYTES = 100
EPOST_ADDR_MAX_BYTES = 100
EPOST_ORDER_NO_MAX_BYTES = 30
EPOST_GOODS_NM_MAX_BYTES = 40
EPOST_DELIV_MSG_MAX_BYTES = 50
EPOST_PHONE_RE = re.compile(r"^\d{9,12}$")

# 수거 불가일(공휴일). 연월차·아르바이트 달력과 같은 목록(backend.app.services.holidays)을 쓴다.
# 예전에는 이 파일에 2026년 날짜만 따로 적어 두어 2027년 공휴일(신정 등)이 평일로 취급됐다.
_HOLIDAY_NAMES: dict[str, str] = dict(PUBLIC_HOLIDAYS)
EPOST_PICKUP_KR_HOLIDAYS = set(_HOLIDAY_NAMES)

EPOST_CENTER_DEFAULTS = {
    "ord_nm": EPOST_DISPLAY_CENTER_NM,
    "zip": "41142",
    "addr1": "대구광역시 동구 동촌로 1",
    "addr2": "동대구우체국 2층 소포실",
}

TREAT_STATUS_LABELS = {
    # 우체국 계약소포 API(GetResInfo) 숫자코드 → Korean text 변환 전용
    # 이 값들이 그대로 DB/UI에 저장·표시됨 (숫자 코드는 진입점에서만 사용)
    "00": "신청접수",
    "04": "운송장출력",
    "08": "접수확인",   # 공개 종적조회 전용
    "05": "수거준비",
    "09": "배차신청",   # 공개 종적조회 전용
    "01": "수거완료",   # 집하완료 포함
    "02": "이동중",
    "06": "배달준비",
    "07": "배달중",
    "03": "배달완료",
}

# 최종 상태(더 이상 조회 불필요)
FINAL_TREAT_STATUSES = {"배달완료", "신청취소"}

# 배송 단계 진행 순서 — Korean text 키, 값이 클수록 더 진행된 상태.
# _apply_tracking_info 에서 상태가 뒤로 가는 것을 방지할 때 사용.
TREAT_STATUS_ORDER: dict[str, int] = {
    "신청접수": 0,
    "운송장출력": 1,
    "접수확인": 2,
    "수거준비": 3,
    "배차신청": 4,
    "수거완료": 5,
    "이동중": 6,
    "배달준비": 7,
    "배달중": 8,
    "배달완료": 9,
    "신청취소": 10,  # 취소 terminal 상태 (배달완료보다 높아 no-downgrade 통과)
}


def treat_status_code(code_or_text: str | None) -> str:
    """숫자코드 또는 Korean text → canonical Korean text.

    GetResInfo 응답의 숫자 treatStusCd('05' 등)를 Korean text('수거준비')로 변환.
    이미 Korean text면 그대로 반환(레거시 DB 값 호환).
    """
    raw = (code_or_text or "").strip()
    if raw in TREAT_STATUS_LABELS:          # 숫자코드 → Korean text
        return TREAT_STATUS_LABELS[raw]
    return raw or "신청접수"


def _dated_event_rows(blob: str) -> list[str]:
    """날짜 칸이 있는 배송 이력 행. 진행 단계 그림은 포함하지 않는다."""
    date_cell = re.compile(r"^\d{4}[.\-]\d{2}[.\-]\d{2}$")
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", blob, re.IGNORECASE | re.DOTALL)
    event_rows: list[str] = []
    for row in rows:
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.IGNORECASE | re.DOTALL)
        texts = [re.sub(r"<[^>]+>", "", cell).strip() for cell in cells]
        if any(date_cell.match(text) for text in texts):
            event_rows.append(row)
    return event_rows


def empty_tracking_page(text: str | None) -> bool:
    """배달 이력이 없는 조회 화면.

    우체국 등기조회는 결과가 없어도 STEP4 배달완료 글자를 그려 둔다.
    그 글자만으로 완료 처리하면 안 된다.
    """
    blob = text or ""
    if not blob or _dated_event_rows(blob):
        return False
    if "배달정보를 찾지 못했습니다" in blob:
        return True
    return "STEP1" in blob and "STEP4" in blob


def treat_status_from_tracking_text(text: str | None) -> str | None:
    """우체국 공개 종적조회 HTML에서 현재 처리상태 Korean text를 추출한다.

    ※ service.epost.go.kr HTML 실제 구조 (2026 기준):
      - 날짜·시간이 별도 TD: <td>2026.09.10</td><td>07:55</td><td>위치</td><td>상태</td>
      - 이력은 오름차순 (오래된 순) — 마지막 행이 최신
      - 진행 단계 UI 레이블로 '배달완료' 등이 항상 포함 → 부분일치 탐색 오탐 위험

    정확한 텍스트 exact 조회 방식:
      각 TD 셀의 첫 줄(실제 상태 텍스트)을 추출해 _STATUS_CANONICAL 에서 정규화.
      반환값은 숫자코드가 아닌 Korean text (예: '수거준비', '신청취소').

    3단계:
      1단계: 날짜 TD(YYYY.MM.DD) 포함 이력 <tr> 역순, 셀도 역순 → 최신 상태 정확 추출
      2단계: 전체 <td> 역순 exact 조회 — '배달완료' 제외 (단계 레이블 오탐 방지)
      3단계: HTML 없는 텍스트 fallback — 우선순위 순서 부분일치
    """
    blob = text or ""
    if not blob:
        return None

    # ── epost 페이지 실제 텍스트 → canonical Korean text ─────────────────────
    # 알 수 없는 상태(신청취소, 미래 신규 코드 등)는 그대로 저장됨
    _STATUS_CANONICAL: dict[str, str] = {
        "배달완료": "배달완료", "배달 완료": "배달완료",
        "집하완료": "수거완료", "집하 완료": "수거완료",
        "수거완료": "수거완료", "수거 완료": "수거완료",
        "배달중":   "배달중",
        "배달준비": "배달준비",
        "이동중":   "이동중",
        "수거중":   "이동중",
        "발송":     "이동중",
        "배차신청": "배차신청",
        "수거준비": "수거준비",
        "접수확인": "접수확인",
        "운송장출력": "운송장출력",
        "신청접수": "신청접수",
        "신청취소": "신청취소",   # 회수신청 취소
    }
    # fallback 부분일치 우선순위 (최신 단계 → 초기 단계 순)
    _PRIORITY: list[tuple[str, str]] = [
        ("배달완료",  "배달완료"), ("배달 완료", "배달완료"),
        ("집하완료",  "수거완료"), ("집하 완료", "수거완료"),
        ("수거완료",  "수거완료"), ("수거 완료", "수거완료"),
        ("배달중",    "배달중"),
        ("배달준비",  "배달준비"),
        ("이동중",    "이동중"), ("수거중", "이동중"), ("발송", "이동중"),
        ("배차신청",  "배차신청"),
        ("수거준비",  "수거준비"),
        ("접수확인",  "접수확인"),
        ("운송장출력", "운송장출력"),
        ("신청취소",  "신청취소"),
        ("신청접수",  "신청접수"),
    ]

    def _first_line(cell_html: str) -> str:
        """TD 내부 HTML 태그 제거 후 첫 줄(실제 상태 텍스트) 반환."""
        raw = re.sub(r'<[^>]+>', '', cell_html).strip()
        return raw.split('\n')[0].strip()

    # ── 1단계: 날짜 TD 포함 이력 <tr> — 역순(최신 행 먼저), 셀도 역순 ───────
    event_rows = _dated_event_rows(blob)
    if empty_tracking_page(blob):
        return None

    for row in reversed(event_rows):
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.IGNORECASE | re.DOTALL)
        for cell in reversed(cells):
            first = _first_line(cell)
            if first in _STATUS_CANONICAL:
                return _STATUS_CANONICAL[first]
            # 알 수 없는 상태도 이력 셀에서 발견되면 그대로 저장
            # (날짜·시간·위치 셀은 길이/패턴으로 제외)
            if first and len(first) >= 2 and not re.match(r'^\d', first):
                # 이력 텍스트이지만 미매핑 — 그대로 반환해 DB에 저장
                pass  # 미매핑 상태는 아래 단계에서 처리

    # 이력 행에서 미매핑 상태 텍스트 반환 (최신 행 우선)
    for row in reversed(event_rows):
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.IGNORECASE | re.DOTALL)
        for cell in reversed(cells):
            first = _first_line(cell)
            # 날짜(YYYY.mm.dd), 시간(HH:MM), 우편번호/숫자 제외
            if (first and len(first) >= 2
                    and not re.match(r'^\d{4}[.\-]\d{2}', first)
                    and not re.match(r'^\d{2}:\d{2}', first)
                    and not re.match(r'^\d+$', first)
                    and re.search(r'[가-힣]', first)):
                return first  # 미매핑 상태 그대로 저장

    # ── 2단계: 전체 <td> 역순 exact 조회 — '배달완료' 제외 ──────────────────
    all_tds = re.findall(r'<td[^>]*>(.*?)</td>', blob, re.IGNORECASE | re.DOTALL)
    for cell in reversed(all_tds):
        first = _first_line(cell)
        canonical = _STATUS_CANONICAL.get(first)
        if canonical and canonical != "배달완료":   # 단계 레이블 오탐 방지
            return canonical

    # ── 3단계: 텍스트 fallback — 우선순위 순서 부분일치 ──────────────────────
    for keyword, canonical in _PRIORITY:
        if keyword in blob:
            return canonical

    return None


def treat_status_label(code_or_text: str | None, fallback: str | None = None) -> str:
    """treat_status 값의 표시용 Korean text 반환.

    숫자코드('05') → Korean text('수거준비'),
    이미 Korean text이면 그대로.
    """
    cd = treat_status_code(code_or_text)   # 숫자→Korean or Korean→Korean
    if cd in TREAT_STATUS_ORDER:
        return cd
    # 레거시: 집하완료 → 수거완료
    fb = (fallback or "").strip()
    if fb == "집하완료":
        return "수거완료"
    return fb or cd or "신청접수"


PICKUP_BOX_SIZES = [
    {"code": "MICRO", "label": "극소", "desc": "1kg · 45cm · microYn=Y", "weight": 1, "volume": 45, "micro": True},
    {"code": "DEFAULT", "label": "극소형", "desc": "2kg · 60cm", "weight": 2, "volume": 60, "micro": False},
    {"code": "SMALL", "label": "소형", "desc": "5kg · 80cm", "weight": 5, "volume": 80, "micro": False},
    {"code": "MEDIUM", "label": "중형", "desc": "10kg · 100cm", "weight": 10, "volume": 100, "micro": False},
    {"code": "LARGE", "label": "대형", "desc": "20kg · 120cm", "weight": 20, "volume": 120, "micro": False},
    {"code": "XL", "label": "특대형", "desc": "30kg · 160cm", "weight": 30, "volume": 160, "micro": False},
]
PICKUP_BOX_SIZE_MAP = {s["code"]: s for s in PICKUP_BOX_SIZES}

INSERT_ORDER_KEYS = [
    "custNo",
    "apprNo",
    "payType",
    "reqType",
    "officeSer",
    "weight",
    "volume",
    "microYn",
    "packngMtrCd",
    "orderNo",
    "insuYn",
    "insuAmt",
    "ordCompNm",
    "inqTelCn",
    "ordNm",
    "ordZip",
    "ordAddr1",
    "ordAddr2",
    "ordTel",
    "ordMob",
    "recNm",
    "recZip",
    "recAddr1",
    "recAddr2",
    "recTel",
    "recMob",
    "contCd",
    "goodsNm",
    "goodsCd",
    "goodsMdl",
    "goodsSize",
    "goodsColor",
    "qty",
    "delivMsg",
    "smsOrdCd",
    "retReason",
    "retVisitYmd",
    "retOrigRegiNo",
    "printYn",
    "printAreaCdYn",
    "testYn",
]


DEFAULT_PICKUP_MAX_DAYS = 14


def pickup_max_days() -> int:
    """수거 희망일로 고를 수 있는 최대 일수(내일 기준이 아니라 오늘로부터).

    웹·봇·화면 안내가 모두 이 값 하나를 따른다. 우체국 허용 기간이 다르면 Railway 환경변수
    EPOST_PICKUP_MAX_DAYS 만 바꾸면 된다.
    """
    raw = (os.getenv("EPOST_PICKUP_MAX_DAYS") or "").strip()
    try:
        value = int(raw) if raw else DEFAULT_PICKUP_MAX_DAYS
    except ValueError:
        value = DEFAULT_PICKUP_MAX_DAYS
    return max(2, min(value, 60))


def today_kst() -> date:
    return datetime.now(KST).date()


def iso_today_kst() -> str:
    return today_kst().isoformat()


def sanitize_plain_field(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[&=\r\n]", " ", value)).strip()


def truncate_utf8_bytes(text: str, max_bytes: int) -> str:
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    end = max_bytes
    while end > 0 and (raw[end] & 0xC0) == 0x80:
        end -= 1
    return raw[:end].decode("utf-8")


def normalize_zip(zip_code: str | int | None) -> str:
    if zip_code is None or zip_code == "":
        return ""
    return re.sub(r"\D", "", str(zip_code))[:5]


def extract_zip_from_address(addr: str | None) -> str:
    m = re.search(r"(?:^|\s|\[)(\d{5})(?:\s|\]|$)", addr or "")
    return m.group(1) if m else ""


def expand_metro_short_name(addr: str) -> str:
    pairs = [
        (r"^대구\s+(?!광역시)", "대구광역시 "),
        (r"^부산\s+(?!광역시)", "부산광역시 "),
        (r"^인천\s+(?!광역시)", "인천광역시 "),
        (r"^광주\s+(?!광역시)", "광주광역시 "),
        (r"^대전\s+(?!광역시)", "대전광역시 "),
        (r"^울산\s+(?!광역시)", "울산광역시 "),
        (r"^세종\s+(?!특별자치시)", "세종특별자치시 "),
    ]
    for pattern, prefix in pairs:
        if re.search(pattern, addr):
            return re.sub(pattern, prefix, addr, count=1)
    return addr


def normalize_addr1(addr: str | None) -> str:
    trimmed = (addr or "").strip()
    return expand_metro_short_name(trimmed) if trimmed else ""


def resolve_center_addr2(detail: str | None) -> str:
    trimmed = (detail or "").strip()
    return trimmed if len(trimmed) >= 2 else "없음"


def normalize_pickup_addr2(detail: str) -> str:
    text = sanitize_plain_field(detail.strip())
    if not text:
        return text
    compact = re.sub(r"\s+", "", text)
    if re.fullmatch(r"\d+층", compact):
        return f"제{compact}"
    return text


def infer_pickup_address_detail(addr1: str | None, detail: str | None) -> str:
    from_column = (detail or "").strip()
    if len(from_column) >= 2:
        return from_column
    full = (addr1 or "").strip()
    if len(full) < 5:
        return ""
    road_tail = re.search(r"(?:로|길|대로)\s*(\d+(?:-\d+)?)\s+(.+)$", full)
    if road_tail and len(road_tail.group(2).strip()) >= 2:
        return road_tail.group(2).strip()
    comma_parts = [s.strip() for s in re.split(r"[,，]", full) if s.strip()]
    if len(comma_parts) >= 2:
        last = comma_parts[-1]
        if 2 <= len(last) <= 50 and not re.fullmatch(r"\d{5}", last):
            return last
    floor = re.search(r"(\d+\s*층(?:\s*\d+)?[^\s,)]*|\d+\s*호|\d+동\s*\d+[^\s,)]*)", full)
    if floor and len(floor.group(1).strip()) >= 2:
        return floor.group(1).strip()
    paren = re.search(r"\(([^)]+)\)\s*$", full)
    if paren and len(paren.group(1).strip()) >= 2:
        return paren.group(1).strip()
    return ""


def split_pickup_address(addr1: str | None, detail: str | None) -> tuple[str, str]:
    full = normalize_addr1(addr1)
    explicit = (detail or "").strip()
    inferred = infer_pickup_address_detail(full, explicit)
    if len(full) >= 2 and len(explicit) >= 2:
        return full, explicit
    if inferred and inferred != full:
        leftover = full
        if leftover.endswith(inferred):
            leftover = leftover[: -len(inferred)].rstrip(" ,")
        if len(leftover) >= 2:
            return leftover, inferred
        return full, inferred
    return full, inferred


def validate_pickup_address_detail(detail: str | None) -> str | None:
    """
    상세주소 검증. 우체국은 실제로는 빈 값만 아니면 대부분 허용함.
    너무 엄격한 검증은 오히려 정상 입력을 막을 수 있음.
    """
    trimmed = (detail or "").strip()
    if not trimmed:
        return "상세주소(동·호수, 층)를 입력해주세요. 우체국 수거에 필요합니다."
    # 1글자만 있는 경우만 경고 (예: "3" 단독)
    if len(trimmed) == 1 and trimmed.isdigit():
        return f'"{trimmed}"만으로는 부족합니다. 예: {trimmed}층, 302호'
    # 그 외에는 모두 허용 (2층, 3층, 201호, 제3층 등)
    return None


def normalize_phone(phone: str | None, max_len: int = 12) -> str:
    if not phone:
        return ""
    digits = "".join(ch for ch in str(phone) if "0" <= ch <= "9")
    if digits.startswith("82") and len(digits) >= 11:
        digits = f"0{digits[2:]}"
    return digits[:max_len]


def require_phone(phone: str | None, field_label: str) -> str:
    digits = normalize_phone(phone)
    if not EPOST_PHONE_RE.fullmatch(digits):
        current = (phone or "").strip() or "(비어 있음)"
        raise ValueError(
            f"{field_label}는 숫자 9~12자리여야 합니다. (현재: \"{current}\") "
            "01012345678 형식으로 입력해주세요."
        )
    return digits


def pickup_block_reason(iso_date: str) -> str | None:
    """수거할 수 없는 날이면 이유(예: '토요일', '공휴일(설날)'), 가능하면 None."""
    d = date.fromisoformat(iso_date)
    if d.weekday() == 5:
        return "토요일"
    if d.weekday() == 6:
        return "일요일"
    name = _HOLIDAY_NAMES.get(iso_date)
    if name:
        return f"공휴일({name})"
    if iso_date in EPOST_PICKUP_KR_HOLIDAYS:
        return "공휴일"
    return None


def is_pickup_date_unavailable(iso_date: str) -> bool:
    return pickup_block_reason(iso_date) is not None


def pickup_window() -> tuple[str, str]:
    """수거 신청이 가능한 첫날과 마지막 날(ISO). 오늘은 제외, pickup_max_days() 이내, 휴무일은 건너뛴 평일."""
    first = default_ret_visit_iso()
    d = today_kst() + timedelta(days=pickup_max_days())
    while is_pickup_date_unavailable(d.isoformat()):
        d -= timedelta(days=1)
    return first, d.isoformat()


def nearest_pickup_days(iso_date: str) -> tuple[str | None, str | None]:
    """휴무일을 지정했을 때 안내할 앞·뒤로 가장 가까운 수거 가능일. 신청 가능 범위 밖이면 None."""
    first, last = pickup_window()
    target = date.fromisoformat(iso_date)
    before = target - timedelta(days=1)
    while before.isoformat() >= first and is_pickup_date_unavailable(before.isoformat()):
        before -= timedelta(days=1)
    after = target + timedelta(days=1)
    while after.isoformat() <= last and is_pickup_date_unavailable(after.isoformat()):
        after += timedelta(days=1)
    return (
        before.isoformat() if first <= before.isoformat() <= last else None,
        after.isoformat() if first <= after.isoformat() <= last else None,
    )


def default_ret_visit_iso() -> str:
    d = today_kst() + timedelta(days=1)
    while is_pickup_date_unavailable(d.isoformat()):
        d += timedelta(days=1)
    return d.isoformat()


def normalize_ret_visit_ymd(pickup_date: str) -> str:
    ymd = re.sub(r"\D", "", pickup_date)[:8]
    if len(ymd) != 8:
        raise ValueError("수거 희망일 형식이 올바르지 않습니다.")
    iso = f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
    # 오늘 이전 → 기간 밖 → 휴무일 순으로 본다(주말이어도 더 근본적인 이유를 먼저 알려 준다).
    today = today_kst().strftime("%Y%m%d")
    if ymd <= today:
        raise ValueError("수거 희망일은 오늘 이후 날짜를 선택해주세요.")
    limit = pickup_max_days()
    max_ymd = (today_kst() + timedelta(days=limit)).strftime("%Y%m%d")
    if ymd > max_ymd:
        raise ValueError(f"수거 희망일은 오늘부터 {limit}일 이내로 선택해주세요.")
    if is_pickup_date_unavailable(iso):
        raise ValueError("토·일·공휴일은 수거 희망일로 선택할 수 없습니다.")
    return ymd


def resolve_box_spec(box_size: str | None) -> dict[str, Any]:
    code = (box_size or "DEFAULT").upper()
    spec = PICKUP_BOX_SIZE_MAP.get(code)
    if not spec:
        raise ValueError(f"잘못된 박스 규격: {box_size}")
    return spec


def format_pickup_order_no(seq: int = 1) -> str:
    raw = re.sub(r"[^A-Za-z0-9]", "", f"SPB{int(datetime.now(KST).timestamp() * 1000)}{seq}").upper()
    return truncate_utf8_bytes(raw, EPOST_ORDER_NO_MAX_BYTES)


def sanitize_center_addr(addr: str, default: str) -> str:
    text = addr.strip()
    if len(text) < 2 or not re.search(r"[가-힣]", text) or text.count("?") >= 3:
        return default
    return text


def resolve_office_ser(env: dict[str, str] | None = None) -> str:
    source = env if env is not None else os.environ
    raw = re.sub(r"\D", "", (source.get("EPOST_OFFICE_SER") or EPOST_OFFICE_SER).strip())
    if not raw or raw == EPOST_LEGACY_INFOCUS_OFFICE_SER:
        return EPOST_OFFICE_SER
    return raw


def _is_legacy_center_name(value: str | None) -> bool:
    name = (value or "").strip().lower()
    if not name:
        return True
    return any(marker.lower() in name for marker in LEGACY_CENTER_NAME_MARKERS)


def _spring_center_name(value: str | None) -> str:
    if _is_legacy_center_name(value):
        return EPOST_DISPLAY_CENTER_NM
    return (value or "").strip()


def resolve_infront_center(env: dict[str, str]) -> dict[str, str]:
    raw_addr1 = (env.get("INFRONT_CENTER_ADDR1") or EPOST_CENTER_DEFAULTS["addr1"]).strip()
    display_name = _spring_center_name(env.get("INFRONT_CENTER_NAME"))
    return {
        "ord_nm": _spring_center_name(env.get("INFRONT_CENTER_ORD_NM") or EPOST_CENTER_DEFAULTS["ord_nm"]),
        "zip": re.sub(r"\D", "", env.get("INFRONT_CENTER_ZIPCODE") or EPOST_CENTER_DEFAULTS["zip"]),
        "addr1": sanitize_center_addr(raw_addr1, EPOST_CENTER_DEFAULTS["addr1"]),
        "addr2": sanitize_center_addr(
            sanitize_plain_field((env.get("INFRONT_CENTER_ADDR2") or EPOST_CENTER_DEFAULTS["addr2"]).strip()),
            EPOST_CENTER_DEFAULTS["addr2"],
        ),
        "phone": normalize_phone(env.get("INFRONT_CENTER_PHONE") or ""),
        "display_name": display_name,
    }


def _sv(val: Any) -> str:
    if isinstance(val, bool):
        return "Y" if val else "N"
    if isinstance(val, (int, float)):
        return str(int(val))
    return str(val)


def build_epost_params(params: dict[str, Any], endpoint: str = "") -> str:
    if "GetResInfo" in endpoint:
        required = {"custNo", "reqType", "orderNo", "reqYmd"}
        pairs = []
        for key in ["custNo", "reqType", "orderNo", "reqYmd"]:
            if key not in params:
                continue
            val = params[key]
            if val is None:
                raise ValueError(f"[EPost] 필수 파라미터 '{key}'가 누락되었습니다.")
            sv = _sv(val)
            if key in required and not sv.strip():
                raise ValueError(f"[EPost] 필수 파라미터 '{key}'가 비어 있습니다.")
            pairs.append(f"{key}={sv}")
        return "&".join(pairs)

    is_insert = (not endpoint) or ("InsertOrder" in endpoint)
    required = {"custNo", "apprNo", "recNm", "recZip", "recAddr1", "recAddr2", "recTel", "orderNo"}
    pairs: list[str] = []
    for key in INSERT_ORDER_KEYS:
        if key not in params:
            continue
        val = params[key]
        if val is None:
            continue
        sv = _sv(val)
        is_req = key in required
        if not is_req and sv == "":
            continue
        if is_insert and is_req and not sv.strip():
            is_return = str(params.get("reqType")) == "2"
            if key == "ordAddr2" or (key == "recAddr2" and not is_return):
                sv = "없음"
            elif is_return and key == "recAddr2":
                raise ValueError("반품인 상세주소(recAddr2)가 비어 있습니다. 수거지 동·호수·층을 입력해주세요.")
            else:
                raise ValueError(f"필수 파라미터 '{key}'가 비어 있습니다. 주소/연락처를 다시 확인해주세요.")
        elif (not is_insert) and is_req and not sv.strip():
            continue
        if is_insert and is_req and str(params.get("reqType")) == "2" and key == "recAddr2" and sv.strip() == "없음":
            raise ValueError('반품인 상세주소(recAddr2)에 "없음"은 사용할 수 없습니다.')
        pairs.append(f"{key}={sv}")

    for key, value in params.items():
        if key in INSERT_ORDER_KEYS or value is None:
            continue
        sv = _sv(value).strip() if not isinstance(value, (int, float, bool)) else _sv(value)
        if not sv:
            continue
        pairs.append(f"{key}={sv}")
    return "&".join(pairs)


def build_return_pickup_params(input_data: dict[str, Any]) -> dict[str, Any]:
    pickup = input_data["pickup"]
    center = input_data["center"]
    pickup_phone = require_phone(pickup.get("phone"), "수거 연락처(recTel)")
    center_phone = require_phone(center.get("phone"), "센터 연락처(ordMob)")
    addr1, addr2 = split_pickup_address(pickup.get("addr1"), pickup.get("addr2"))
    if len(addr1) < 2:
        raise ValueError("수거지 도로명 주소(recAddr1)가 없습니다.")
    if len(addr2) < EPOST_PICKUP_DETAIL_MIN_LEN:
        raise ValueError("수거지 상세주소(recAddr2)가 없습니다. 동·호수·층을 2글자 이상 입력해주세요.")
    qty = int(input_data.get("qty") or 1)
    if qty < 1:
        raise ValueError("박스 수량은 1개 이상이어야 합니다.")
    if qty > 99:
        raise ValueError("박스 수량은 99개 이하여야 합니다.")
    return {
        "custNo": input_data["cust_no"],
        "apprNo": input_data["appr_no"],
        "payType": "2",
        "reqType": "2",
        "officeSer": resolve_office_ser({"EPOST_OFFICE_SER": str(input_data.get("office_ser") or "")}),
        "orderNo": input_data["order_no"],
        "ordCompNm": EPOST_CONTRACT_COMP_NM,
        "ordNm": truncate_utf8_bytes(EPOST_CONTRACT_COMP_NM, 40),
        "inqTelCn": center_phone,
        "ordZip": normalize_zip(center.get("zip")),
        "ordAddr1": normalize_addr1(center.get("addr1")),
        "ordAddr2": resolve_center_addr2(center.get("addr2")),
        "ordMob": center_phone,
        "recNm": truncate_utf8_bytes(sanitize_plain_field((pickup.get("name") or "고객").strip()), 40),
        "recZip": normalize_zip(pickup.get("zip")),
        "recAddr1": addr1,
        "recAddr2": normalize_pickup_addr2(addr2),
        "contCd": "025",
        "goodsNm": input_data.get("goods_nm") or "해외배송 물품",
        "weight": int(input_data.get("weight") or 2),
        "volume": int(input_data.get("volume") or 60),
        "qty": qty,
        "microYn": "Y" if input_data.get("micro") else "N",
        "delivMsg": input_data.get("deliv_msg") or None,
        "retVisitYmd": normalize_ret_visit_ymd(input_data["ret_visit_ymd"]),
        "testYn": input_data.get("test_yn") or "N",
        "printYn": "Y",
        "recTel": pickup_phone,
    }


def sanitize_insert_order_body(body: dict[str, Any]) -> dict[str, Any]:
    allowed = set(INSERT_ORDER_KEYS)
    cleaned = {k: v for k, v in body.items() if k in allowed}
    for key in ("ordMob", "ordTel", "recMob", "recTel", "inqTelCn"):
        if cleaned.get(key) not in (None, ""):
            cleaned[key] = normalize_phone(str(cleaned[key]))
    if str(cleaned.get("reqType", "")) == "2":
        cleaned.pop("recMob", None)
        if "ordMob" in cleaned:
            cleaned["ordMob"] = require_phone(str(cleaned.get("ordMob") or ""), "주문자 휴대폰(ordMob)")
        if "recTel" in cleaned:
            cleaned["recTel"] = require_phone(str(cleaned.get("recTel") or ""), "수취인 연락처(recTel)")
        if cleaned.get("inqTelCn") not in (None, ""):
            cleaned["inqTelCn"] = require_phone(str(cleaned["inqTelCn"]), "문의전화(inqTelCn)")
    if str(cleaned.get("reqType", "")) == "2":
        cleaned["ordCompNm"] = EPOST_CONTRACT_COMP_NM
        cleaned["ordNm"] = truncate_utf8_bytes(EPOST_CONTRACT_COMP_NM, 40)
        cleaned["officeSer"] = resolve_office_ser(
            {"EPOST_OFFICE_SER": str(cleaned.get("officeSer") or "")}
        )
    if isinstance(cleaned.get("ordCompNm"), str):
        cleaned["ordCompNm"] = truncate_utf8_bytes(
            sanitize_plain_field(cleaned["ordCompNm"]), EPOST_ORD_COMP_NM_MAX_BYTES
        )
    if isinstance(cleaned.get("ordNm"), str):
        cleaned["ordNm"] = truncate_utf8_bytes(sanitize_plain_field(cleaned["ordNm"]), 40)
    if isinstance(cleaned.get("recNm"), str):
        cleaned["recNm"] = truncate_utf8_bytes(sanitize_plain_field(cleaned["recNm"]), 40)
    for key in ("ordAddr1", "ordAddr2", "recAddr1", "recAddr2"):
        if isinstance(cleaned.get(key), str):
            cleaned[key] = truncate_utf8_bytes(sanitize_plain_field(cleaned[key]), EPOST_ADDR_MAX_BYTES)
    if isinstance(cleaned.get("goodsNm"), str):
        cleaned["goodsNm"] = truncate_utf8_bytes(
            sanitize_plain_field(cleaned["goodsNm"]), EPOST_GOODS_NM_MAX_BYTES
        )
    if isinstance(cleaned.get("delivMsg"), str) and cleaned["delivMsg"]:
        cleaned["delivMsg"] = truncate_utf8_bytes(
            sanitize_plain_field(cleaned["delivMsg"]), EPOST_DELIV_MSG_MAX_BYTES
        )
    return cleaned


def resolve_cancel_req_ymd(epost_pickup_date: str | None = None, requested_at: str | None = None) -> str:
    from_res = re.sub(r"\D", "", epost_pickup_date or "")[:8]
    if len(from_res) == 8:
        return from_res
    if requested_at:
        try:
            dt = datetime.fromisoformat(requested_at.replace("Z", "+00:00"))
            return dt.astimezone(KST).strftime("%Y%m%d")
        except ValueError:
            pass
    return today_kst().strftime("%Y%m%d")
