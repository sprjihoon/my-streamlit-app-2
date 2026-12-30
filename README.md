# my-streamlit-app (tillion.io.kr)

## 배포 정책 ⚠️

### ✅ 허용: Vercel + Railway 배포

```bash
# main 브랜치에 push하면 자동 배포
git push origin main
```

- **Vercel** (프론트엔드): main 브랜치 push → 자동 빌드·배포
- **Railway** (백엔드): main 브랜치 push → Docker 빌드·자동 배포

### ❌ 금지: 로컬 배포

```bash
# 아래 명령어는 로컬 개발용이며 배포에 사용하지 않는다
npm run build   # ❌ 로컬 빌드 금지
npm run start   # ❌ 로컬 서버 실행은 개발용으로만
```

로컬에서 빌드하거나 `.next` 빌드 결과를 직접 배포하지 않는다.  
모든 배포는 **GitHub main 브랜치 push → Vercel/Railway 자동 CI/CD**로만 진행한다.

---

## 직원관리 — 근로계약 · 급여대장

화면: [근로계약](https://tillion.io.kr/employment-contracts), [급여대장](https://tillion.io.kr/payroll-ledger), [급여명세서](https://tillion.io.kr/payroll-slips)

급여 계산은 엑셀 급여대장과 같다. 회사는 실수령액·세전금액·연봉 중 하나만 넣고, 4대보험과 소득세는 자동이다.

### 신규 직원

1. **사용자 관리**에서 계정 등록: 아이디, 성함(닉네임), 팀, 직급, 입사일. 성함은 계약서·급여대장이 사람을 찾는 기준이다.
2. **근로자**가 로그인해 근로계약에서 성명, 주민등록번호, 주소, 연락처를 저장하고 도장을 등록한다. 급여와 공제는 보이지 않는다. 계약서를 확인한 뒤 **근로자가 먼저 날인**한다.
3. **관리자**가 작성 대상에서 회사 항목을 넣고 날인한다. 근로자 날인이 있어야 회사 날인을 할 수 있다. 장명찬처럼 관리자이면서 직원인 계정도 본인 기재 → 근로자 날인 → 회사 날인 순서로 한다. 시스템 계정 `admin`만 제외한다.
4. 회사 날인이 끝나면 근로자의 **근로계약 메뉴는 숨긴다.** 관리자가 재계약(갱신)을 시작하면 초안이 다시 열리고 메뉴가 나타난다. 완료 보관은 관리자만 본다.

관리자가 적는 값

- 직무, 직급, 입사일, 계약 시작. 계약 종료는 기간제만 적고, 없으면 비워 둔다.
- 실수령액 / 세전금액 / 연봉 중 하나
- 차량지원, 식대, 직책수당
- 기본근로시간(기본 209시간). 단시간이면 그 시간
- 초과·휴일·야간 시간이 있으면 그때만
- 공제대상 가족 수(기본 1명). 소득세 조견표가 이 숫자를 쓴다

적지 않는 값 — **급여 계산** 또는 저장 시 채워진다

- 평일 `09:00~18:00`, 휴게 1시간, 주 5일
- 국민연금 = 과세월급 × 4.75% (천원 단위 내림 후 10원 내림)
- 건강보험 3.595%, 장기요양 13.14%(건강보험의), 고용보험 0.9%
- 산재보험은 회사 전액(과세임금 × 0.8%, 도소매·소비자용품수리). 근로자 실수령에서 빼지 않고 급여명세서 산출근거에만 적는다.
- 소득세 = 엑셀의 2023 간이세액표
- 주민세 = 소득세 × 10%
- 공제합계, 총급여, 시급, 기본급, 나머지 실수령·세전·연봉

완료된 계약서 PDF는 모두 남고 **관리자만** 완료 보관에서 확인·출력한다. 근로계약 메뉴는 처음 작성 중이거나 **재계약(갱신)** 초안이 있을 때만 보이고, 날인이 끝나면 숨긴다. 연봉 인상이나 주소 변동 등으로 **재계약**하면 이전 내용을 복사한다. 근로자와 관리자가 바뀐 항목만 고치고, **주민번호는 고정**이다. 예전 PDF는 그대로 둔다.

### 급여대장

- **대장 만들기**: 전월 급여대장을 기준으로 한다. 실수령, 차량지원, 식대, 직책, 근로시간이 같으면 국민연금·소득세·입사일과 노무사 금액을 유지한다. 그 값이 바뀐 사람만 연금과 소득세를 유지한 채 보험료와 기본급을 다시 구한다.
- 계약 종료일이 시작일부터 1년짜리 자동 날짜이면 비운 것으로 본다. 그 날짜만으로 대장에서 빼지 않는다.
- 퇴사일이 그달 1일보다 앞이면 그달부터 빠진다. 퇴사하는 달은 대장에 남는다. 계정이 없는 사람은 그달 포함을 끄고 이달 변동을 저장한다. 전월 기준으로 다시 만들면 전월에 있던 사람은 다시 들어온다.
- 2026년 10월은 주신 엑셀 금액을 그대로 둔다.
- **이달 변동 저장**: 연장·휴일·야간, 실수령, 연차수당, 상여, 근태공제, 퇴사 제외를 그달 대장에 반영한다.
- **전월 기준으로 다시 만들기**: 그달 대장을 전월 대장과 근로계약으로 다시 만든다. 국민연금과 소득세는 전월 금액을 유지한다.
- **노무사 전달용 엑셀**: 10월에 주신 양식(사람별 시트, 급여대장, 급여명세서, 조견표, 수령 확인)에 그달 인원과 금액을 넣어 받는다.

### 아르바이트

화면: [아르바이트 관리대장](https://tillion.io.kr/part-time), [급여명세서](https://tillion.io.kr/part-time/slips)

달력에 넣은 근무가 기준이다. 재직 중인 알바는 일용근로만 엑셀에 넣고, 그만둔 알바는 그달에 일한 기록이 있으면 넣는다. 엑셀에서 빼기로 한 알바는 두 파일 모두에서 빠지고 주휴수당도 없다.

- **노무사 근무시간**: 이름, 주민번호, 근무일, 근무시간, 주휴시간, 시급, 총지급액. 근무일은 `11/2, 11/3`처럼 그달 날짜다. 총지급액은 근무수당과 주휴수당을 더한 금액이다.
- **노무사 잡급대장**: 기존 잡급대장 양식이다. 근무한 날 칸에 1을 표시하고, 기본근무시간, 주휴시간, 시급, 보험료를 채운다.
- **근로자에게 명세서 제공**: 그달 대장으로 사람별 급여명세서 PDF를 만든다. 제공한 뒤에 근로자는 [급여명세서](https://tillion.io.kr/payroll-slips)에서 본인 것만 연월별로 확인한다. 관리자는 전체 명세서를 확인하고, 제공 전에도 미리보기와 전체 PDF를 받는다.
- 명세서 숫자는 칸 안에 맞추고, 임금산정기간·총근로일수 날짜는 `2026.11.01~11.30`처럼 줄인다. 산재보험은 회사부담으로만 표시한다.
- 다른 달 엑셀을 그대로 넣으려면 급여대장 파일을 올린다. 성함이 같은 계정에는 계약 초안도 반영된다.

---

## ⚠️ Railway 네트워크 제약 — 우체국 API 호출 아키텍처

> **차후 개발 필독**: Railway 서버에서 직접 우체국 API를 호출하면 차단됩니다.

### 차단되는 경로

| 호출 대상 | 도메인 | 상태 |
|-----------|--------|------|
| 우체국 계약소포 API | `ship.epost.go.kr` | ❌ Railway(싱가포르)에서 직접 호출 차단 |
| 우체국 EMS / K-Packet | `eship.epost.go.kr` | ❌ Railway에서 직접 호출 차단 → ICN 릴레이 사용 |
| 우체국 공개 종적조회 | `service.epost.go.kr` | ❌ Railway에서 timeout (IP 차단 추정) |
| 우체국 신형 추적 | `ntrack.epost.go.kr` | ❓ 미확인 (동일 차단 가능성 높음) |

### 현재 우회 방법

#### 1. 계약소포 API (`ship.epost.go.kr`) — ✅ 해결됨
- **경로**: Railway → `EPOST_RELAY_URL`(`tillion.io.kr`) → `ship.epost.go.kr`
- `tillion.io.kr`은 국내 서버이므로 우체국 API 직접 호출 가능
- `backend/app/services/epost/client.py` `call_epost()` 함수가 이 경로를 사용
- 관련 env var: `EPOST_RELAY_URL`, `EPOST_RELAY_SECRET`

#### 2. Vercel Seoul(ICN) API Route — ✅ 구현됨
- `frontend/src/app/api/epost-relay/route.ts` — `preferredRegion = 'icn1'`
- 허용 호스트: `ship.epost.go.kr`(계약소포), `eship.epost.go.kr`(해외배송 EMS), `service.epost.go.kr`(종적조회 GET)
- 해외배송 경로: Railway → `EPOST_RELAY_URL` → `/api/epost-relay` → `eship.epost.go.kr`
- 관련 env var: `EPOST_RELAY_SECRET` (Railway·Vercel 양쪽 동일 값 설정 필요)

#### 3. 공개 종적조회 (`service.epost.go.kr`) — ✅ 해결됨 (2026-09-10)
- **경로**: Railway → `VERCEL_APP_URL`(`tillion.io.kr`) `/api/epost-relay` → `service.epost.go.kr`
- `route.ts`: `isAllowedUrl()` 로직으로 `service.epost.go.kr` GET 허용, `arrayBuffer()` 바이너리 전달
- `client.py`: `_track_via_vercel_relay()` 함수가 EUC-KR 디코딩 후 `treat_status_from_tracking_text()` 호출
- **Railway env**: `VERCEL_APP_URL=https://tillion.io.kr` ✅ 설정 완료

> **tracker.delivery GraphQL (방안 A)**도 사용 가능:  
> `TRACKER_DELIVERY_CLIENT_ID` / `TRACKER_DELIVERY_CLIENT_SECRET` Railway env 등록 시 1순위로 사용됨

### 상태 조회 현재 동작 (2026-09-10 기준)

```
송장조회 버튼 클릭
  └─ GetResInfo (계약 API, tillion.io.kr 릴레이) → 수거완료(01)까지 정상 갱신
  └─ _track_via_vercel_relay() (Vercel ICN → service.epost.go.kr)
      └─ EUC-KR 디코딩 → treat_status_from_tracking_text() → 최신 상태 추출
      └─ 이동중(02) / 배달준비(06) / 배달중(07) / 배달완료(03) 갱신 가능
  └─ _track_via_epost_trace() (Railway 직접 → 차단, fallback 유지)
```

> ⚠️ **HTML 파싱 주의**: `service.epost.go.kr` 페이지에는 진행 단계 레이블로 '배달완료' 텍스트가
> 항상 포함됨. `treat_status_from_tracking_text()`는 실제 이력 `<td>` 행만 역순 파싱해 오탐 방지.
> 날짜/시간이 **별도 TD로 분리**되며 이력은 **오름차순** (마지막 행 = 최신).
>
> **상태코드 전체 10단계**: `신청접수(00)→운송장출력(04)→접수확인(08)→수거준비(05)→배차신청(09)→수거완료(01)→이동중(02)→배달준비(06)→배달중(07)→배달완료(03)`

### 유지보수 엔드포인트

```
POST /kpost-pickup/maintenance/reset-status?secret=<EPOST_RELAY_SECRET>
Body: {"tracking_nos": ["78901..."], "treat_status": "05"}
```
- DB 상태를 직접 수정 (인증: `EPOST_RELAY_SECRET` 값 사용)
- 잘못 변경된 상태 복구 또는 테스트 목적으로 사용

---

## 📦 회수접수(kpost-pickup) 배송추적 API

### 추적 흐름

```
접수 후 상태 갱신 요청
        ↓
_sync_pickup_like_infront()   [backend/app/api/kpost_pickup.py]
  ├─ [1] GetResInfo (계약 API, ship.epost.go.kr)
  │        order_no + req_ymd → 신청접수~수거완료 단계 갱신
  │
  └─ [2] track_regi_no (공개 종적조회)
           → 수거완료(01) 이후 이동중·배달중·배달완료 단계 추적
           ├─ 1순위: tracker.delivery GraphQL   (자격증명 있을 때)
           ├─ 2순위: Vercel ICN 릴레이           (VERCEL_APP_URL 설정 시)
           └─ 3순위: service.epost.go.kr 직접   (Railway 차단 fallback)
```

> **상태는 앞으로만 진행** — `_apply_tracking_info()`에서 `TREAT_STATUS_ORDER` 기준으로
> 이미 더 진행된 상태를 이전 상태로 되돌리지 않음.

---

### 추적 방법 3가지

#### 1순위 — tracker.delivery GraphQL
- 함수: `_track_via_tracker_delivery()` (`backend/app/services/epost/client.py`)
- 필요 env: `TRACKER_DELIVERY_CLIENT_ID`, `TRACKER_DELIVERY_CLIENT_SECRET`
- 대상 URL: `https://apis.tracker.delivery/graphql` (`carrierId: "kr.epost"`)
- 상태 코드 매핑:

| tracker.delivery 코드 | → Korean text |
|---|---|
| `PICKUP_PENDING` / `PICKING_UP` | 수거준비 |
| `AT_PICKUP` | 수거완료 |
| `IN_TRANSIT` | 이동중 |
| `OUT_FOR_DELIVERY` | 배달중 |
| `DELIVERED` | 배달완료 |
| `ATTEMPT_FAILED` | 배달중 |

#### 2순위 — Vercel Seoul(ICN) 릴레이
- 함수: `_track_via_vercel_relay()` (`backend/app/services/epost/client.py`)
- 필요 env: `VERCEL_APP_URL`, `EPOST_RELAY_SECRET`
- 경로: Railway → `{VERCEL_APP_URL}/api/epost-relay` (ICN 리전, `preferredRegion='icn1'`) → `service.epost.go.kr`
- 릴레이 route: `frontend/src/app/api/epost-relay/route.ts`
  - `service.epost.go.kr` GET만 허용, 응답을 `arrayBuffer()` 바이너리 그대로 전달
  - Python 측에서 EUC-KR 디코딩 후 `treat_status_from_tracking_text()` 호출

#### 3순위 — service.epost.go.kr 직접 (fallback)
- 함수: `_track_via_epost_trace()` (`backend/app/services/epost/client.py`)
- 환경변수 불필요 (네트워크 직접 연결)
- Railway 싱가포르에서 timeout 차단 가능성 높음 → fallback 용도
- EUC-KR / UTF-8 자동 감지 디코딩

---

### 계약 API 상태조회 — GetResInfo

```python
# backend/app/services/epost/client.py
get_res_info(order_no, req_ymd, req_type="2")
# → call_epost("api.GetResInfo.jparcel", ...)
# → ship.epost.go.kr (EPOST_RELAY_URL 중계 경유)
```

- `req_ymd` 후보: `res_date` → `created_at` → `pickup_date` 순서로 시도 (`lookup_req_ymds()`)
- `get_res_info_with_dates(order_no, ymds)`: 날짜 목록을 순차 시도해 유효 응답 반환

---

### 처리상태(treatStatus) 전체 10단계

| 코드 | Korean text | 순서 | 칩 색상 |
|---|---|---|---|
| `00` | 신청접수 | 0 | 회색 |
| `04` | 운송장출력 | 1 | 노랑 |
| `08` | 접수확인 | 2 | 연노랑 |
| `05` | 수거준비 | 3 | 주황 |
| `09` | 배차신청 | 4 | 진주황 |
| `01` | 수거완료 | 5 | 초록 |
| `02` | 이동중 | 6 | 파랑 |
| `06` | 배달준비 | 7 | 보라 |
| `07` | 배달중 | 8 | 핑크 |
| `03` | 배달완료 | 9 | 민트 |
| — | 취소 | — | 빨강 |

- **최종 상태** (`FINAL_TREAT_STATUSES`): `배달완료`, `신청취소` → 이후 조회 중단
- DB에는 숫자 코드가 아닌 **Korean text**로 저장 (`treat_status` 컬럼)

---

### 배송추적 관련 API 엔드포인트

| 메서드 | 경로 | 동작 | 권한 |
|---|---|---|---|
| `POST` | `/kpost-pickup/refresh-status` | 미완료 접수 전체 상태 일괄 갱신 (최대 200건, 8 스레드 병렬) | 로그인 |
| `GET` | `/kpost-pickup/{id}?refresh=true` | 특정 1건 상태 즉시 갱신 | 로그인 |
| `GET` | `/kpost-pickup/debug-track/{regi_no}` | 4가지 추적 경로 모두 테스트 결과 반환 | 관리자 |
| `PATCH` | `/kpost-pickup/{id}/treat-status` | 특정 건 처리상태 수동 강제 변경 | 관리자 |
| `POST` | `/kpost-pickup/maintenance/reset-status` | 송장 목록 상태 직접 수정 (EPOST_RELAY_SECRET 인증) | 유지보수 |
| `GET` | `/kpost-pickup/maintenance/inspect` | DB 레코드 + insert_snapshot 조회 | 유지보수 |

---

### 관련 환경변수 (Railway)

| 환경변수 | 용도 | 필수 |
|---|---|---|
| `EPOST_API_KEY` | 우체국 계약소포 API 키 | ✅ |
| `EPOST_SECURITY_KEY` | SEED-128 암호화 보안키 | ✅ |
| `EPOST_CUSTOMER_ID` | 우체국 고객번호 | ✅ |
| `EPOST_APPROVAL_NO` | 우체국 승인번호 | ✅ |
| `EPOST_RELAY_URL` | 계약 API 중계 서버 URL (tillion.io.kr) | ✅ |
| `EPOST_RELAY_SECRET` | 중계 인증 시크릿 (Vercel·Railway 동일 값) | ✅ |
| `VERCEL_APP_URL` | 공개 종적조회 Vercel 릴레이 URL | ✅ |
| `TRACKER_DELIVERY_CLIENT_ID` | tracker.delivery GraphQL 클라이언트 ID | 선택 |
| `TRACKER_DELIVERY_CLIENT_SECRET` | tracker.delivery GraphQL 시크릿 | 선택 |

---

## 해외배송 접수 (EMS / EMS 프리미엄 / K-Packet)

창고 직원이 tillion에서 **결제 없이** 우체국 해외발송을 바로 접수한다. 고객 앱(Infront)의 결제·보관료 게이트는 없다.

화면: `/overseas-shipping` (접수), `/overseas-shipping-list` (목록·취소), `/overseas-shipping-list/{id}` (접수 상세), `/overseas-senders`, `/overseas-recipients`, `/overseas-hs-codes`

### 접수 흐름

```
로그인
  → GET /overseas-shipping/meta          발송인 기본값, 배송방법, HS 카탈로그
  → GET /overseas-shipping/nations       배송방법별 우체국 발송 가능 국가
  → GET /overseas-shipping/quote         우체국 예상요금 (후납, 화면 표시)
  → GET /overseas-shipping/saved-addresses  기본 주소 자동입력
  → 주문 엑셀 업로드 (합포 1건)  POST /overseas-shipping/import-excel
  → 파일에 있는 수취인·주소·품목만 채우고, 없는 칸은 비워 직접 입력
  → 발송인 이름 수정 (화면 기본값은 EMS_SENDER_NAME, 없으면 스프링풀필먼트)
  → 구글 Places 자동완성 + Address Validation 추천
  → 화물/서류 선택. 서류는 박스 크기를 넣지 않는다
  → 접수 칸 아래 세관 인보이스 표에서 제품명·HS 품목·수량·단가·HS코드·원산지를 입력
  → 체크한 행에는 칸마다 같은 값을 한 번에 넣고, 고른 행은 한 번에 지운다
  → POST /overseas-shipping/preview      확인 전 DB·우체국 미기록
  → 확인 후 POST /overseas-shipping      eship.epost.go.kr 즉시 접수
  → GET /overseas-shipping/{id}/label    방식별 우체국 A4 출력서류 (JSON, format=pdf)
  → 화면 /overseas-print/{id} 에서 인쇄
  → 접수목록에서 같은 서류를 다시 연다 (취소 후에도 가능)
  → 목록의 관리 칸에서 접수 취소를 누른다. 실접수는 우체국 취소 후 상태를 취소로 바꾼다. 취소된 건도 출력서류는 남는다
```

- 확인(`confirm=true`) 전에는 접수·취소를 쓰지 않는다.
- 같은 직원 + 같은 전화번호 + 당일 + 같은 내용(배송방법, 국가, 주소, 무게, 박스, 품목, 합포번호 또는 관리번호)만 중복 가드다. 내용이 다르면 같은 수취인이어도 접수한다. 테스트 접수는 실접수를 막지 않는다. 겹치면 새 내용은 우체국으로 나가지 않고, 화면은 오류로 보여 준다.
- 테스트 접수 체크는 관리자만 본다. 일반 사용자는 우체국 키가 있으면 항상 실접수다. 서버도 그 사용자의 `test_mode`를 무시한다.
- EMS 키가 없으면 `live_ready=false` 이고 테스트 접수(등기번호 `EG`/`FX`/`LK` 접두어)만 저장한다.
- 실접수는 Railway `EMS_*` + `EPOST_RELAY_URL` 이 있을 때만 `eship.epost.go.kr` 로 나간다. 접수 `regData`는 SEED128, EUC-KR이다.
- 요금은 우체국 후납. 접수 화면에서 `GET /overseas-shipping/quote` 로 화물·서류 예상요금을 나눠 보여 준다.
- 접수목록은 발송인과 수취인을 같이 보여 준다. 검색에도 발송인 이름이 들어간다. 지출 칸은 우체국 요금, 미국·영국 DDP, 그 합계를 보여 준다. DDP는 접수 당시 계산값을 저장하고, 예전 건은 저장값이 없으면 같은 식으로 다시 계산한다.
- 관리자만 접수 행을 삭제할 수 있다. 아직 취소되지 않은 실접수는 우체국 취소가 된 뒤에 목록에서 지운다.

### 주문 엑셀로 입력

접수 화면의 **엑셀 업로드**는 주문 내려받기 파일(HTML로 저장된 `.xls` 또는 `.xlsx`)을 합포번호 기준으로 접수 1건으로 읽는다. 같은 합포의 상품 행은 세관 인보이스 품목이다.

| 엑셀 | 접수 화면 |
|---|---|
| 수령자, 수령자전화 | 수취인 이름, 연락처 |
| 배송지주소 | 국가, 우편번호, 주/도, 시/군, 상세주소. 우편번호 칸이 비어 있으면 주소 문장에서 읽는다 |
| 메모 | 메모 |
| 판매개수 | 세관 인보이스 수량 |
| 실제 상품명 | 제품명. 접수에 저장되고 상세 화면에서 다시 본다. HS 품목란에는 넣지 않는다. 저장된 HS와 이름이 같을 때만 그 품목을 채운다 |
| 원산지 `국내` 또는 국내 지역명 | 원산지 `KR`. 비어 있으면 비워 둔다 |
| 중량 | 총중량(g). 30 미만은 kg로 보고 1,000을 곱한다. 30 이상은 g로 본다. 합포 행을 더한다 |
| 구매자결제금액 | 품목의 결제금액(원). 세관 단가 USD는 비워 둔다 |
| 합포번호, 관리번호 | 접수에 저장하고 당일 중복 확인에 쓴다 |

박스 크기, 이메일, 단가 USD, HS코드는 접수 값으로 쓰지 않는다. 그 칸은 비워 두고 직원이 직접 입력한다. 발송인과 배송방법은 화면에 있던 값을 유지한다. 합포가 여러 개면 그중 1건을 고른 뒤 입력란을 채운다. 접수목록에서 행을 누르면 `/overseas-shipping-list/{id}` 에서 제품명과 HS 품목을 포함한 입력값을 다시 본다.

### 배송비와 관세 선납

우체국 배송비(`totalFee`)는 마진 없이 그대로 보여 준다. 환율 여유는 이 금액에 붙지 않는다.

미국 우편과 미국 EMS 프리미엄만 관세 선납(DDP) 청구액을 지출에 넣는다. 영국은 접수 때 걷지 않으므로 지출은 0원이고, 현지 부가세는 예비로만 보여 준다. 그 밖의 국가는 배송비만 보여 준다.

- 미국 우편 관세는 품목 HTS 일반세율이다. `610910`은 16.5%다. 표에 없거나 종량세인 HS는 10%로 채우지 않고 선납액을 비운다. 수수료는 USD 1.04 + 관세의 10%이고, 그 수수료에만 부가세 10%를 붙인다. 상품과 상품견본은 같은 세율이다. 개인 발송인이 개인에게 보내는 선물만 USD 100 이하에서 관세가 없고 신고수수료 USD 1.04와 부가세가 붙는다. 회사 발송인(스프링풀필먼트, 틸리언)은 선물로 접수해도 상품 세율을 쓴다.
- 청구액은 선납 달러 × 당일 환율을 원 단위로 반올림한 금액이다. 환율 2%와 1,000원 올림은 그 차액만 `환율 여유`로 보여 주고 지출 합계에 넣지 않는다.
- 배송요금 칸과 접수 확인창에는 청구액과 계산식을 같이 보여 준다. 미국 우편은 신고가액, 품목 세율, 운송사 수수료, 수수료 부가세, 청구액이다. 프리미엄은 품목 세율과 12.5% 중 큰 값, 수입처리수수료, 대납수수료, 청구액이다.
- 미국 신고가액 USD 2,500 초과는 EMS 프리미엄(FedEx DDP)만 선납 가능하다. 환율은 `EMS_USD_KRW_RATE`, 없으면 1400이다. 프리미엄 수입처리수수료는 가액의 0.3464%이고 최저 34.58달러, 최고 670.86달러다. 대납수수료는 17.50달러와 관세+수입처리수수료의 2.5% 중 큰 금액이다. 영국 예비의 파운드 환산은 `EMS_USD_PER_GBP`, 없으면 1.35다.
- 국가 목록은 배송방법(`premiumcd` 31/32/14)마다 `api.RetrieveNationListRequest.ems` 값을 받는다. K-Packet은 EMS보다 발송국이 적다.
- EMS·프리미엄(`premiumcd` 31/32)은 `EMS_APPROVAL_NO`, K-Packet(`14`)은 `EMS_KPACKET_APPROVAL_NO` 를 쓴다.

### 우체국에 보내는 값

계약 OpenAPI 항목명 그대로 보낸다. 한 칸짜리 `sendermobile` 은 없다.

- 내용품 구분(`EM_gubun`)은 화면에서 고른 값이다. 서류는 `Document`, 상품은 `Merchandise`, 선물은 `Gift`, 상품견본은 `Sample`이다. 서류로 바꾸면 선물·상품견본 선택은 접수에 넣지 않는다.
- 미국 선물이 USD 100 이하이고 발송인이 개인이면 관세는 0이고 신고수수료 USD 1.04와 부가세만 선납한다. 회사 발송인이거나 100달러를 넘으면 품목 세율을 적용한다. 상품견본은 상품과 같은 세율이다.
- 발송인 이름(`sender`)은 영문 35자 이하다. 화면의 `틸리언`은 `Tillion`, `스프링풀필먼트`는 `Spring Fulfillment`로 바꿔 접수한다. 그 외 한글 이름은 접수 전에 거절한다.
- 수취인 이름, 주소, 제품명, 품목, 메모에 우체국 EUC-KR로 못 넣는 글자가 있으면 접수 전에 영문으로 바꾼다. `ü`는 `ue`다. 한자는 도착국 발음으로 읽는다. 일본은 `東京都 → Tokyouto`, `渋谷区 → Shibuyaku`다. 중국·대만·싱가포르는 북경어 `北京市 → Bei Jing Shi`다. 홍콩·마카오는 광동어 `香港 → Hoeng Gong`이다. 그 외 국가의 한자·태국어·아랍어는 글자 자체의 로마자를 쓴다. 한글은 그대로 둔다. 이모지처럼 영문으로 못 만드는 글자만 해당 입력칸을 빨갛게 하고 우체국 호출 전에 막는다. 이메일은 바꾸지 않고 영문 이메일로 고치라고 안내한다.
- 발송인 전화·휴대전화는 4칸이다. 첫 칸은 국가번호 `82`, 나머지는 국내번호에서 앞 `0`을 뺀 값이다. 예: `010-1234-4567` → `82` / `10` / `1234` / `4567`.
- 수취인 전화도 4칸(`receivetelno1`~`4`)과 전체번호(`receivetelno`)를 같이 보낸다. 첫 칸은 도착국 국가번호이고, 전체번호는 `+` 없이 `010-1234-1234`처럼 하이픈이 있는 국내번호다.
- 서류(`em_ee=ee`)는 가로·세로·높이를 보내지 않는다. HS는 `49`로 시작하는 10자리다. 화면의 `490199`는 `4901999000`으로 보내고, 49가 아닌 서류 HS도 같은 세번으로 바꾼다.
- 화물 HS도 우체국 상품 검색에 있는 10자리만 보낸다. 6자리는 `backend/app/services/ems/epost_hs10.json`의 세번으로 바꾸고, 그 목록에 있는 10자리는 그대로 둔다. 없는 6자리로 `ERR-223`이 나지 않게 하려는 변환이다.
- 자주 쓰는 품목은 우체국 상품명과 같은 세번을 쓴다. 김치 `2005991000`, 이온음료·주스 `2202992000`, 샴푸 `3305100000`, 아우터(합성섬유 코트) `6201401010`, 스마트폰 `8517130000`, 스마트워치 `8517621010`, 아날로그 손목시계 `9102119010`, 장난감 `9503003919`, 공예 `9602009090`, 악기(기타) `9202901000`. 예전 6자리(`200980`, `711719` 등)도 같은 10자리로 바꾼다.
- 상의는 티셔츠 `6109109000`, 속옷·양말은 브래지어 `6212109000`이다. 우체국 목록에 전혀 없는 코드는 앞자리가 가장 긴 세번으로, 그것도 없으면 `3926909000`으로 보낸다. 없는 코드 오류는 피하지만 품목과 다를 수 있다.

### 구글 주소 · 주소록 · HS코드

- Places Autocomplete: 상세주소 입력 시 국가 제한 검색, 주/시/우편번호 자동 채움. 중국·홍콩·대만·태국도 검색된다
- Address Validation: 지원 국가에서 검증하면 공식 주소와 영문 주소(`englishLatinAddress`)를 같이 받아 주소칸에는 영문을 넣는다. 홍콩·대만·태국은 검증 목록에 없고, 검색으로 채워진 글자는 접수 직전에 영문으로 바꾼다
- 중국 접수: 국가를 중국으로 고르면 사용 방법 팝업이 뜬다. 상세주소·시/구·성·우편번호 6자리를 넣고 **중국 주소 검증**을 누른다. 한자로 넣어도 된다. 건물이 찾아지면 지도의 영문 주소로 바꿀지 물어보고, 추천 주소를 쓰면 그 영문으로 접수한다. 지도가 시/구만 주면 건물 번호는 확인되지 않고, 우편번호와 성이 맞으면 접수는 된다. 우편번호와 성이 다르면 접수가 막힌다. 접수 자체는 우편번호 6자리와 성/직할시가 같은지, 시/구가 있는지만 막는다
- 주소록: 직원별 수취인 저장/기본주소/접수와 함께 저장 (`overseas_saved_addresses`), 화면 `/overseas-recipients`
- 발송인: 이름·주소·전화 수정 후 목록 저장 (`overseas_saved_senders`), 화면 `/overseas-senders`
- HS 검색: 접수 화면에서 한글·영문·HS 6자리 검색. 저장 품목 + 창고 카탈로그 + WCO HS 6자리 목록(`hs6.json`, 약 5,600건)을 API로 합쳐 보여 준다. 고른 품목은 저장해 재사용 (`overseas_saved_hs_codes`). 화면 값은 6자리일 수 있고, 우체국 접수 값은 위의 10자리다.

프론트 키 `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY` 는 Vercel에만 넣고 git에 커밋하지 않는다. Google Cloud 키 제한에 `tillion.io.kr` 과 로컬 개발 origin을 허용해야 화면 검색이 된다.

### API

| 메서드 | 경로 | 동작 |
|---|---|---|
| `GET` | `/overseas-shipping/meta` | 실접수 가능 여부, 발송인 기본값, 배송방법, HS 카탈로그 |
| `GET` | `/overseas-shipping/nations` | 배송방법별 발송 국가 (우체국 API, `premiumcd`) |
| `GET` | `/overseas-shipping/quote` | 우체국 예상요금 + 미국/영국 DDP (후납 참고, 결제 아님) |
| `GET` | `/overseas-shipping/item-categories` | HS/품목 검색 (저장 + 카탈로그 + HS 6자리 목록) |
| `GET/POST/PUT/DELETE` | `/overseas-shipping/saved-addresses` | 해외 수취인 목록 |
| `GET/POST/PUT/DELETE` | `/overseas-shipping/saved-senders` | 발송인 목록 |
| `GET/POST/PUT/DELETE` | `/overseas-shipping/saved-hs` | 저장 HS코드 목록 |
| `POST` | `/overseas-shipping/import-excel` | 주문 엑셀을 접수 1건 입력값으로 변환. 없는 항목은 비움 |
| `POST` | `/overseas-shipping/validate-china-address` | 중국 우편번호·성 검사와 지도 건물 위치. 건물이 보이면 영문 주소를 제안한다 |
| `POST` | `/overseas-shipping/preview` | 확인용 미리보기 (미기록) |
| `GET` | `/overseas-shipping` | 접수 목록. 각 건에 요금, DDP, 합계(`spent_total`) |
| `GET` | `/overseas-shipping/{id}` | 접수 1건 상세. 제품명·HS 품목·수취인·박스·지출을 입력값 그대로 돌려준다 |
| `POST` | `/overseas-shipping` | 확인 후 접수 |
| `GET` | `/overseas-shipping/{id}/label` | 출력서류. JSON, `format=pdf` 는 방식별 우체국 A4, `format=html` 은 미리보기 HTML |
| `POST` | `/overseas-shipping/{id}/cancel` | 확인 후 취소 |
| `DELETE` | `/overseas-shipping/{id}` | 관리자만 목록에서 삭제. 실접수는 우체국 취소 후 삭제 |

우체국 `eship.epost.go.kr` 계약 OpenAPI에는 라벨 PDF를 내려주는 엔드포인트가 없다. 접수한 등기번호·발송인·수취인·인보이스를 저장해 두고, 배송방법마다 다른 우체국 A4 양식에 그 값만 올려 인쇄한다. EMS는 주소기표지 1장과 세관신고서 2장(CN23)이다. EMS 프리미엄은 프리미엄 양식 2장(CN23)이다. K-Packet은 주소와 CN22가 한 장이다. 로고와 안내 문구는 양식 PDF를 그대로 쓰고, 등기번호·주소·품목·중량·요금은 답안지에서 잰 칸에 넣는다. 겹친 선과 회색 선은 EMS와 같이 0.75pt 한 가지 굵기로 다시 그린다. K-Packet의 POST Exprès 로고는 표 선 위에 올린다. 트랙킹 바코드는 Scan과 No Signature 사이 답안지 폭을 채우고, 양식에 남아 있던 막대 한 줄이 등기번호와 겹치지 않게 지운다. 화면은 `/overseas-print/{id}` 이다. 접수 직후의 **출력서류 인쇄**와 접수목록 각 행의 **출력서류**가 같은 페이지를 연다. 취소된 건도 출력서류 버튼은 남고, 서류 위에 취소된 접수라고 표시한다.

### 환경변수

Railway (git에 넣지 않음):

| 환경변수 | 용도 |
|---|---|
| `EMS_API_KEY` | EMS OpenAPI 인증키 |
| `EMS_SECURITY_KEY` | EMS 보안키 (SEED128) |
| `EMS_CUSTOMER_NO` | 고객번호 |
| `EMS_APPROVAL_NO` | EMS·프리미엄 계약승인번호 (`premiumcd` 31/32) |
| `EMS_KPACKET_APPROVAL_NO` | K-Packet 계약승인번호 (`premiumcd` 14) |
| `EMS_SENDER_NAME` | 화면 기본 발송인. 우체국에는 영문 35자로 전달 |
| `EMS_USD_KRW_RATE` | DDP 환산 환율. 없으면 1400 |
| `EPOST_RELAY_URL` / `EPOST_RELAY_SECRET` | Seoul ICN 중계 (`eship.epost.go.kr`) |

Vercel:

| 환경변수 | 용도 |
|---|---|
| `NEXT_PUBLIC_GOOGLE_MAPS_API_KEY` | Places + Address Validation (브라우저 공개키) |

### 테스트

```bash
python -m pytest tests/test_overseas_shipping.py tests/test_overseas_intake_flow.py tests/test_overseas_order_excel.py tests/test_google_places.py tests/test_epost_hs_codes.py -v
```

화면 접수 순서 전체 플로우, 확인 전 쓰기 거부, 발송인 영문 변환, 휴대전화 4칸, 서류 HS·박스 생략, 주소록, HS 완성, 우체국 10자리 HS 변환, 출력서류 재출력, 구글 주소 파싱·Address Validation, 주문 엑셀 1건 변환과 빈 항목 유지를 검증한다.

---

## 국내 출고

회수신청과 별도다. 계약은 하나이고, 박스 1개당 송장 1장이다. 우체국에는 `ship.epost.go.kr` 계약소포 `InsertOrder`를 일반·선불(`reqType` 1, `payType` 1)로 보낸다.

- 업체 등록(`/domestic-vendors`)에 공급지번호와 보내는 사람 기본값을 넣는다. 공급지번호가 없으면 접수할 수 없다. 공급지번호는 접수 화면에서 고치지 않는다.
- 출고 접수(`/domestic-shipping`)에서 업체를 고르면 저장된 보내는 사람이 채워지고, 그 칸은 고칠 수 있다. 고친 값은 송장에만 찍히고, 우체국에는 그 업체에 저장된 보내는 사람과 공급지번호가 간다. 나중에 업체 정보를 고쳐도 이미 접수한 송장은 바뀌지 않는다.
- 같은 받는 사람에게 같은 날 박스를 더 보내는 것은 막지 않는다. 약 20초 안의 같은 클릭만 한 건으로 묶는다.
- 상품명은 우체국 `goodsNm`으로 가고, 상품수량은 각 접수의 `qty`와 송장 `수량`에 들어간다. 송장 갯수만큼 접수를 따로 하며, 장마다 등기번호가 하나씩 나온다. 여러 장이면 `/domestic-print/batch`에서 한 PDF로 뽑는다.
- 박스 기본값은 극소(`MICRO`)다. 화면을 열면 소형이 아니라 극소가 선택되고, 크기를 비워 접수해도 서버는 극소를 쓴다.
- 받는 사람 주소 저장은 회수신청 주소록과 따로다. 출고 접수는 `/domestic-shipping/saved-recipients` 만 읽고, 관리는 `/domestic-saved-recipients` 다. 회수신청은 기존 `/kpost-pickup/saved-recipients` 와 `/saved-recipients` 를 그대로 쓴다.
- 서버가 켜질 때 업체명이 스프링풀필먼트인 출고 업체가 없으면 회수접수 센터 정보로 한 건 넣는다. 공급지번호 `260940699`, 주소는 대구광역시 동구 동촌로 1, 동대구우체국 2층 소포실이다. 같은 이름이 있으면 다시 넣지 않는다.
- 회수신청과 출고 접수 입력칸은 화면 가로를 끝까지 채우지 않는다. 폼은 64rem 안에 두고, 좁은 화면에서만 가로를 다시 채운다.
- 확인 전 미리보기는 기록하지 않는다. 우체국 키가 없거나 테스트 접수면 우체국을 부르지 않고 테스트 등기번호로 저장한다.
- 접수목록(`/domestic-shipping-list`)은 회수신청 목록처럼 페이지당 10, 30, 50, 100건으로 나눈다. 기본은 30건이고, 검색하면 1페이지로 돌아간다. 목록에서 송장, 접수 취소, 관리자 삭제를 한다. 송장조회는 회수신청과 같이 실접수만 우체국에 물어 배송상태를 저장한다. 일반 계약소포 `GetResInfo`(`reqType` 1)를 본 뒤 송장번호 종적조회로 보완한다. 조회 화면에 배달 이력이 없고 단계 이름만 있으면 배달완료로 저장하지 않는다. 이미 그렇게 저장된 건은 다음 송장조회에서 신청접수로 되돌린다. 실제 이력의 상태는 뒤로 가지 않는다. 테스트 접수와 취소 건은 조회하지 않는다. 실접수 취소는 계약소포 `GetResCancelCmd`다. 우체국이 거절하면 상태는 접수 그대로이고 사유를 보여 준다. 취소된 건도 송장은 남고, 종이 위에 취소된 접수라고 표시한다.
- 우체국 API는 송장 PDF를 주지 않는다. 송장은 신형 C형(111×171mm)을 가로로 둔 171×111mm 종이에, 답안지에서 잰 칸에 받는 사람·등기번호·바코드를 찍는다. 보내는 사람 칸에는 접수 화면에서 고친 값이 들어간다. 집배코드는 modo 와 같이 받는 사람 우편번호로 찾아 A1, 135, 동서울, 서울강남, 10 30 자리에 찍고, 바코드 옆 숫자는 그 우편번호의 구분코스다. 우체국이 돌려준 가상번호가 있으면 받는 사람 전화 칸과 오른쪽 번호에 찍고, 등기번호 QR을 답안지 자리에 넣는다. 가상번호가 없으면 입력한 전화를 찍는다. 화면은 `/domestic-print/{id}` 다.
- 구분코스 메모. `06236` 테헤란로 152는 집배코드 파일과 우체국 계약 API(`biz.epost.go.kr`, `target=delivArea`)가 둘 다 `courseNo` 100이다. 우체국 전산 답안지의 102는 `courseNo`, `delivAreaCd`, `prclPathSeq`에 없어서 출처를 확정하지 못했다. 배송에 문제를 주는 차이로 보지 않고 여기까지 둔다.

| 메서드 | 경로 | 동작 |
|---|---|---|
| `GET` | `/domestic-shipping/meta` | 실접수 가능 여부, 박스 규격 |
| `GET/POST/PUT/DELETE` | `/domestic-shipping/vendors` | 업체와 공급지번호 |
| `GET/POST/PUT/DELETE` | `/domestic-shipping/saved-recipients` | 출고 전용 받는 사람 주소. 회수신청 주소록과 분리 |
| `POST` | `/domestic-shipping/preview` | 확인용 미리보기 (미기록) |
| `GET` | `/domestic-shipping` | 접수 목록 |
| `GET` | `/domestic-shipping/{id}` | 상세. API로 보낸 보내는 사람과 송장에 찍을 보내는 사람을 같이 보여 준다 |
| `POST` | `/domestic-shipping` | 확인 후 접수 |
| `GET` | `/domestic-shipping/{id}/label` | 송장 1장. `format=pdf` |
| `GET` | `/domestic-shipping/labels` | 여러 장 송장. `ids=1,2`, `format=pdf` |
| `POST` | `/domestic-shipping/refresh-status` | 실접수 송장조회. 배송상태를 저장 |
| `POST` | `/domestic-shipping/{id}/cancel` | 확인 후 취소 |
| `DELETE` | `/domestic-shipping/{id}` | 관리자만 삭제. 실접수는 우체국 취소 후 삭제 |

```bash
python -m pytest tests/test_domestic_shipping.py -q
```

---

## 영수증 처리

영수증 처리(`/receipts`)에 장끼 사진을 올리면 업무봇 입고 장끼 판독과 같은 코드로 읽는다. 사진 회전·크기 정리, 프롬프트, 결과 형식은 `backend/app/api/inbound/ocr.py`의 `_normalize_image`와 `_run_ocr`이다.

- 로그인한 세션으로 확인한다. 읽은 거래처, 날짜, 주소, 사업자등록번호, 품목, 단가, 수량, 금액을 영수증에 저장한다. 10자리 사업자등록번호는 `000-00-00000`으로 맞춘다. 주소나 번호가 안 보이면 그 칸은 비워 둔다.
- 수기 장끼의 천원 단위 추정과 금액 검산은 확인 필요로 남긴다. 품목을 하나도 읽지 못하면 영수증을 만들지 않는다.
- `○○ 귀하`, `귀중`, `님`, `님께`처럼 받는 사람 호칭이 붙은 이름은 거래처로 넣지 않는다.
- 읽은 뒤 넣는 곳만 다르다. 업무봇 장끼는 입고 배치에 넣고, 영수증 처리는 영수증 목록에 넣는다.
- 업무봇 판독 결과에는 연락처, 계좌, 결제액이 없다. 그 칸은 비워 두고 화면에서 고친다.
- 목록에서 체크한 영수증만 함께 지운다. 올린 사람은 자기 영수증만 지우고, 관리자는 고른 영수증을 누구 것이든 지운다.

```bash
python -m pytest tests/test_receipt_upload_ocr.py tests/test_inbound_ocr.py -q
```

---

## 연월차

연월차 관리(`/leave`)에서 연차를 신청하면 결재자가 있어도 날짜를 바로 확정한다. 화면 버튼은 **바로 반영**이고, 저장 상태는 `approved`다. 사용 시간에 바로 포함되고, 연차 달력에는 결재중 물음표가 붙지 않는다.

- 결재라인은 기록만 남기고 단계는 `skipped`(신청 즉시 확정)다. 결재 대기와 승인 요청 알림은 만들지 않는다.
- 업무봇 연차 신청도 같다. 응답의 `auto_approved`는 참이고 `status`는 `approved`다.
- 이미 결재 대기로 들어가 있는 과거 신청은 자동으로 바꾸지 않는다. 관리자가 달력에서 확정하면 결재 단계는 `skipped`로 남긴다.

```bash
python -m pytest tests/test_leave_immediate.py -q
```

---

## 창고 하이브리드 카트피킹

개발 안내: [docs/warehouse/README.md](docs/warehouse/README.md)

이지어드민 API 연동 기준: [docs/warehouse/ezadmin-api.md](docs/warehouse/ezadmin-api.md)

- PC `/warehouse`에서 주문 엑셀·송장 PDF·긴급을 저장하고, 서버가 단건을 뺀 합포장에 로케이션 동선 순으로 마킹한다.
- **인쇄할 합포장**은 전체, 마킹 번호, 송장 PDF 차수, 업체명 중 하나로 합포장만 고른다. PDF 차수는 송장 PDF 업로드 묶음이다. **프린터 인쇄**는 고른 합포장을 마킹 번호 순으로 한 번에 출력한다. 마킹 번호는 우체국 송장 오른쪽 아래에 검정으로 찍힌다. PDF가 A4여도 남는 A4 여백이 아니라 실제 송장 영역을 기준으로 한다.
- 긴급은 이름, 연락처, 바코드, 송장번호 중 하나로 찾아 등록하고, 등록된 목록에서 삭제한다. 저장된 주문은 10건씩 페이지로 보고 실제 로케이션을 표시한다.
- 태블릿 `/warehouse/picking`은 마킹 번호 `1~30`, `31~60`이나 PDF 차수·업체명을 고른 뒤, 남은 마킹 구간을 시작·끝 번호로 채운다. 카트 번호는 고르지 않는다. 다른 업체·차수 번호는 빈칸으로 두고 빈 번호는 마킹 번호에 맞춘다. 한 카트는 최대 60장이다.
- 태블릿 상품은 로케이션 동선 순이고, 같은 위치에서는 수량이 많은 상품을 먼저 집는다. 화면은 현재·다음 위치 칩과 수량, 남은 동선을 보여 준다. 상품 1종은 바코드를 1번만 스캔한다.
- PDF 없는 합포장은 출고 준비 목록에 남고, PDF를 다시 저장하면 다음 인쇄에 포함된다. 합포장 피킹이 끝나면 `picked`가 되고, 끝나지 않은 배치를 닫으면 송장은 다시 `open`이 된다.
- PC `/warehouse/live`에서 출고·피킹·역발행 진행을 한눈에 본다. 태블릿 스캔·터치와 PC 역발행이 있을 때 바로 갱신된다.
- 피킹 작업자 계정은 `pick1`, `pick2`이고 비밀번호는 `1234`이다. 직원관리 등록 없이 로그인하면 창고 화면만 쓴다.
- 단건은 Windows PC 역발행 프로그램이 상품 스캔 후 저장된 PDF를 출력하고 이지오토에 송장번호·바코드를 넣는다. 기본 서버는 운영 백엔드다.
- 이지어드민 확장주문검색 HTML 엑셀과 Globox 등기번호 송장을 저장한다. 상품 로케이션이 비어 있으면 그 송장 전체를 저장하고, 마킹 번호는 로케이션이 있는 합포장 뒤로 민다. 단건 역발행 대기에서도 뒤로 민다.
- 엑셀에만 있거나 PDF에만 있거나 로케이션이 빈 송장은 출고 준비에서 알리고, 클릭 후 제품 바코드 스캔으로 처리한다.

```bash
python -m pytest tests/test_picking.py tests/test_picking_intake.py tests/test_picking_reverse.py tests/test_picking_api_contract.py tests/test_picking_print_scope.py tests/test_picking_live.py tests/test_picking_workers.py tests/test_picking_status.py tests/test_picking_gaps.py tests/test_picking_sample_cases.py -q
```

---

## 개발 환경

| 항목 | 값 |
|------|-----|
| 프론트엔드 | Next.js 14 (Vercel 배포) |
| 백엔드 | FastAPI (Railway 배포, Dockerfile.backend) |
| DB | SQLite (Railway Volume) |
| 백업 | 네이버 클라우드 Object Storage `tillion-backup` |
| 복원 | 관리자 메뉴 데이터 복원 `/backup` |
| 도메인 | https://tillion.io.kr |

## 운영 백업

Railway 볼륨은 재시작 뒤에도 파일을 남긴다. 볼륨이 지워지거나 파일이 깨지면 되돌릴 복사본이 필요하므로, 운영 데이터는 네이버 클라우드에 따로 둔다.

운영 위치

- DB: `/app/data/billing.db`
- 업로드: `/app/data/uploads`

백업에 넣는 것

- `billing.db` 전체. 주문, 정산, 입고, 반품, 창고 피킹, 직원·급여 기록을 포함한다
- `uploads` 전체. 창고 송장 PDF, 입고·수선 사진, 계약서 등 업로드 파일을 포함한다

백업에 넣지 않는 것

- 코드, 환경변수, Access Key
- Railway 볼륨 자체

저장 위치

- 서비스: 네이버 클라우드 Object Storage, 한국 리전
- 버킷: `tillion-backup`
- 공개: 비공개
- 암호화: NCP 관리형 키
- 경로: `daily/YYYY-MM-DD/tillion-backup-YYYYMMDD-HHMMSSffffff.zip`

zip 안의 파일

- `billing.db`
- `uploads/`
- `manifest.json`

동작

- 코드: `backend/app/services/backup.py`
- DB는 파일이 열린 채로 복사하지 않고 SQLite 백업으로 복사한다
- 백업은 하루 한 번이다. 새 데이터가 저장될 때마다 클라우드 백업을 다시 올리지는 않는다
- 한국 시간 3시 이후, 그날 백업이 없으면 한 번 올린다
- 서버가 3시에 꺼져 있었으면 이후 첫 확인 때 올린다
- 같은 날 이미 올라간 백업이 있으면 다시 올리지 않는다
- 새 테이블, 새 칼럼, 엑셀 헤더가 늘어나도 다음 백업에 같이 들어간다. `billing.db`와 `uploads`를 통째로 담기 때문이다
- 30일이 지난 `daily/` 백업은 지운다
- 키가 없으면 백업을 건너뛴다
- 업로드가 실패하면 15분 뒤에 다시 시도한다
- 배포나 재시작으로 남은 잠금 파일은 이전 서버 것이면 무시하고 다시 백업한다
- 네이버 클라우드는 최신 boto3 기본 체크섬을 받지 않으므로, 업로드 때 그 체크섬을 끈다

키는 Railway 백엔드 서비스 `my-streamlit-app-2`의 Variables에만 넣는다. GitHub, Vercel, 채팅에 넣지 않는다.

| 환경변수 | 용도 |
|---|---|
| `NCLOUD_ACCESS_KEY` | 백업 전용 서브 계정 Access Key |
| `NCLOUD_SECRET_KEY` | 백업 전용 서브 계정 Secret Key |
| `NCLOUD_BACKUP_BUCKET` | 기본값 `tillion-backup` |

복구

복원은 자동이 아니다. 장애가 나면 서버가 알아서 덮어쓰지 않는다. 관리자만 [데이터 복원](https://tillion.io.kr/backup)에서 날짜를 고르고 확인한 뒤 되돌린다.

화면: `/backup`  
코드: `frontend/src/app/backup/page.tsx`, `backend/app/api/backup.py`

1. 관리자로 로그인해 데이터 복원을 연다.
2. 되돌릴 백업을 고른다.
3. 이후 데이터가 사라진다는 안내를 확인하고 `복원`을 입력한다.
4. 서버가 저장을 잠시 멈춘 뒤 현재 상태를 한 번 더 백업한다.
5. 고른 zip의 `billing.db`와 `uploads`로 바꾸고, 남아 있는 `billing.db-wal`과 `billing.db-shm`을 지운다.
6. 복원 중에는 저장과 업로드가 멈춘다. 백업 파일이 커서 몇 분 걸릴 수 있다.
7. 끝나면 다시 로그인하고 주문, 송장 PDF가 보이는지 확인한다.

되돌리면 고른 백업 시점으로 돌아간다. 그 이후에 입력한 주문, 피킹, 사진, 정산은 그 백업에 없다. 한 테이블만 골라 되돌리는 기능은 없다.

| 메서드 | 경로 | 동작 |
|---|---|---|
| `GET` | `/backup/list` | 관리자만 날짜별 백업 목록을 본다 |
| `GET` | `/backup/status` | 관리자만 백업 설정과 복원 진행 여부를 본다 |
| `POST` | `/backup/restore` | 관리자가 `key`, `confirm`, `confirm_text=복원`을 보내야 복원한다 |

콘솔에서 zip을 받아 직접 바꿔야 하면 서버를 멈춘 뒤 `/app/data/billing.db`와 `/app/data/uploads`를 교체하고, 남아 있는 `billing.db-wal`과 `billing.db-shm`을 지운다.

```bash
python -m pytest tests/test_backup.py tests/test_backup_restore.py -q
```

## 로컬 개발

```bash
# 백엔드
cd backend && uvicorn app.main:app --reload --port 8000

# 프론트엔드 (개발 서버만 — 빌드 아님)
cd frontend && npm run dev
```

---

## 반품정보

데이터 업로드가 아니라 **반품정보 조회**에서 재입고 대기 엑셀을 올린다. 업로드 칸은 기본으로 접혀 있고, 업로드와 등록일 기준 기간 삭제는 관리자만 본다. 올린 파일은 배송통계와 같이 개인정보 보호를 위해 디스크에서 지우고, 행은 `return_info`에 엑셀 헤더 그대로 남긴다. 배송통계 조회는 공급처·상품명·수량·금액만 보여주는 기존 방식을 유지한다.

헤더는 상태, 등록일, 등록자, 입고일, 관리번호, 발주일, 판매처, 주문번호, 수령자, 상품명, 바코드, 옵션, 수량, 불량, CS이력, 반품메모, 공급처다.

- 기간 삭제는 등록일 기준이다. 등록일이 없는 행은 저장하지 않는다.
- 같은 행의 모든 칸이 같으면 다시 올려도 건너뛴다. 걸러낸 건수는 업로드 결과에 알려 준다. 상태나 메모처럼 한 칸이라도 다르면 새 행으로 넣는다.
- 반품메모는 `아무개 입고`, `아무개 불량`처럼 그대로 저장한다.

조회 메뉴 **반품정보 조회**(`/return-info`)는 마케팅 대카테고리 아래, 접히는 메뉴 밖의 단독 항목이다. 로그인한 사용자는 누구나 연다.

- 전체 검색은 모든 칸에서 글자가 포함된 값을 찾는다. `아무개`는 `아무개입고`, `아무개반송`, `아무개1`도 찾는다. 헤더 필터와 함께 쓰면 둘 다 맞는 행만 남는다.
- 날짜와 조건 필터는 아코디언으로 접혀 있다. 날짜와 짧은 글자 칸은 좁게 두고, 판매처와 공급처는 아래 칩을 누르면 칸에 값이 쌓인다. 상품명은 글자로 찾는다. CS이력은 목록과 엑셀에 남고 조건 필터에는 없다.
- 등록일·입고일·발주일은 시작일과 종료일이고, 나머지 글자 칸은 포함 검색이다. 등록일은 화면을 열거나 초기화하면 한국시간 당일로 잡힌다.
- 목록은 등록일, 관리번호, 판매처, 상품명, 수량, 불량, 수정사항메모, 공급처를 화면 너비 안에 보여 준다. 관리번호, 작업, 수량, 불량은 좁게 둔다. 주문번호, 바코드, CS이력 등 나머지는 수정에서 본다. 20건, 50건, 100건으로 페이지를 나눈다.
- 엑셀 다운로드는 화면에 보이는 페이지가 아니라, 현재 필터의 전체 행을 원본 헤더 순서로 받는다.
- 보고서 다운로드는 같은 필터로 반품 보고서를 만든다. 제목은 D열까지 넓고, 한 줄을 띄운 뒤 공급처·작성일·등록자가 나온다. 공급처는 걸러진 행에 들어 있는 이름이다. 저장 이름은 공급처명과 당일 날짜다. 표는 번호부터 등록일, 등록자, 관리번호, 주문번호, 판매처, 수령자, 상품명, 옵션, 바코드, 수량, 불량, CS이력, 반품메모 순이다.

| 메서드 | 경로 | 동작 |
|---|---|---|
| `GET` | `/return-info` | 전체 검색 `q`, 헤더 필터, 페이지 조회. `page`, `page_size` |
| `GET` | `/return-info/options` | 판매처·상품명·공급처에 올라간 값 목록 |
| `GET` | `/return-info/export` | 같은 필터의 전체 행 엑셀 |
| `GET` | `/return-info/report` | 같은 필터의 반품 보고서 엑셀 |

```bash
python -m pytest tests/test_return_info_upload.py tests/test_return_info_query.py -q
```

---

## 인보이스 계산

인보이스 계산(`/invoice`)은 단일 계산과 일괄 계산 모두, 시작 전에 업체 매핑 관리와 같은 미매칭 별칭을 확인한다. 남은 값이 있으면 `매핑값이 남아있습니다. 계속진행하시겠습니까?`를 묻고, 파일 종류와 건수를 함께 보여 준다. 취소하면 계산하지 않는다. 미매칭이 없으면 묻지 않고 계산한다.

매핑은 다음 달에 지워지지 않는다. 저장 단위는 업체가 아니라 파일 종류별 원문 문자열이다. 입고전표, 배송통계, 우체국접수, 우체국반품, 작업일지는 서로 다른 별칭이다. 공백과 유니코드 정규화만 같게 보고, `(주)`나 지점처럼 글자가 다르면 새 미매칭으로 남는다.

---

## 변경 이력

### 2026-12-30
- **feat(backup): 운영 DB와 업로드 파일을 네이버 클라우드에 매일 백업한다**
  - SQLite 백업으로 `billing.db`를 복사하고 `uploads`와 함께 zip으로 올린다
  - 버킷은 `tillion-backup`이고, 키는 Railway 환경변수에만 둔다
- **docs: 운영 백업 대상, 저장 위치, 복구 순서를 README에 적는다**
  - DB와 업로드 파일을 같이 보관하고, 30일이 지난 백업은 지운다
- **fix(backup): 네이버 클라우드 업로드가 AccessDenied로 실패하지 않게 한다**
  - boto3 기본 체크섬을 끄고, 실패하면 15분 뒤에 다시 시도한다
- **feat(backup): 관리자가 확인한 뒤에만 날짜별 백업으로 되돌린다**
  - 복원 직전에 현재 상태를 다시 백업하고, 복원 중에는 저장을 막는다
- **docs: 백업 주기, 새 칼럼 대응, 관리자 복원 절차를 README에 적는다**
  - 백업은 하루 한 번이고, 복원은 `/backup`에서 확인한 뒤에만 실행한다
- **docs(warehouse): 이지어드민 API 연동 기준을 문서로 남긴다**
  - 주문·상품·재고·로케이션은 받아 저장하고, 송장 이미지 조회는 쓰지 않는다
  - 국내출고 송장은 주문정보와 우체국 집배코드로 자체 출력한다
  - 자체 출력이 준비되기 전에는 엑셀·PDF 업로드를 유지한다

### 2026-12-29
- **feat(warehouse): 태블릿에 로케이션·수량 동선 GUI를 보여 준다**
  - 상품은 로케이션 순이고, 같은 위치에서는 수량이 많은 상품을 먼저 집는다
  - 현재·다음 위치 칩, 수량, 남은 동선을 표시하고 바뀌는 칸을 강조한다
  - 검증: pytest 38건, Playwright 16건, 격리 시뮬레이션에서 같은 위치 대량 우선·로케이션 순·빈 로케이션 맨 뒤를 확인
- **test(warehouse): 동선 GUI와 피킹 순서를 다시 검증한다**
  - 샘플 엑셀·PDF 합포장 1건을 끝까지 피킹했다
  - 태블릿 Mock에서 위치 칩, 수량, 다음 동선이 상품마다 바뀌는 것을 확인했다

### 2026-12-28
- **feat(warehouse): 마킹 번호를 우체국 송장 오른쪽 아래에 검정으로 찍는다**
  - PDF가 A4여도 실제 송장 영역의 오른쪽 아래에 찍는다
  - 흑백 감열 출력에 맞춰 검정 숫자를 쓴다
  - 검증: `tests/test_picking.py`
- **feat(warehouse): 출고 준비 화면을 작업 순서로 정리한다**
  - 업로드·인쇄를 위에 두고, 긴급 검색창은 짧게 둔다
- **feat(warehouse): 긴급 주문을 한 검색창으로 찾는다**
  - 이름, 연락처, 바코드, 송장번호 중 무엇을 넣어도 미처리 주문을 찾는다
  - 검증: `tests/test_picking_intake.py`
- **feat(warehouse): 긴급 목록·주문 페이지와 작업 화면 정리**
  - 인쇄할 합포장에서 전체, 마킹 번호, PDF 차수, 업체명을 고른다. PDF 차수는 업로드 묶음이다
  - 긴급 등록은 목록에서 추가·삭제하고, 저장된 주문은 페이지로 나눈다
  - 확인 필요 송장을 누르면 바코드 칸에 포커스가 가고, 태블릿 시작·끝 번호는 직접 입력한다
  - 검증: `tests/test_picking_intake.py`
- **test(warehouse): 샘플로 마킹 구간과 빈 로케이션 후순위를 검증**
  - 합포장 35장을 `1~30`, `31~35`로 나누고, 로케이션이 빈 합포장은 마지막 번호가 된다
  - 31~35 구간은 카트 번호 없이 시작한다
  - 검증: `tests/test_picking_sample_cases.py`
- **feat(warehouse): 마킹 번호 구간으로 출력·피킹**
  - 카트 번호는 고르지 않는다. 마킹 번호는 `1~30`, `31~60`처럼 30장 단위로 고른다
  - 목록, PDF 차수, 업체명은 마킹 번호 순으로 정렬된다
  - 검증: `tests/test_picking.py`, `tests/test_picking_print_scope.py`
- **feat(warehouse): 샘플 엑셀·PDF와 확인 필요 송장 처리**
  - 이지어드민 HTML 엑셀과 Globox `등기번호` 송장을 저장한다
  - 로케이션이 빈 송장은 저장하고 출력·역발행 순서를 뒤로 민다
  - 엑셀에만 있거나 PDF에만 있거나 로케이션이 빈 송장은 알림에 남기고, 제품 바코드 스캔으로 기록한다. PDF가 있으면 해당 송장을 출력한다
  - 검증: `tests/test_picking_gaps.py`, `tests/test_picking_sample_cases.py`, `tests/test_picking_intake.py`
- **feat(warehouse): 태블릿 시작 구간과 합포장 상태**
  - 태블릿은 남은 마킹 구간을 시작·끝 번호로 채운다. 업체·차수가 섞인 번호는 건너뛰고 빈칸으로 둔다
  - PDF 없는 합포장은 출고 준비 목록에 남고, 피킹이 끝나면 합포장은 `picked`가 된다
  - 끝나지 않은 배치를 닫으면 송장은 다시 `open`이 된다
  - 검증: `tests/test_picking_status.py`, `tests/test_picking_print_scope.py`
- **feat(warehouse): 피킹 작업자 계정 pick1·pick2**
  - 비밀번호 `1234`로 로그인하고, 첫 로그인 비밀번호 변경과 근로계약 작성을 건너뛴다
  - 로그인 후 태블릿 피킹으로 들어가며 창고 메뉴만 보인다
  - 검증: `tests/test_picking_workers.py`

### 2026-12-24
- **feat(warehouse): 출고·피킹 진행 현황**
  - PC `/warehouse/live`에서 합포장·단건·태블릿 피킹·역발행 진행을 한눈에 본다
  - 태블릿 스캔·터치와 PC 역발행이 있을 때 화면이 바로 갱신된다
  - 검증: `tests/test_picking_live.py`
- **feat(warehouse): 합포장 일괄 출력과 차수·업체별 피킹**
  - PC 프린터 인쇄는 시작·끝 번호 없이 PDF 차수나 업체명으로 합포장을 마킹 번호 순으로 한 번에 출력한다
  - 태블릿은 PDF 차수나 업체명을 고른 뒤 출력된 시작·끝 번호로 빈을 배정한다
  - 단건 역발행 PC 프로그램의 기본 서버는 운영 백엔드다
  - 검증: `tests/test_picking_print_scope.py`
- **feat(warehouse): 합포장 마킹 인쇄와 단건 역발행, 카트 빈 60장**
  - 서버가 합포장에 마킹하고, PC 프린터 인쇄는 단건을 제외한다
  - 태블릿은 출력된 시작·끝 번호로 빈을 배정한다. 한 카트 한도는 60장이다
  - 단건은 PC 설치형 역발행 프로그램이 스캔 후 PDF 출력과 이지오토 입력을 한다
  - 검증: `tests/test_picking.py`, `tests/test_picking_intake.py`, `tests/test_picking_reverse.py`

### 2026-12-17
- **fix(inbound): 받는 사람 이름은 도매처로 저장하지 않는다**
  - 판매처의 인쇄된 상호만 도매처로 둔다. `○○ 귀하`, `귀중`, `님`, `님께`는 판독 결과에서 빼며, 귀하를 지운 이름이 이번 화주사와 같으면 도매처를 비운다
  - 화주사와 다른 판매처 이름은 그대로 둔다. 영수증 처리도 같은 판독을 쓰므로 받는 사람 호칭은 거래처가 되지 않는다
  - 검증: `tests/test_inbound_ocr.py`, `tests/test_receipt_upload_ocr.py`
- **fix(inbound): 봇 수집 제품사진을 작업 링크 하단으로 옮긴다**
  - 수량, 품목 카드, 입고 확인 완료 다음에 둔다. 품목 카드 안에서 사진을 고르는 기능은 그대로다
  - 검증: `frontend/e2e/inbound.spec.ts`

### 2026-11-13
- **fix(return-info): 목록의 관리번호, 작업, 수량, 불량 칸을 좁힌다**
  - 짧은 칸이 비우던 너비는 상품명과 수정사항메모에 넘긴다
  - 목록은 화면 너비 안에 두고, 등록일 시작·종료는 열 때와 초기화할 때 당일이다

### 2026-11-12
- **feat(invoice): 미매칭 매핑이 있으면 계산 전에 확인한다**
  - 단일·일괄 계산 모두 업체 매핑 관리의 미매칭 별칭을 먼저 본다
  - 남아 있으면 계속 진행할지 묻고, 취소하면 계산하지 않는다

### 2026-11-04
- **feat(return-info): 반품 보고서 제목과 공급처를 맞춘다**
  - 제목은 D열까지 넓히고, 공급처·작성일·등록자는 한 줄 띄운 3행부터 둔다
  - 공급처는 검색어가 아니라 걸러진 행에 들어 있는 이름을 적는다
- **feat(return-info): 필터된 행으로 반품 보고서를 받는다**
  - 상단에 반품 보고서, 공급처, 작성일, 보고서를 받은 사람을 둔다
  - 표는 번호와 등록일부터 반품메모까지 지정한 순서로 정리한다
- **feat(return-info): 날짜와 짧은 조건 칸을 좁힌다**
  - 등록일·입고일·발주일은 날짜 크기만큼만 둔다
  - 상태, 등록자, 관리번호, 주문번호, 수령자, 수량, 불량은 짧은 칸으로 한 줄에 모은다
- **feat(return-info): 판매처와 공급처는 칩을 눌러 칸에 쌓는다**
  - 글자를 치면 아래 칩이 나오고, 누르면 그 값이 칸 안에 들어간다. 이어서 찾으면 다음 값도 쌓인다
- **feat(return-info): 판매처와 공급처를 여러 개 고르고 CS이력 필터는 뺀다**
  - 판매처와 공급처는 체크한 값을 함께 조회한다. 하나만 고르면 그 글자가 포함된 값을 찾는다
  - CS이력은 목록과 엑셀, 전체 검색에 남고 조건 필터에는 없다
- **feat(return-info): 공급처로 거르고 업로드는 접어 둔다**
  - 공급처 헤더를 저장하고, 판매처·상품명과 같이 글자로 찾아 고른다
  - 반품정보 업로드는 기본으로 접혀 있다
- **feat(return-info): 업로드를 조회 페이지로 옮기고 필터를 접는다**
  - 재입고 대기 엑셀은 데이터 업로드가 아니라 반품정보 조회에서 관리자가 올린다. 기간 삭제는 등록일이다
  - 날짜와 조건은 기본으로 접혀 있다. 판매처·상품명은 올라간 값 중 하나를 고르고, CS이력은 긴 메모로 남긴다
  - 바코드는 상품명 다음, 옵션 앞에 둔다
- **feat(upload): 반품정보를 올리고 원본 헤더로 조회한다**
  - 데이터 업로드의 작업일지 옆에 반품정보 칸을 둔다. 재입고 대기 엑셀 행은 `return_info`에 헤더 그대로 저장한다
  - 기간 삭제는 등록일이고, 같은 관리번호·상품명·옵션은 다시 올리지 않는다
  - 반품정보 조회는 마케팅 아래의 단독 메뉴이고, 로그인한 사용자는 헤더 전체로 필터하고 페이지로 보고 엑셀로 받는다
  - 배송통계를 포함한 기존 업로드는 파일을 올린 뒤 지우는 방식을 유지한다
  - 검증: `tests/test_return_info_upload.py`, `tests/test_return_info_query.py`

### 2026-10-22
- **fix(overseas-shipping): 같은 수취인이어도 내용이 다르면 접수한다**
  - 당일 중복은 배송방법, 국가, 주소, 무게, 박스, 품목이 같을 때만 막는다

### 2026-10-21
- **fix(overseas-shipping): 테스트 접수가 같은 수취인 실접수를 막지 않는다**
  - 테스트 등기번호는 우체국 접수가 아니다. 같은 전화번호·국가·배송방법이어도 실접수는 우체국으로 나간다
  - 이미 실접수된 건과 겹치면 새 내용은 보내지 않고, 접수 화면은 오류로 보여 준다
- **feat(overseas-shipping): 접수목록에 발송인 이름을 보여 준다**
  - 수취인만으로는 건을 구분하기 어려워 발송인을 수취인 앞에 둔다
  - 목록 검색에 발송인 이름이 포함된다
- **fix(overseas-shipping): 테스트 접수는 관리자만 고른다**
  - 일반 사용자 화면에는 테스트 접수 체크가 없고, 우체국 키가 있으면 실접수로 나간다
  - 일반 사용자가 `test_mode`를 보내도 서버는 실접수로 처리한다

### 2026-10-20
- **feat(receipt): 체크한 영수증을 함께 삭제한다**
  - 목록에서 고른 건만 지운다. 관리자는 다른 사람이 올린 영수증도 고르면 지울 수 있다
- **feat(receipt): 영수증에 주소와 사업자등록번호를 저장한다**
  - 장끼에 보이면 함께 저장하고, 10자리 번호는 `000-00-00000`으로 맞춘다
- **feat(receipt): 영수증 업로드가 업무봇 장끼 판독을 같이 쓴다**
  - 영수증 처리의 장끼 사진은 입고 장끼와 같은 프롬프트와 사진 정리로 읽는다
  - 품목을 읽으면 영수증에 저장하고, 읽지 못하면 빈 영수증을 만들지 않는다
- **feat(leave): 결재자가 있어도 연차 신청을 바로 확정한다**
  - 신청한 날짜는 결재중으로 남기지 않고 사용 연차로 넣는다
  - 이미 결재중인 신청은 그대로 두고, 관리자가 달력에서 확정한다
- **feat(leave): 결재자 없는 연차 신청을 바로 반영한다**
  - 결재자가 없으면 선택한 날짜를 승인 대기 없이 사용 연차로 넣는다
  - 신청 화면에서 결재자를 모두 빼도 기본 결재라인으로 되돌리지 않는다

### 2026-10-06
- **fix(shipping): 배달 이력이 없는 등기조회를 배달완료로 저장하지 않는다**
  - 우체국 화면의 STEP4 배달완료 글자만으로 완료 처리하지 않는다
  - 출고·회수 송장조회는 이미 완료로 둔 건도 다시 물어, 이력이 없으면 신청접수로 되돌린다
- **fix(overseas-shipping): DDP 청구액을 우체국·FedEx 식에 맞춘다**
  - 미국 우편은 일반세율과 수수료 부가세만 청구액에 넣고, 610910은 16.5%다. 없는 HS는 선납을 비운다
  - 회사 발송은 선물 100달러 면세를 쓰지 않는다. 환율 2%는 합계 밖 여유다
  - 프리미엄은 12.5% 하한, 정식통관 수수료, 대납수수료를 쓴다. 영국 지출은 0원이다
- **feat(domestic-shipping): 출고 목록을 회수신청처럼 페이지로 나눈다**
  - 페이지당 10, 30, 50, 100건이고 기본은 30건이다. 검색하면 1페이지로 돌아간다
- **feat(domestic-shipping): 출고 목록에서 송장조회로 배송상태를 받는다**
  - 회수신청 송장조회와 같이 실접수를 우체국에 물어 배달완료까지 저장한다
- **feat(overseas-shipping): 상품견본을 골라 우체국 EM_gubun Sample로 접수한다**
  - 화물 내용품은 상품, 선물, 상품견본이다. 출력 서류 Sample 칸을 체크한다
  - 상품견본 관세는 상품과 같다. 미국 우편 선물 100달러 면세는 선물에만 적용한다
- **fix(overseas-shipping): 미국 DDP를 품목 세율과 2,500달러 선납 한도로 맞춘다**
  - 610910은 13%, 표에 있는 HS는 미국 기본세율, 없는 코드는 10%다. 원화 환산 2%는 둔다
- **feat(overseas-shipping): 상품과 선물을 골라 우체국 EM_gubun으로 접수한다**
  - 화물 접수는 상품(Merchandise) 또는 선물(Gift)을 고른다. 서류는 Document다
  - 미국 선물 100달러 이하는 관세 없이 신고수수료만 선납한다
- **feat(overseas-shipping): 미국·영국 DDP 선납 계산식을 요금 칸에 보여 준다**
  - 관세, 운송사 수수료, 버퍼, 1,000원 올림 순서로 선납 원화가 나온 이유를 적는다
- **feat(domestic-shipping): 출고 접수 박스 기본값을 극소로 둔다**
  - 상품 박스 선택 기본값은 소형이 아니라 극소(`MICRO`)다
  - 회수신청과 출고 접수 입력 폼은 64rem 너비로 둔다
- **feat(domestic-shipping): 출고 주소록을 분리하고 스프링풀필먼트 업체를 등록한다**
  - 출고 받는 사람 주소는 회수신청 저장 주소와 다른 테이블을 쓴다
  - 기동 시 스프링풀필먼트 출고 업체가 없으면 회수 센터 정보로 한 건 넣는다

### 2026-10-03
- **feat(domestic-shipping): 상품수량과 송장 장수를 접수한다**
  - 상품명은 `goodsNm`으로, 상품수량은 각 접수의 `qty`와 송장 수량에 들어간다
  - 송장 갯수만큼 등기번호를 따로 받고, 여러 장은 한 PDF로 뽑는다
- 구분코스 메모. `06236`은 집배코드 파일과 계약 API가 둘 다 100이다. 답안지 102의 출처는 확정하지 못했고, 배송 문제로 보지 않는다

### 2026-10-02
- **feat(domestic-shipping): 가상번호와 등기번호 QR을 송장에 찍는다**
  - 우체국이 돌려준 가상번호가 있으면 받는 사람 전화 칸과 오른쪽에 찍고, 없으면 입력한 전화를 찍는다
  - 등기번호 QR을 답안지 자리에 넣는다. 바코드 옆 숫자는 우편번호 구분코스다
- **feat(domestic-shipping): 국내 출고 송장을 신형 C형 칸에 맞춘다**
  - 용지는 171×111mm 이고, 등기번호·우편번호·바코드는 답안지에서 잰 자리에 찍는다
  - 집배코드는 받는 사람 우편번호로 찾아 답안지 칸에 찍는다
- **feat(domestic-shipping): 국내 출고를 업체 공급지번호로 접수한다**
  - 송장에는 화면에서 고친 보내는 사람을 찍고, 우체국에는 업체에 저장한 보내는 사람과 공급지번호를 보낸다
- **fix(overseas-shipping): 케이패킷 트랙킹 바코드를 답안지 폭으로 채운다**
  - 막대가 칸 가운데만 그려져 좌우가 비던 것을 Scan과 No Signature 사이 답안지 폭에 맞춘다
- **fix(overseas-shipping): 케이패킷 바코드 아래 남은 막대 줄을 지운다**
  - 양식 바코드 끝이 한 줄 남아 등기번호와 겹치던 것을 지우고, 막대 높이를 답안지에 맞춘다

### 2026-10-01
- **fix(overseas-shipping): 케이패킷 POST Exprès 로고를 표 선 위에 올린다**
  - 빨간 방패와 흰 Exprès 글자가 표 가로선 아래로 깔리지 않게, 선을 다시 그린 뒤 로고를 맨 위에 얹는다
- **feat(overseas-shipping): 케이패킷과 프리미엄은 각각의 우체국 양식으로 출력한다**
  - EMS는 3장(CN23), EMS 프리미엄은 2장(CN23), K-Packet은 1장(CN22)
  - 세 양식 모두 겹친 표 선을 0.75pt 한 가지로 맞춘다
  - 같은 날 같은 수취인이라도 배송방법이 다르면 접수를 막지 않는다
  - 검증: `tests/test_overseas_shipping.py`
- **feat(overseas-shipping): 우체국 A4 양식 PDF로 출력한다**
  - 로고와 고정 문구는 양식 PDF를 쓰고, 등기번호·주소·품목은 같은 칸에 넣는다
  - 겹친 선과 회색 선을 걷어 표 선을 0.75pt 한 가지로 맞춘다
  - `GET /overseas-shipping/{id}/label?format=pdf`, 화면 `/overseas-print/{id}`
- **fix(overseas-shipping): 우체국이 받는 10자리 HS만 접수한다**
  - 6자리와 목록에 없는 코드는 `epost_hs10.json`의 10자리로 바꿔 `ERR-223`을 피한다
  - 김치·샴푸·아우터·스마트폰·스마트워치·시계·장난감·공예·악기는 우체국 상품명과 같은 세번을 쓴다
  - 작업일지 검색 조건과 같은 전체 건을 엑셀로 내려받는다
  - 검증: `tests/test_epost_hs_codes.py`, `tests/test_work_log_export.py`

### 2026-09-23
- **fix(overseas-shipping): DDP 버퍼 10% 통일, 최저 금액 제거**
  - 우체국 배송비는 그대로 두고, 버퍼 10%는 미국·영국 관세·수수료·부가세 추정액에만 붙인다
  - 환율 2%는 그 달러 예상액을 원으로 바꿀 때만 적용한다. 다른 국가 배송비에는 없다
  - 15,000 / 25,000 / 10,000원 바닥값은 쓰지 않고, 1,000원 단위로만 올린다
  - 배송요금 칸과 접수 확인창에 버퍼 원화를 표시한다 (DDP 합계에 포함)

### 2026-09-22
- **fix(overseas-shipping): 우체국 실접수 항목을 계약 매뉴얼에 맞춘다**
  - 발송인 휴대전화를 `sendermobile1`~`4`(국가번호 82)로 보내고, 한글 발송인명은 영문 35자로 바꾼다
  - 수취인 전화는 도착국 국가번호와 하이픈 국내번호로 나눈다
  - 서류는 박스 크기를 빼고, HS `490199`는 `4901999000`으로 접수한다
  - K-Packet은 `EMS_KPACKET_APPROVAL_NO` 를 쓴다
  - 접수목록 **출력서류**로 취소 후에도 CN22를 다시 연다

### 2026-09-17
- **feat(overseas-shipping): 창고 직원 EMS/K-Packet 즉시 접수**
  - 결제 없이 미리보기 확인 후 `eship.epost.go.kr` 로 바로 접수 (Vercel ICN 릴레이)
  - 발송인 이름 건별 수정, 해외 주소록 저장/기본주소, 품목·HS코드 검색 완성
  - 구글 Places 자동완성 + Address Validation 추천 주소
  - 확인 전 미기록, 당일 중복 가드, 테스트 접수(`EG`/`FX`/`LK`)
  - 검증: `tests/test_overseas_shipping.py`, `tests/test_overseas_intake_flow.py`, `tests/test_google_places.py`

### 2026-09-11 (5차)
- **fix(inbound): inbox 사진 연결 오류 + 아코디언 기본 열림**
  - `linkInboxPhotoToItem` — `Content-Type: application/json` 누락으로 Pydantic 422 에러 발생 수정
    - `fetchApi` 스프레드 순서 버그: `...options`가 기본 헤더를 덮어쓰는 문제 해결
  - 봇 inbox 사진 섹션 기본값 열림 (`showInboxPicker`, `showInbox`: `false → true`)
    - 링크 진입 즉시 사진 선택 영역이 보여 작업자 혼선 방지

### 2026-09-11 (4차)
- **feat(inbound): 입고완료 시 미매칭 inbox 사진 자동 삭제**
  - `am close` (입고 확인 완료, `confirming → inbound_done`) 시 자동 실행
  - 어떤 품목에도 연결되지 않은 inbox 사진(`item_id IS NULL`) 일괄 정리
  - 파일 디스크 삭제 + DB `is_deleted=1` soft-delete
  - 삭제 실패(디스크 오류 등)는 warning 로그만 남기고 마감은 정상 진행
  - close 응답에 `deleted_inbox_photos` 카운트 포함

### 2026-09-11 (3차)
- **fix(inbound-bot): 링크 전송 순서 수정 — 사진 끝 이후에만 링크 발송**
  - 장끼 OCR 완료 응답에서 작업 링크 제거 (조기 링크 제거)
  - `사진 끝` 입력 시에만 링크 발송 → 제품사진 업로드 완료 확인 후 링크 도착
  - 봇 대화 순서: 입고 → 업체명 → 장끼 → 제품사진(여러장) → `사진 끝` → **링크 수신** → 매칭 작업

### 2026-09-11 (2차)
- **fix(inbound): 봇 inbox 사진 중복 매칭 방지 강화**
  - 다른 품목에 이미 연결된 사진(`linkedToOther`) 클릭 완전 차단
  - `onClick` 조건에 `!linkedToOther` 추가
  - `cursor` 스타일: `linkedToOther`일 때 `'not-allowed'`로 변경
  - `opacity`: `linkedToOther` 사진을 `0.45`로 흐리게 처리해 시각적 비활성 표시
  - 기존 "이 품목에 연결됨(초록)" · "다른 품목에 연결됨(주황)" 색상 구분은 유지

### 2026-09-11
- **feat(kpost-pickup): 관리자 회수신청 목록 삭제 기능** (`ccc94eee`)
  - `isAdmin` localStorage 키 불일치 버그 수정 (`is_admin` → `isAdmin`) — 삭제 버튼이 관리자에게도 안 보이던 문제
  - 체크박스 다중 선택 + 일괄 삭제/취소 기능 추가
    - 헤더 체크박스: 현재 페이지 전체 선택/해제
    - 선택 취소 버튼: 취소 가능한 건만 일괄 취소 (모든 사용자)
    - 선택 삭제 버튼: 삭제 가능한 건만 일괄 삭제 (관리자 전용)
  - **삭제 가능 조건**: `status=canceled` 또는 `배달완료`·`신청취소` 상태만 허용
    - 진행 중인 건(신청접수·수거준비·이동중 등)은 삭제 불가
    - 행별 삭제 버튼도 동일 조건 적용
- **feat(kpost-pickup): 회수신청 목록 수거 메모 칼럼 + 박스 규격 표시 개선** (`e1e9be72`)
  - 박스 규격: 코드(`LARGE`) 대신 폼과 동일한 표시(`대형 · 20kg · 120cm`)
  - 수거 메모 칼럼 신규 추가
- **feat(kpost-pickup): 저장된 주소지 다음 주소검색 API 동적 로드** (`82ff6a34`)
  - `saved-recipients` 페이지에서 "다음 주소 검색 API를 로드하지 못했습니다" 에러 수정
  - `return-request`와 동일하게 `<script>` 태그 동적 삽입 후 실행
- **fix(kpost-pickup): 주소지 저장 중복 시 에러 대신 기존 레코드 반환** (`69bc2e77`)
  - 동일 라벨 이미 존재 시 400 에러 대신 기존 레코드 `success=true` 반환
  - 프론트 별칭 중복 사전 차단 제거

### 2026-09-10 (3차)
- **feat(kpost-pickup): 송장 갯수만큼 InsertOrder 반복 — 박스당 송장번호 1개 발급** (`0364f399`)
  - 기존: InsertOrder 1회 호출(qty=N 전송) → 송장번호 1개
  - 변경: InsertOrder N회 반복(qty=1 고정) → 송장번호 N개
  - DB도 박스별 row 1개씩 저장 (box_quantity=1)
  - 중복 방지 로직 개선: 기존 접수 수 < 요청 수량이면 남은 개수만 추가 접수 허용 (부분 실패 재시도 가능)
  - 타임아웃: qty × 7초 동적 계산 (최소 20초)
  - 성공 메시지: 발급된 송장번호 전체 목록 표시 (`송장 A, B, C, D, E`)
  - 폼 라벨: **"박스 수량" → "송장 갯수"** (직관적 표현)
- **feat(kpost-pickup): 상태코드 Korean text 통합 + 신청취소 처리** (`b0d4a462`)
  - `treat_status` DB 컬럼: 숫자코드(`05`) → Korean text(`수거준비`) 직접 저장
  - `_STATUS_CANONICAL` / `TREAT_STATUS_ORDER` / `FINAL_TREAT_STATUSES` 모두 Korean text 기준
  - `신청취소` 종단 상태(order=10) 추가 → 수거준비에서 신청취소로 정상 전이
  - DB 마이그레이션: 앱 시작 시 기존 숫자코드 rows 일괄 Korean text 변환
  - 프론트 `TREAT_STATUS_OPTIONS` / `statusLabel()` / `canCancel()` Korean text 기준으로 통합
  - `GET /kpost-pickup/maintenance/inspect` 엔드포인트 추가 (DB 레코드 + insert_snapshot 조회)
  - 단위 테스트 11/11 PASS (`test_tracking_fix.py`)

### 2026-09-10 (2차)
- **fix(kpost-pickup): treat_status_from_tracking_text 오탐 수정** (`763db40f` → `76886603`)
  - **버그**: `service.epost.go.kr` HTML에 진행 단계 레이블로 '배달완료'가 항상 포함 → 수거준비 건도 `03`으로 오탐
  - **원인 분석**: 실제 HTML 구조 확인 — 날짜/시간이 별도 TD(`<td>2026.09.10</td><td>07:55</td>`), 이력 오름차순
  - **수정**: 3단계 파싱으로 변경
    1. 날짜 TD 패턴(`^\d{4}.\d{2}.\d{2}$`) 포함 이력 `<tr>` 역순 탐색 → 최신 상태 추출
    2. 전체 `<td>` 역순 검색 (배달완료 제외)
    3. 텍스트 fallback
  - **신규 상태**: `배차신청`(수거 차량 배정) → `05(수거준비)` 매핑 추가
  - **단위 테스트**: 8/8 PASS (`test_tracking_fix.py`)
- **feat(kpost-pickup): 수거 전 단계 세분화 — 접수확인(08)·배차신청(09) 추가** (`33439ed7`)
  - 총 10단계: `00→04→08→05→09→01→02→06→07→03`
  - `접수확인(08)`: 연노랑 칩 / `배차신청(09)`: 진주황 칩
  - `treat_status_from_tracking_text`: 접수확인→08, 수거준비→05, 배차신청→09 각각 분리 매핑
  - `TREAT_STATUS_ORDER` 업데이트, 필터 드롭다운·관리자 드롭다운에도 반영
- **feat(kpost-pickup): 회수신청 목록 배송상태 필터 추가** (`5e8964cb`)
  - 필터 바에 **배송상태 드롭다운** 추가 (전체 / 신청접수~배달완료 / 취소)
  - 백엔드 `GET /kpost-pickup`에 `treat_status` 쿼리 파라미터 추가
  - `canceled` 값이면 `status='canceled'` 필터 처리
  - 전체목록 버튼 클릭 시 상태 필터도 초기화
- **feat(kpost-pickup): 유지보수 엔드포인트 추가** (`76886603`)
  - `POST /kpost-pickup/maintenance/reset-status?secret=<EPOST_RELAY_SECRET>`
  - 특정 송장 번호의 treat_status를 직접 수정 (잘못 변경된 상태 복구용)
- **feat: Vercel 릴레이 공개 종적조회 활성화** (`4ade0014` + Railway env)
  - `VERCEL_APP_URL=https://tillion.io.kr` Railway 환경변수 설정 완료
  - `_track_via_vercel_relay()` 활성화 → 배달완료까지 자동 추적 가능

### 2026-09-10 (1차)
- **feat(kpost-pickup): 송장조회 상태 세분화 + 배달완료까지 추적** (`d8d99c89` → `현재`)
  - 처리상태코드 8단계 추가: `신청접수(00) → 운송장출력(04) → 수거준비(05) → 수거완료(01) → 이동중(02) → 배달준비(06) → 배달중(07) → 배달완료(03)`
  - `TRACKER_STATUS_TO_TREAT` 확장: `PICKUP_PENDING→05`, `OUT_FOR_DELIVERY→07`, `ATTEMPT_FAILED→07`
  - `treat_status_from_tracking_text` 확장: 운송장출력·수거준비·이동중·배달준비·배달중 텍스트 인식
  - `_sync_pickup_like_infront`: 수거완료(01) 이후에도 `track_regi_no` 계속 호출 → 배달완료(03)까지 추적
  - DB 쿼리: 배달완료(`03`)만 LIMIT 200 제외 → 수거완료 건도 배달완료까지 지속 조회
  - StatusChip 10가지 색상 칩: 운송장출력(노랑), 수거준비(주황), 수거완료(초록), 이동중(파랑), 배달준비(보라), 배달중(핑크), 배달완료(민트), 취소(빨강)
  - 신규 테스트: `test_treat_status_from_tracking_text_granular`, `test_refresh_status_skips_only_delivered` — 15/15 통과
- **feat(kpost-pickup): 회수신청 목록 컬럼별 정렬** (`80227823`)
  - 모든 컬럼 헤더 클릭 → 오름/내림차순 전환, 활성 컬럼 ▲▼ 표시
- **fix(kpost-pickup): 송장조회 수거완료·배달완료 건 DB 단 제외** (`7a98aa1e`)
  - `treat_status NOT IN ('01','03')` 조건 추가 → LIMIT 200을 실조회 대상에만 사용
  - 취소 건은 기존 `status='requested'` 조건으로 이미 제외
  - 검증 테스트 추가 (`test_refresh_status_skips_completed_and_delivered`) — 14/14 통과
- **feat(kpost-pickup): 회수신청 목록 상태 컬럼 색상 칩 표시** (`c868604e`)
  - 신청접수(회색) / 수거중(파랑) / 수거완료(초록) / 배달완료(청록) / 취소(빨강) 칩
  - React import 누락 수정
- **feat(kpost-pickup): 회수신청 목록 페이징 추가** (`31827bc8`)
  - 페이지당 10/30/50/100건 선택, 페이지 네비게이션, 필터 조회 시 1페이지 리셋
- **feat(kpost-pickup): 관리자 송장번호 일괄 삭제 API** (`70acbd2d`)
  - `POST /kpost-pickup/bulk-delete` 엔드포인트 추가 (관리자 전용)
- **feat(kpost-pickup): 회수신청 목록 수취인·접수자 콤보박스 필터 추가** (`5dcaaa10`)
  - `GET /kpost-pickup/filter-options` 엔드포인트 추가 (접수자 전체·수취인 최근 200명 고유값 반환)
  - 수취인·접수자 입력 필드에 `<datalist>` 연결 — 드롭다운 선택 + 직접 입력 모두 가능
  - 백엔드 `GET /kpost-pickup` 에 `created_by` 쿼리 파라미터 추가 (부분 일치 LIKE 검색)
  - 회수신청 목록 필터 바 4열 그리드 (수거일 시작·종료·수취인·접수자)

### 2026-09-07
- **fix: MICRO 박스 접수 시 microYn=Y 누락 수정** (`d267a6d5`)
  - `PICKUP_BOX_SIZES` MICRO 항목에 `"micro": True` 플래그 추가
  - 누락 시 `microYn=N` 으로 전송되어 우체국이 표준 5kg(5,500원)으로 처리하던 버그 수정
- **fix: 극소(MICRO) 사이즈 기본 선택으로 변경** (`e50c5c69`)
