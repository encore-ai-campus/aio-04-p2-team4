# 삭제 사유와 소비 통계 (2026-12-14)

## 화면과 집계 기준

| 조작 | 저장 코드 | 활동 기록 | 최근 30일 소비 통계 |
| --- | --- | --- | --- |
| 냉장고 삭제: 사용 완료 | use | 사용 완료 | 포함 |
| 냉장고 삭제: 폐기 | discard | 폐기 | 제외 |
| 냉장고 삭제: 잘못 등록 | correction | 표시하지 않음 | 제외 |
| 레시피 조리 완료 | cook | 조리 완료 | 포함 |

단건 전체 삭제·부분 수량 삭제·선택 일괄 삭제 모두 사유를 선택해야 합니다.
같은 삭제창에서 요청을 재시도하면 같은 request_id를 보내며, 이미 반영된 요청을 다시 차감하지 않습니다.
다른 사유·수량·냉장고·재료로 같은 키를 재사용하면 409입니다.
잘못 등록도 수량 변경의 내부 감사 이력은 보존하지만 사용자 활동에는 넣지 않습니다.
홈 채팅의 명시적 재료 사용도 활동 종류를 use로 구분합니다. 채팅의 기존 소비 적재 경로는 유지합니다.
활동 화면의 직접 기록은 메모 용도이며 재고·소비량을 바꾸지 않습니다.

## DB 변경

적용 SQL: `database/migrations/20261214_inventory_usage_events.sql`

새 테이블 `public.ingredient_usage_events`:

- `id`: UUID 기본 키
- `fridge_id`, `actor_id`: 냉장고와 사용한 사용자
- `event_key`: 조작을 식별하는 키 (`cook:<request_id>` 또는 `fridge-remove:<request_id>`)
- `event_type`: use / cook / discard / correction
- `ingredient_name`, `amount`, `unit`: 표준 재고명·감소 수량·단위. 수량을 모르면 NULL이며 0으로 추정하지 않음
- `occurred_at`, `created_at`: 이벤트 발생 시각과 적재 시각
- `activity_id`: 관련 활동. 활동 삭제 시 NULL로 바뀌고 통계 이력은 보존
- `metadata`: 요청과 원본 사용 재료 등의 출처
- 중복 방지: `(fridge_id, actor_id, event_key, ingredient_name, unit)` 고유 제약
- 본인 최근 통계용 `(actor_id, occurred_at)` 부분 인덱스
- RLS 활성화. anon/authenticated 및 PUBLIC 직접 접근 권한 없음. 서버와 기존 인증 프로필 RPC로만 사용

기존 `fridge_ingredients` 재고 원장, `activities`, `operations` 테이블은 구조를 유지합니다.
`activities.type`에 use 값을 사용합니다. 기존 테이블은 text이며 종류 CHECK 제약이 없으므로 컬럼 변경이 필요 없습니다.
과거 채팅 사용 기록 중 source와 requestedAction이 명시적으로 일치하는 항목만 use로 정정합니다.

새 함수와 트리거:

- `aimeal_private.record_inventory_usage`: 같은 이벤트의 같은 재료·단위를 묶어 원본 이력을 저장
- `aimeal_private.capture_inventory_usage` / `public.activities.capture_inventory_usage`: 레시피 조리 완료와 사유가 명시된 냉장고 삭제 활동에서 원본 이력을 함께 적재
- 기존 `aimeal_private.profile_consumption_events` 교체: 새 이력 중 use/cook과 기존 소비 테이블을 읽음
- 기존 `public.aimeal_profile()`의 반환 형식과 기존 마이페이지 막대그래프를 유지

재고 변경, 활동 INSERT, 통계 원본 적재, 중복 요청 키 저장이 하나의 트랜잭션입니다.
활동/통계 저장 실패 시 재고도 롤백합니다. 잘못 등록은 활동 INSERT 없이 원본 이력만 저장합니다.
통계는 표시명보다 재고의 표준 재료명을 사용하고, 원래 요청 이름은 메타데이터에 보존합니다.

## 왜 활동 테이블을 직접 집계하지 않나

