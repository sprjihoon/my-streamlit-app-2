# 창고 하이브리드 카트피킹 개발 안내

틸리언 기존 로그인·직원 계정을 그대로 쓴다. 피킹 작업자 계정은 `pick1`, `pick2`이고 비밀번호는 `1234`이다. 입고·반품·정산 테이블은 읽거나 쓰지 않는다.

화면

- PC 출고 준비: `/warehouse`
- PC 진행 현황: `/warehouse/live`
- 태블릿 피킹: `/warehouse/picking`
- 단건 역발행: Windows PC 프로그램 `desktop/reverse_issue`

## 작업 흐름

```
PC 출고 준비
  주문 엑셀 저장 · 송장 PDF 저장 · 긴급 등록·삭제
  서버가 단건을 빼고 합포장만 로케이션 동선 순으로 마킹
  상품 로케이션이 하나라도 비어 있으면 그 송장 전체를 마킹 번호 뒤로 민다
  엑셀에만 있거나 PDF에만 있거나 로케이션이 빈 송장은 확인 필요로 남기고, 클릭 후 제품 바코드로 처리한다
  프린터 인쇄: 전체, 마킹 번호, PDF 차수, 업체명으로 합포장을 마킹 번호 순으로 출력
  마킹 번호는 우체국 송장 오른쪽 아래에 검정으로 찍는다

태블릿 피킹
  작업자가 PDF 차수 또는 업체명을 고르고, 출력된 시작번호·끝번호 입력
  카트 번호는 고르지 않는다. 서버가 그 구간을 카트 빈 1..N에 자동 배정
  상품은 로케이션 동선 순이고, 같은 위치에서는 수량이 많은 상품을 먼저 집는다
  화면은 현재·다음 위치 칩, 수량, 남은 동선을 보여 준다
  상품 스캔 후 점등된 빈에 투입
  단건은 하단 수거함에 모은다

단건 역발행 PC
  상품 스캔 → 서버가 단건 송장 1건 선택
  저장된 PDF 출력 → 이지오토에 송장번호·바코드 입력
```

합포장과 단건을 나누는 기준은 SKU 1종, 내품 수량 1이다. 단건 송장은 미리 인쇄하지 않는다.

## 번호

| 번호 | 의미 |
|---|---|
| 원본 송장번호 | 이지어드민 PDF·엑셀의 송장번호 |
| 마킹 번호 | 서버가 합포장에만 붙이는 연속 번호. 로케이션 동선 순이며, 로케이션이 빈 송장은 맨 뒤다. 인쇄 시 우체국 송장 오른쪽 아래에 검정으로 찍힌다 |
| 빈 번호 | 태블릿 카트 칸. `빈 = 마킹번호 - 시작번호 + 1` |

출력과 목록은 마킹 번호 순이다. 마킹 번호는 `1~30`, `31~60`처럼 30장 단위로 고를 수 있다.
PC 출력은 전체, 마킹 번호 구간, PDF 차수, 업체명 중 하나로 합포장을 마킹 번호 순으로 뽑는다. 100장 이상도 가능하다.
태블릿 작업자가 그중 작업할 구간을 입력한다. 카트 번호는 고르지 않는다. 1번 빈에는 1번, 31번, 44번 송장이 올 수 있다.
한 카트에 넣을 수 있는 합포장 송장은 최대 60장이다. 시작 화면 기본값은 30장이다.

## 송장 출력

