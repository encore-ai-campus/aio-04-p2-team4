# 영수증 (`receipt`)

영수증 사진(또는 직접 입력)을 사용자가 확인·수정한 뒤 확정하면 **장보기 구매 기록**과 **가계부 결제 1건**에 반영하고, 선택한 상품만 **냉장고로 넘길 목록**에 둡니다.

- 담당: 정민 (2026-12-07 사용자 결정으로 새 모듈 생성. 회의록상 영수증은 지훈님과 연동 협의 필요)
- API: `/api/receipt` · 확인 화면: `/api/receipt/page` (`?id=영수증ID`)
- `app.py`에 라우터 등록 2줄 추가 (서버 재시작 후 동작)
- 저장: 메모리 (서버 재시작 시 초기화). DB가 정해지면 `repository.py`만 교체

## 지금 되는 것 / 연결이 필요한 것

| 구분 | 상태 |
| --- | --- |
| 사진 올리기·저장·같은 사진 중복 방지 | 동작 |
| **자동 인식(OCR)** | `requirements.txt`를 설치하면 EasyOCR(무료, 로컬)로 읽음. 설치하지 않았거나 읽지 못하면 `recognition_failed`로 저장하고 직접 입력으로 계속. 가짜 인식 결과를 만들지 않음. LLM을 설정하면 읽은 글자에서 상품·식재료·수량·금액을 LLM이 찾고(`easyocr+llm`), 실패하면 규칙으로 찾음 |
| 직접 입력·데모 입력 → 확인 → 확정 | 동작 (데모는 화면에 '데모 입력'으로 표시) |
| 장보기 연결·구매 완료 수량 반영·계획 없이 구매 기록 | 동작 |
| 가계부 결제 총액 1건 | 동작 (상품별 금액은 지출로 만들지 않음) |
| 냉장고 등록 | 선택한 상품의 재고·전송 상태·등록 활동기록을 함께 저장 (`send_to_fridge()` → `fridge_activity.py`) |
| 메인 채팅·내 장보기 채팅 사진 첨부 | **채팅 화면 미연결.** 아래 '채팅 연동' 형식으로 같은 `/recognize` 호출하면 됨 |
| 재구매 추천 | 규칙 기반 동작 (`/recommendations`). 모델 없음 |

## 파일

| 파일 | 역할 |
| --- | --- |
| `router.py` | API, 확인 화면 제공(정해진 파일만) |
| `schemas.py` | 요청·응답 모델. 원문/표준명/브랜드·용량 구분, 확인 필요 표시, 냉장고 넘김 형식 |
| `service.py` | 인식 요청, 수정, 확정(중복 방지·실패 시 되돌림), 연결 해제, 냉장고 제외, 취소, 정정, 추천 |
| `keywords.py` | 상품명에서 품목 키워드를 찾아 식재료 이름(`standard_name`) 추출. 무료 사전 방식, 외부 호출 없음. 품목 추가는 `_WORDS` |
| `product_dict.py` | 상품 사전: 과자·아이스크림·라면·음료 같은 상품 이름(예: 새우깡 → 새우깡·실온, 메로나 → 메로나·냉동)과 기본 재료의 보관 방법(두부 → 냉장). 순서: 사용자가 전에 고른 값 → 상품명에 적힌 냉동·냉장 / 상품 사전 → AI → 기본 재료 사전. 무료, 외부 호출 없음 |
| `matcher.py` | 장보기 연결 후보·표준명 제안·구매처 후보 계산 (규칙 기반, 저장 안 함, 자동 확정 안 함) |
| `recognizer.py` | OCR/AI 연결 지점 (`ReceiptRecognizer` 인터페이스, 기본 EasyOCR, `RECEIPT_RECOGNIZER=none`이면 끔) |
| `llm_extractor.py` | OCR이 읽은 글자에서 상품 찾기 (LLM). 사진은 보내지 않고 전화·주소·카드 줄은 뺌. 수량은 금액÷단가로 다시 확인하고 영수증에 없는 금액은 버림 |
| `repository.py` | 영수증·사진·처리한 요청·상품명 학습 저장 |
| `static/` | 확인 화면 `receipt.html/js/css` (로고·폰트는 shopping 정적 파일 사용) |