활동은 사용자에게 보여 주는 편집/삭제 가능한 기록입니다. 조리 1행 안에 여러 재료가 JSON으로 들어 있고, 수동 작성한 조리 메모는 실제 소비를 뜻하지 않습니다.
소비 원본을 별도로 두면 활동 삭제 후에도 정확한 수량을 보존하고, 사용/폐기 구분·중복 방지·기간별 집계를 명확히 할 수 있습니다.
별도 테이블의 이중 저장 부담은 트리거와 같은 트랜잭션으로 해결합니다. 활동 문구나 JSON을 화면 조회 때마다 파싱하지 않습니다.
기존 public.consumptions와 aimeal_private.consumption은 호환성을 위해 보존하며 새 냉장고/레시피 경로에서 이 두 곳에 중복 적재하지 않습니다.
동일 완료 ID의 구형 소비 기록은 새 이력과 함께 두 번 집계하지 않습니다.

## 과거 기록 및 통계 단위

마이그레이션 적용 당시 레시피 조리 완료 7건을 사용 이력 29행으로 보완했습니다.
같은 조리에서 같은 재료·단위를 여러 묶음 썼다면 합산하고, 사용 횟수는 이벤트당 재료별 1회입니다.
기존 조리 기록에 보존된 재료명은 그대로 사용하며, 과거 표시명의 동의어를 추측해 합치지 않습니다.
과거 단순 삭제/수량 수정은 소비·폐기 사유를 알 수 없으므로 소급 집계하지 않습니다.
소비 통계는 본인이 한 사용 완료/조리 완료 기준이며, 폐기·잘못 등록·단순 수정·수동 활동 작성은 제외합니다.
서로 다른 단위를 합산하지 않습니다. 수량 미상은 횟수만 집계하고 화면에 수량 미상으로 표시합니다.

## 코드 위치

- `modules/fridge/routes/fridge.js`: 단건/일괄 사유 선택, 부분 삭제 수량과 요청 ID 전송
- `modules/fridge/schemas.py`, `router.py`: 필수 사유·요청 ID 검증, 일괄 삭제 요청 형식
- `modules/fridge/removal.py`: 잠금·권한·재고 변경·활동·중복 요청 저장
- `modules/fridge/store.py`: 새 삭제 처리 연결, 표준 재고명 기준 조리 사용량, 활동 삭제 후 조리 재전송 방지
- `modules/activity/api.py`, `web/features/activity/*`: use 종류, 필터/색상/라벨
- `modules/home/inventory_dialogue.py`: 채팅으로 사용한 재료의 use 활동 구분
- `modules/profile/account.html`: 소비 집계 기준 안내와 수량 미상 처리. 기존 개인정보/식단 분리 수정은 보존
- `modules/fridge/index.html`, `web/index.html`: 바뀐 화면 파일 캐시 갱신

## API 변경

`POST /api/fridge/items/{item_id}/remove`:

```json
{"amount": 1, "reason": "use", "request_id": "요청별 UUID"}
```

amount가 null이면 전량 삭제합니다. reason은 use/discard/correction 중 하나입니다.

`POST /api/fridge/items/batch-delete`:

```json
{"item_ids": ["재료 UUID"], "reason": "discard", "request_id": "요청별 UUID"}
```

기존 사유 없는 DELETE API도 reason과 request_id가 들어간 본문을 요구합니다. 구형 클라이언트는 갱신해야 합니다.

## 검증

- 일반 회귀 테스트: 170 passed, 45 skipped (선택적 DB/브라우저 테스트 등)
- 새 API/DB 롤백 테스트: 10 passed. 운영 데이터 변경 없이 검증
- DB 마이그레이션 사전 검증: 원본 적재·중복 방지·활동 삭제와 분리·사유별 집계·권한·재적용 검증 후 전체 롤백
- DOM 기반 UI 검증: 사유 3개 선택·단건 부분 삭제·일괄 삭제 요청·잘못 등록의 로컬 활동 제외 검증
- 운영 적용 후: 원본 29행/조리 7건 보완 및 프로필 API의 소비 통계 반환 확인

자동 테스트에서 실제 재고·계정 데이터를 영구 추가하거나 차감하지 않습니다.
DB 테스트는 `AIMEAL_ROLLBACK_TEST_DATABASE_URL`을 명시한 경우에만 마이그레이션과 임시 재고를 같은 트랜잭션에서 검증 후 모두 롤백합니다.