- 합포장: PC **프린터 인쇄**. **인쇄할 합포장**에서 전체, 마킹 번호, 송장 PDF 차수, 업체명 중 하나로 고른 합포장을 마킹 번호 순으로 출력한다. 단건은 여기서 뽑지 않는다. PDF 차수는 송장 PDF 업로드 묶음이고, 마킹 번호와는 다르다. 인쇄가 마킹을 함께 한다. 마킹 전에 마킹 번호를 고르면 인쇄 때 먼저 마킹한다. 마킹 번호는 우체국 송장 오른쪽 아래에 검정으로 찍힌다. PDF 페이지가 A4여도 남는 여백이 아니라 실제 송장 영역을 기준으로 한다.
- 긴급 등록은 이름, 연락처, 바코드, 송장번호 중 하나를 한 검색창에 넣어 찾고, 등록된 목록에서 삭제한다. 마킹 전에 등록하면 앞 번호를 받는다. 이미 마킹된 뒤 해제하면 번호는 합포장 마킹을 다시 해야 바뀐다.
- 저장된 주문은 10건씩 페이지로 보고, 로케이션 칸에 실제 위치와 빈 칸을 표시한다.
- PDF가 없는 합포장은 마킹·인쇄에서 빠지고, 출고 준비 화면의 **PDF 없는 합포장** 목록에 남는다. PDF를 다시 저장하면 다음 인쇄 때 포함된다.
- 이지어드민 **확장주문검색** `.xls`는 HTML 표로 읽는다. 수령자는 `수령자이름`, 연락처는 `수령자휴대폰`을 쓴다.
- Globox 송장 PDF는 `등기번호`로 주문과 연결한다. 전화번호는 송장번호로 쓰지 않는다.
- 로케이션이 빈 상품이 하나라도 있으면 그 송장 전체를 저장한다. 합포장은 로케이션이 있는 송장 다음 마킹 번호를 받고, 단건은 역발행 대기열에서 뒤로 민다.
- 엑셀에만 있는 송장, PDF에만 있는 송장, 로케이션이 빈 송장은 출고 준비의 **확인 필요** 목록에 남긴다. 행을 클릭하고 제품 바코드를 스캔하면 기록한다. PDF가 있으면 그 쪽을 출력하고, 엑셀에만 있으면 기록만 한다. 로케이션이 빈 송장은 빈 로케이션 상품 바코드만 받는다.
- 태블릿은 PC에서 출력한 송장을 빈에 꽂은 뒤 피킹을 시작한다.
- 합포장 피킹이 끝나면 해당 송장 상태는 `picked`가 되고, 진행 현황의 피킹 중 합포장에서 빠진다.
- 끝나지 않은 배치를 닫으면 그 송장은 다시 `open`으로 돌아간다.
- 단건: PC 역발행 프로그램. 상품을 스캔한 뒤에만 출력한다.
- 새 송장번호를 만들지 않는다. 업로드한 PDF 페이지만 다시 출력한다.

## 단건 역발행 PC 프로그램

이지오토가 설치된 Windows PC에서 실행한다. 틸리언 계정으로 로그인한다. 서버 주소는 운영 백엔드 `https://my-streamlit-app-2-production.up.railway.app`이다.

1. 상품 바코드를 스캔한다.
2. 서버가 `open` 단건, 또는 수거함에 담긴 `picked` 단건 중 아직 나가지 않은 1건을 잡는다.
3. 해당 송장 PDF를 받아 A4 여백을 자르고 라벨 용지에 맞춘 뒤 출력한다.
4. 이지오토 창에 송장번호 Enter, 바코드 Enter 순으로 넣는다.
5. 출력과 입력이 끝나면 서버에 역발행 완료를 기록한다. 실패하면 잡은 송장을 다시 풀어 준다.

합포장 바코드는 거절한다. 카트에 배정만 되고 아직 수거되지 않은 단건도 역발행하지 않는다.

실행:

```bat
desktop\reverse_issue\run.bat
```

설치 파일:

```bat
desktop\reverse_issue\build.bat
```

결과: `desktop/reverse_issue/dist/TillionReverse.exe`

설정 예시는 `desktop/reverse_issue/settings.json.example`이다. 운영 서버 주소, 라벨 프린터, 이지오토 창 제목, 회전값을 PC마다 저장한다.

## 주요 코드

| 위치 | 역할 |
|---|---|
| `backend/app/api/picking.py` | 피킹·마킹·인쇄·역발행 API |
| `backend/app/services/picking/intake.py` | 엑셀·PDF 저장, 긴급 등록·해제 |
| `backend/app/services/picking/marking.py` | 합포장 마킹, 시작·끝 번호 구간 |
| `backend/app/services/picking/print_job.py` | 합포장 인쇄 PDF, 우체국 송장 오른쪽 아래 검정 마킹 |
| `backend/app/services/picking/reverse_issue.py` | 단건 매칭·완료 |
| `backend/app/services/picking/gaps.py` | 엑셀·PDF 불일치와 빈 로케이션 기록·스캔 |
| `backend/app/services/picking/batch_planner.py` | 배치 구성, 단건 판별, 로케이션 후 수량 순 피킹 |
| `frontend/src/components/picking/RouteGuide.tsx` | 태블릿 동선 칩·수량·다음 이동 |
| `frontend/src/app/warehouse/page.tsx` | PC 출고 준비 |
| `frontend/src/app/warehouse/live/page.tsx` | PC 진행 현황 |
| `frontend/src/app/warehouse/picking` | 태블릿 피킹 |
| `backend/app/services/picking/live.py` | 진행 스냅샷·실시간 갱신 |
| `desktop/reverse_issue/` | 단건 역발행 PC 프로그램 |