## 데이터

**영수증**: `store_raw`(원문 구매처), `store_label`·`store_site_code`(예전 구매처 값, 2026-12-11부터 쓰지 않음 — 화면·구매 기록·가계부에 구매처를 남기지 않음), `purchased_on`, `paid_total`(**실제 결제 총액**), `items_total`(줄 금액 합, 계산값), `total_difference`(결제 총액 − 줄 합), `status`, `source`, `image_sha256`, `payment_expense_id`, `corrected_from/to`

**줄**: `kind`(product/discount/fee), `raw_name`(**원문 그대로**), `standard_name`(표준 품목명, 예 두부), `brand_product`(예 푸르밀 건강한 두부), `size_text`(예 300g), `quantity`, `unit`, `line_amount` / 장보기 `link_mode`(unset/item/none), `shopping_item_id`, `link_qty`(장보기 단위로 반영할 수량) / 냉장고 `to_fridge`, `fridge_name`, `fridge_qty`, `fridge_unit`, `fridge_category`, `fridge_storage`, `fridge_status` / `purchase_expense_id`

읽지 못한 값은 `null`이고 `needs_check`에 '확인 필요'로 나옵니다. 추측해서 채우지 않습니다.

## 흐름과 규칙

1. **인식/입력** → 초안(`draft`) 또는 인식 실패(`recognition_failed`). 아직 아무것도 저장되지 않음
2. **확인·수정**: 줄마다 ① 영수증 원문 ② 장보기 연결(후보 또는 '연결 없음') ③ 구매처·수량. 냉장고는 확정 후 별도 단계(아래 「냉장고에 넣을까요?」)
   - **자동 연결**: 식재료 이름·단위가 같고 후보가 하나일 때만 연결 (마트 구분 없음)하고, 그 외에는 '연결 없음'으로 둠. 사용자가 확정 전에 바꿀 수 있음
   - 이름·단위·구매처를 고치면 자동으로 정한 연결만 다시 계산함. 사용자가 직접 고르거나 해제한 연결은 유지
   - 단위가 다르면(예: 대파 1kg ↔ 장보기 1단) 장보기 단위로 반영할 수량 `link_qty`를 입력해야 확정 가능
   - 후보가 여러 개면(예: 컬리 우유·쿠팡 우유) 사용자가 선택
   - 구매처(마트) 칸 없음 (2026-12-11): 화면에 보이지 않고 구매 기록·가계부에도 남기지 않음. `store_raw`는 같은 영수증 중복 확인에만 씀
3. **확정** (`/confirm`, `request_id` 필수)
   - 가계부: `kind=receipt` 거래 1건 = 결제 총액
   - 상품 줄마다 구매 기록(가계부 `kind=shopping`, 금액 없음, `receipt_id`·`receipt_line_id`·`raw_name` 포함). 금액 상태는 `in_receipt`(결제 총액에 포함)라 '금액 미입력'으로 세지 않음
   - 연결한 장보기 항목은 **구매 완료 수량만** 늘어남 (기존 장보기 규칙대로 산 만큼 장바구니 기록도 줄어듦 — 장바구니 기록을 구매로 바꾸지는 않음)
   - 연결 없음: '장보기 연결 없음 · 계획 없이 구매'로 기록. 살 것 목록에 추가하지 않음
   - 확정한 표준명·브랜드·연결 품목·냉장고 값을 원문 기준으로 기억 → 다음 영수증에서 표준명·브랜드를 미리 채우고 연결 후보 맨 위에 '지난번 확정 연결'로 보여줌(연결은 여전히 사용자가 선택)
   - 중간에 실패하면 만든 기록을 모두 되돌림
