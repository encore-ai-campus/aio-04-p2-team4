# 내 냉장고 (`fridge`)

냉장고 식재료의 등록·수량·소비기한과 식료품별 메모를 관리합니다.

- 담당: 지훈
- API 경로: `/api/fridge`
- `router.py`: 이 기능의 API 엔드포인트를 작성합니다. 현재 `/status`는 연결 확인용입니다.
- 구현이 늘어나면 이 폴더에 `service.py`, `schemas.py`, `repository.py` 등을 추가합니다.

## Supabase 연동

프로젝트 루트에서 `python -m pip install -r requirements.txt`를 실행합니다.
`.env` 또는 환경 변수에 `DATABASE_URL`을 설정한 뒤
`python -m uvicorn app:app --host 127.0.0.1`로 실행합니다.
`DATABASE_URL`이 비어 있으면 기존 메모리 저장 방식을 사용합니다.

DB를 사용하면 마이페이지 로그인으로 사용자를 확인하고, `shared.login_scope`가
그 사용자의 냉장고를 선택합니다. 냉장고와 홈 화면은 같은 `aimeal_home.inventory` 뷰를 사용합니다.
수량과 소비기한 수정은 `PATCH /api/fridge/items/{item_id}`에서 함께 처리합니다.

# 직접 등록 중복 방지 추가 (2026-12-13)

`POST /api/fridge/items`, `/items/batch`는 선택적 `Idempotency-Key`를 지원합니다. 현재 등록 화면은 키를 보관해 응답 유실·새로고침 뒤 같은 요청으로 확인합니다. 기존 `public.operations`를 사용하며 재고·활동·작업 기록은 같은 트랜잭션입니다. DB 구조는 변경하지 않았습니다.

동작·호환성·실제 Supabase 롤백 검증은 [구현 보고서](../../docs/direct-registration-idempotency.md)를 참고하세요.

조리 후보와 서버 차감은 표준 재료 ID의 레시피 소속을 검사합니다. 기존 사용량·단위·소비기한순 차감과 중복 방지는 유지합니다. [조리 ID 검증 보고서](../../docs/cooking-ingredient-membership.md)를 참고하세요.