태블릿 계약 초안: `docs/warehouse/picking-api.openapi.yaml`

이지어드민 API 연동 기준: [ezadmin-api.md](ezadmin-api.md). 지금은 엑셀·PDF 업로드를 유지하고, API는 나중에 붙인다.

## API

인증은 기존 세션 토큰이다. query `token` 또는 `Authorization: Bearer`.

| 메서드 | 경로 | 동작 |
|---|---|---|
| `GET` | `/picking/orders` | 저장된 주문. `page`, `pageSize`로 나눈다 |
| `POST` | `/picking/orders/excel` | 주문 엑셀 저장 |
| `POST` | `/picking/orders/pdf` | 송장 PDF 저장·페이지 연결 |
| `GET` | `/picking/urgent` | 등록된 긴급 송장 목록 |
| `POST` | `/picking/urgent` | 긴급 등록 |
| `DELETE` | `/picking/urgent/{invoice}` | 긴급 해제 |
| `POST` | `/picking/marks/assign` | 합포장 마킹 |
| `POST` | `/picking/marks/print` | 합포장 인쇄 구간 확정 |
| `GET` | `/picking/marks/pdf` | 합포장 인쇄 PDF |
| `POST` | `/picking/preview` | 시작 미리보기 |
| `POST` | `/picking/batches` | 시작번호·끝번호로 빈 배정 |
| `GET` | `/picking/live` | 출고·피킹·역발행 진행 스냅샷 |
| `GET` | `/picking/live/stream` | 작업이 바뀔 때 진행 스냅샷을 보내는 실시간 연결 |
| `GET` | `/picking/reverse/queue` | 단건 역발행 대기·완료 |
| `POST` | `/picking/reverse/scan` | 바코드로 단건 송장 1건 잡기 |
| `GET` | `/picking/reverse/{invoice}/pdf` | 단건 송장 PDF |
| `POST` | `/picking/reverse/{invoice}/complete` | 역발행 완료 |
| `POST` | `/picking/reverse/{invoice}/release` | 실패 시 잡은 송장 해제 |
| `POST` | `/picking/reverse/{invoice}/reprint` | 재출력 대상 확인 |
| `POST` | `/picking/gaps/scan` | 확인 필요 송장 바코드 스캔 |
| `GET` | `/picking/gaps/pdf` | 확인 필요 송장 PDF 한 쪽 |

## 로컬 확인

운영 DB에 쓰지 않는다. 테스트는 `tests/conftest.py`의 임시 DB만 사용한다.

```bash
python -m pytest tests/test_picking.py tests/test_picking_intake.py tests/test_picking_reverse.py tests/test_picking_api_contract.py tests/test_picking_print_scope.py tests/test_picking_live.py tests/test_picking_workers.py tests/test_picking_status.py tests/test_picking_gaps.py tests/test_picking_sample_cases.py -q
```

```bash
# 백엔드
uvicorn backend.app.main:app --reload --port 8000

# 프론트
cd frontend && npm run dev
```

태블릿 Mock: `/warehouse/picking?adapter=mock&print=0&latency=0&dev=1`

2026-12-29 검증: pytest 38건, Playwright 16건, 격리 시뮬레이션에서 같은 위치는 수량이 많은 상품을 먼저 집고, 로케이션이 바뀌면 그다음으로 넘어가며, 빈 로케이션은 맨 뒤였다. 샘플 엑셀·PDF 합포장 1건도 끝까지 피킹했다.

## 배포

`main`에 push하면 Vercel(프론트)과 Railway(백엔드)가 자동 배포된다. 로컬 `npm run build` 결과로 배포하지 않는다.