4. **중복 방지**: 같은 사진 다시 올리면 같은 영수증 / 확정한 영수증을 다시 확정하면 `created:false` / 같은 사진·같은 내용(구매처·날짜·총액·상품 원문)의 다른 영수증 확정은 409

### 용어 구분 (화면·API 공통)

| 동작 | 의미 | API |
| --- | --- | --- |
| 영수증 인식 결과 수정 | 확정 전 값 고치기. 저장된 기록 없음 | `PATCH /receipts/{id}`, `PATCH /receipts/{id}/lines/{lid}` |
| 장보기 연결 해제 | 확정 후 한 줄의 연결만 끊음. 그 항목 구매 완료 수량 되돌림, 구매 기록은 '계획 없이 구매'로 남음, 가계부 그대로 | `POST /receipts/{id}/lines/{lid}/unlink` |
| 냉장고 등록 제외 | 냉장고로 넘길 목록에서만 뺌. 구매 기록·가계부 그대로 | `POST /receipts/{id}/lines/{lid}/exclude-fridge` |
| 구매 기록 취소 | 영수증 전체 취소: 상품별 구매 기록·가계부 결제 1건 취소, 장보기 수량 되돌림. 기록은 '취소됨'으로 남음 | `POST /receipts/{id}/cancel` `{"confirm": true}` |
| 정정 | 구매 기록 취소 + 같은 내용으로 새 초안 → 고쳐서 다시 확정 | `POST /receipts/{id}/correct` `{"confirm": true}` |
| 영수증 삭제 | 확정 전 초안만 (저장된 기록 없음) | `DELETE /receipts/{id}` |

**연결 ID**: 가계부 거래의 `receipt_id`/`receipt_line_id` ↔ 영수증 줄 `purchase_expense_id`, 영수증 `payment_expense_id`.
영수증으로 만든 거래는 장보기 '구매 기록 취소', 가계부 '금액 수정·거래 취소'에서 하나씩 바꿀 수 없음(409/422, '영수증 화면에서 정정·취소') → 결제 총액·구매 수량이 서로 어긋나지 않음.

## API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| GET | `/status` | 연결 확인 + 인식 엔진 이름(`unconfigured`) |
| POST | `/recognize` | 사진 인식 (아래 형식). 201 새로 만듦 / 200 같은 사진 |
| POST | `/receipts` | 직접·데모 입력 `{source: "manual"|"demo", store_raw?, purchased_on?, paid_total?, lines: [...]}` |
| GET | `/receipts` · `/receipts/{id}` | 목록 · 영수증 + 줄별 연결 후보 + 구매처 후보 + 확정 전 확인할 것(`problems`) |
| GET | `/receipts/{id}/image` | 원본 사진 |
| PATCH | `/receipts/{id}` | 날짜·결제 총액 |
| POST/PATCH/DELETE | `/receipts/{id}/lines[/{lid}]` | 줄 추가·수정·삭제 (확정 후엔 냉장고 값만 수정) |
| POST | `/receipts/{id}/confirm` | `{request_id, allow_same_contents?}` → 구매 기록·가계부·냉장고 넘김 목록 |
| POST | `/receipts/{id}/lines/{lid}/unlink` · `/exclude-fridge` | 확정 후 연결 해제 · 냉장고 제외 |
| POST | `/receipts/{id}/cancel` · `/correct` | 구매 기록 취소 · 정정 |
| POST | `/receipts/{id}/fridge` | `{line_ids}` 확정 후 체크한 상품만 냉장고로 넘김, 체크 끈 상품은 냉장고 등록 제외 (구매 기록·가계부 그대로) |
| POST | `/receipts/{id}/fridge/later` | 나중에 결정하기 (아무것도 넘기지 않음) |
| GET | `/receipts/{id}/fridge-handoff` | 냉장고로 넘길 품목 |
| GET | `/products` | 영수증으로 확인한 상품 이력 (표준 품목 → 브랜드·상품) |
| GET | `/recommendations` | 재구매 제안 |

## 채팅 연동 (메인 채팅 · 내 장보기 채팅) — 형식만 정함, 화면은 아직 안 바꿈

사진을 첨부하면 같은 API를 호출합니다.

```http
POST /api/receipt/recognize
{ "image_base64": "data:image/jpeg;base64,...", "content_type": "image/jpeg", "filename": "receipt.jpg",
  "source": "chat_main" }        # 내 장보기 채팅은 "chat_shopping"
```

응답은 `ReceiptView`: `receipt.id`, `receipt.status`(`draft` | `recognition_failed`), `receipt.needs_check`, `lines[]`, `problems[]`.
채팅은 **확정하지 않고** 확인 화면으로 안내합니다.

- 예: 「영수증을 받았어요. 확인할 것 3개가 있어요. 확인 화면에서 고친 뒤 저장해 주세요 → `/api/receipt/page?id={id}`」
- `recognition_failed`면: 「사진은 저장했지만 자동 인식이 아직 연결되지 않았어요. 확인 화면에서 직접 입력해 주세요.」
- 같은 사진이면 200과 기존 영수증 — 「이미 올린 영수증이에요」(확정된 영수증이면 `status: confirmed`)

## 식재료 이름 자동 추출

- 줄을 만들거나 원문(`raw_name`)을 고치면 식재료 이름(`standard_name`)을 채움: 전에 확정한 이름 → 품목 키워드. 원문은 바꾸지 않음
- 단어의 **끝**이 키워드와 맞을 때만 채움 (`서울우유`→우유, `우유식빵`→식빵, `새우깡`→없음). 사전에 없으면 비워 두고 사용자가 입력
- `standard_name_auto: true` = 자동으로 채웠고 아직 고치지 않음 (화면에 「자동 추출」). 사용자가 고친 이름은 다시 바꾸지 않음
- 장보기 자동 연결은 위 「흐름과 규칙」 참고. 제안 버튼(`standard_name_suggestions`)은 전에 확정한 이름 → 장보기 항목 이름 → 키워드 순

## 냉장고에 넣을까요? (확정 후 단계)

구매 기록을 확정한 **뒤에** 뜨는 시트입니다 (단계 표시: 영수증 인식 — 장보기 연결 — **냉장고 확인**). 구매 기록은 이미 저장된 상태라 여기서 무엇을 고르든 구매 기록·가계부는 바뀌지 않습니다.

- 상품마다 「영수증 상품명」(원문 × 수량) → 「냉장고에 표시할 이름」 카드(이름 / 수량 · 카테고리 · 보관), [수정], 「장보기 '두부 2모'와 연결됨」, 「냉장고에 넣기」 체크
- 미리 채우는 값 (확정 시 `_prefill_fridge`): 이름 = 전에 확정한 냉장고 이름 → 표준 품목명 → 연결한 장보기 이름 → 원문. 수량·단위 = 장보기에 연결했으면 장보기 단위(예 2모), 아니면 영수증 수량·단위. 보관 = 전에 고른 값 또는 냉장. **카테고리는 전에 같은 상품에 고른 값만** 채우고, 처음 보는 상품은 비워 둬서 사용자가 고름
- 「선택한 N개 냉장고에 넣기」 → `POST /fridge`: 체크한 상품을 넘기고(냉장고 연결 대기), 체크 끈 상품은 냉장고 등록 제외. 이름·수량·단위·카테고리·보관이 비면 아무것도 넘기지 않고 422. 이미 넘긴 상품은 다시 넘기지 않음
- 「나중에 결정하기」 → `POST /fridge/later`: 아무것도 넘기지 않음. 영수증 화면의 「냉장고에 넣을 상품 고르기」로 다시 열 수 있음
- 「닫기」: 저장 없이 닫기. 아직 고르지 않은 영수증은 다시 열면 시트가 자동으로 뜸
- 고른 냉장고 이름·카테고리는 원문 기준으로 기억해 다음 영수증에 미리 채움
- 정정 초안은 냉장고 선택을 초기화 (다시 확정한 뒤 이 단계에서 고름)

## 냉장고 연동 (지훈) — 넘길 형식

「냉장고에 넣을까요?」에서 체크한 상품만 `FridgeHandoffItem` 목록으로 만듭니다 (API로 확정 전에 `to_fridge`를 켠 상품은 확정 때 바로 넘김). 냉장고 API가 생기면 `service.send_to_fridge()`에서 전달하세요.

```json
{ "receipt_id": 3, "receipt_line_id": 7, "raw_name": "자연을 담은 저당 요거트 4입", "display_name": "요거트",
  "quantity": 4, "unit": "개", "category": "유제품", "storage": "냉장", "purchased_on": "2026-12-07",
  "store_label": "마켓컬리", "status": "pending_fridge_module" }
```

카테고리 목록: 두부류·육류·채소·밀키트·유제품·달걀·과일·수산물·양념·음료·곡류·간식·기타 (냉장고 쪽 목록이 정해지면 `schemas.FRIDGE_CATEGORIES` 교체).
장보기 구매 기록 타임라인의 카테고리 아이콘도 이 값이 기록에 들어오면 자동으로 바뀝니다.

## 추천

- 품목 단위(영수증 없어도): 최근 90일 구매 기록의 품목 → 「두부를 다시 살까요?」
- 상품 단위(영수증으로 확인한 브랜드·상품이 있을 때): 「지난번에 산 '자연을 담은 저당 요거트'를 다시 담을까요?」
- 지금 살 것에 있는 품목은 제외. 근거는 `basis: "에이밀에 기록한 구매 기준 (쇼핑몰 주문 내역 아님)"`
- 장보기에 넣는 것은 사용자가 확인했을 때만 (`POST /api/shopping/items`). 장보기 화면의 'AI 추천'과 합치는 것은 다음 단계

## 인식 엔진 붙이는 방법

`recognizer.py`에서 `ReceiptRecognizer`를 상속해 `recognize(image, content_type) -> RecognitionResult`를 구현하고 `get_recognizer()`에서 선택합니다. 읽지 못한 값은 `None`. 키는 `.env`에 두고 커밋하지 않습니다(유료 서비스는 쓰지 않는 방침 — 무료 엔진 선택 필요).

## 2026-12-11 추가
- **잘린 상품명**: AI(사진 인식·OCR 재확인)가 `full_name`을 주면 `matcher.completed_name`으로 원문을 이어 쓴 이름인지 확인 후 `brand_product`에 저장(원문 `raw_name` 유지). 화면 안내 `lines[].name_note`
- **비식재료**: AI가 먹는 것이 아니라고 하면 `kind = "non_food"` (구매 기록·장보기·냉장고 제외, `kind`를 `product`로 바꾸면 되돌림)
- **가계부 비식재료 포함/미포함**: `receipts.budget_excludes_non_food` (마이그레이션 `database/migrations/20261211_receipt_non_food_budget.sql`). 계산값 `non_food_total`·`non_food_total_estimated`·`budget_amount`. 결제 거래 금액 = `budget_amount`
- **식재료 이름(standard_name)**: 화면에서 숨기고 장보기 연결에만 사용. 비어 있어도 확정 가능. 냉장고 표시 이름 기본값 = 인식한 상품명
## 냉장고 상품명과 추천용 재료명

영수증 인식·수정·구매 확정·가계부 처리는 기존 흐름을 유지합니다. 냉장고 등록 단계에서만 이름을 분리합니다.

- `display_name`: 확인 화면의 상품명(예: 초당콩나물). 냉장고 API와 홈 재고 목록은 이 이름을 우선 표시합니다. 기존 데이터에 표시명이 없으면 재료명을 표시합니다.
- `ingredient_name`: 기존 영수증 추출 결과를 레시피 표준 사전·동의어에서 검증한 표준 이름(예: 콩나물). 레시피 추천 SQL은 변경하지 않습니다.
- 사전에 없거나 여러 표준 ID에 연결된 이름, 서로 충돌하는 후보, 기존 인식에서 의심된 재료는 자동 등록하지 않습니다. 선택한 불확실한 품목에만 ‘추천용 재료 확인’ 입력이 표시됩니다. 등록된 표준명 또는 동의어를 입력하거나 해당 품목을 선택 해제할 수 있습니다.
- `POST /receipts/{id}/fridge`의 `ingredient_names`는 줄 ID별 사용자 확인값입니다. 서버가 사전에서 다시 검증하고 표준 이름으로 저장합니다. 명시적으로 확인한 매핑만 기존 상품명 학습 JSON에 보관하며 구매 기록의 `standard_name`은 변경하지 않습니다.
- 기존 두 DB 컬럼을 사용하므로 마이그레이션과 기존 재고 일괄 변환은 없습니다. 수량·소비기한·표시 이름 수정 시 분리된 표준 이름을 유지합니다.

검증: `python -m pytest --import-mode=importlib tests/test_receipt_fridge_names.py modules/recipes/tests -q`

## 영수증 재고 등록과 활동기록 (2026-12-12)

- 공통 `send_to_fridge()`는 모든 품목을 먼저 검증한 뒤, DB 사용 시 `fridge_activity.register_receipt_inventory()`로 전달합니다. 냉장고 저장소와 같은 기존 서버 풀·재고 연결 뷰를 사용하며 로그인 사용자와 선택 냉장고 구성원 권한을 재확인합니다. 새 권한이나 테이블은 추가하지 않습니다.
- 선택한 영수증 행을 트랜잭션 잠금한 뒤, 재고 INSERT·활동기록 INSERT·영수증 줄의 전송 상태 UPDATE를 한 연결에서 커밋합니다. 중간 실패 시 모두 롤백합니다.
- 영수증 ID와 품목 ID를 기존 `activities.metadata`의 `event=receipt_fridge_registration`, `receiptId`, `receiptLineIds`로 기록합니다. 이미 전송된 품목 또는 이 메타데이터에 기록된 품목은 다시 등록하지 않습니다. 행 잠금으로 여러 서버 작업자의 동시 재시도도 직렬화합니다.
- 한 번에 새로 등록한 품목을 등록 활동 1건으로 남깁니다. 나중에 다른 품목을 추가하면 그 품목만 새 활동으로 기록합니다. 사용자가 활동을 삭제해도 전송 완료 상태가 남아 있으므로 단순 재시도로 재고를 추가하지 않습니다.
- 구매 확정 트랜잭션이 끝난 뒤 별도 냉장고 등록 단계로 연결합니다. 냉장고 단계 실패 시 구매 확정은 보존되고, 재시도 시 구매·결제를 중복 생성하지 않고 미전송 품목만 다시 시도합니다.
- 확인: 중복·동시 재시도, 일부 품목 추가, 활동 저장 실패 및 중간 재고 실패의 롤백, 다른 사용자·다른 영수증 품목 차단, 기존 이름 분리·조리 기록 회귀. 관련 테스트 35개 통과, 별도 테스트 DB·브라우저 실행 설정이 필요한 20개는 건너뛰었습니다. 유료 AI 호출은 하지 않았습니다.
- chacha의 69번 영수증 누락 등록 6종은 기존 재고와 품목을 대조해 활동 19번 1건으로 복구했습니다. 발생 시각은 2026-12-12 14:21:01 KST이며, 복구 전후 냉장고·재고 이력·영수증·영수증 줄의 해시가 동일합니다. 재고를 재등록하지 않았습니다.

검증: `python -m pytest --import-mode=importlib tests/test_receipt_fridge_activity.py tests/test_receipt_fridge_names.py tests/test_recipe_cook_activity.py tests/home_activity/test_integration.py tests/test_recipe_chat_ui.py -q`
