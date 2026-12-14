# PR 변경 파일과 이유 (2026-12-09)

대상: `feature/jungmin` → `main`. 아래 내용은 이 브랜치와 현재 작업 파일의 변경을 설명합니다. SQL 마이그레이션은 팀 DB에 적용됐다고 `docs/merge_notice_20261209.md`에 기록되어 있으므로 PR 머지만으로 재실행하지 않습니다.

## 삭제된 파일

| 파일 | 이유 |
| --- | --- |
| `requirements-ai.txt` | OCR·음성·AI 설치 항목을 `requirements.txt` 하나로 합쳤습니다. |
| `requirements-home-activity.txt` | 홈 기능의 실행 의존성을 `requirements.txt`로 합쳤습니다. |
| `requirements-home-activity-test.txt` | 홈 기능의 테스트 의존성을 `requirements.txt`로 합쳤습니다. |

## 수정된 파일

| 파일 | 변경 이유 |
| --- | --- |
| `app.py` | 기본 주소를 홈으로 연결하고 홈 API가 계정 로그인 쿠키를 인식하게 합니다. |
| `docs/HOME_ACTIVITY_TRANSFER.md` | 설치 명령을 통합된 요구 사항 파일 기준으로 바꿉니다. |
| `docs/integration_readme.md` | DB 스키마 이동과 영수증 OCR 설치·실행 방법을 기록합니다. |
| `modules/auth/router.py` | 이메일 로그인, 인증 메일 복귀 주소, 첫 냉장고 생성을 연결합니다. |
| `modules/budget/agent.py` | 공통 AI 설정을 사용하도록 가계부 도우미를 조정합니다. |
| `modules/budget/db_repository.py` | 로그인한 냉장고 기준으로 가계부 DB를 조회·기록합니다. |
| `modules/budget/router.py` | 가계부 API와 페이지에 로그인 범위를 적용합니다. |
| `modules/budget/static/budget.css` | 통합 화면에서 가계부 표시를 조정합니다. |
| `modules/budget/static/budget.html` | 홈 이동·로그인 흐름에 맞게 화면 구조를 조정합니다. |
| `modules/budget/static/budget.js` | 로그인·화면 이동 처리를 연결합니다. |
| `modules/fridge/index.html` | 통합 홈으로 이동할 수 있게 연결합니다. |
| `modules/fridge/pages.js` | 냉장고 메뉴에서 팀 화면으로 이동하도록 조정합니다. |
| `modules/fridge/router.py` | 메모리 기반 재고 대신 로그인 냉장고 저장소를 사용합니다. |
| `modules/fridge/routes/fridge.js` | 냉장고 화면의 연결 동작을 조정합니다. |
| `modules/fridge/web.py` | 냉장고 페이지에 로그인 진입을 연결합니다. |
| `modules/home/ai.py` | 공통 AI 공급자와 응답 형식을 사용합니다. |
| `modules/home/api.py` | 홈 대화 조회와 AI 사용 여부 처리를 조정합니다. |
| `modules/home/chat_inventory.py` | 홈 채팅의 냉장고 재고 작업을 팀 데이터에 맞춥니다. |
| `modules/home/chat_inventory_edits.py` | 채팅 재고 수정 처리를 팀 데이터에 맞춥니다. |
| `modules/home/integrations.py` | 홈에 팀 장보기·예산·활동 데이터를 연결합니다. |
| `modules/home/inventory_dialogue.py` | 재고 대화 흐름을 팀 데이터에 맞춥니다. |
| `modules/home/streaming.py` | 공통 AI 설정과 스트리밍 흐름을 연결합니다. |
| `modules/home/vision.py` | 이미지 분석에 공통 AI 설정을 사용합니다. |
| `modules/profile/account.html` | 이메일 로그인과 인증 후 복귀 화면을 반영합니다. |
| `modules/profile/router.py` | 프로필 변경 인증 링크의 복귀 주소를 연결합니다. |
| `modules/receipt/db_repository.py` | 로그인 냉장고 기준으로 영수증 DB를 조회·기록합니다. |
| `modules/receipt/easyocr_recognizer.py` | 이미지 객체 사용 위치를 OCR 처리 내부로 옮깁니다. |
| `modules/receipt/readme.md` | 영수증 설치·연결 안내를 갱신합니다. |
| `modules/receipt/router.py` | 영수증 API와 페이지에 로그인 범위를 적용합니다. |
| `modules/receipt/static/receipt.css` | 통합 화면에서 영수증 표시를 조정합니다. |
| `modules/receipt/static/receipt.html` | 홈 이동·로그인 흐름에 맞게 화면 구조를 조정합니다. |
| `modules/receipt/static/receipt.js` | 로그인·화면 이동 처리를 연결합니다. |
| `modules/shopping/db_repository.py` | 로그인 냉장고 기준으로 장보기 DB를 조회·기록합니다. |
| `modules/shopping/router.py` | 장보기 API와 페이지에 로그인 범위를 적용합니다. |
| `modules/shopping/schemas.py` | 통합 장보기 데이터 형식과 검증을 추가합니다. |
| `modules/shopping/service.py` | 장보기 자동 처리와 팀 데이터 연동을 추가합니다. |
| `modules/shopping/sites.py` | 장보기 마트 데이터를 팀 DB 구조에 맞춥니다. |
| `modules/shopping/static/shopping.css` | 통합 화면에서 장보기 표시를 조정합니다. |
| `modules/shopping/static/shopping.html` | 홈 이동·로그인 흐름에 맞게 화면 구조를 조정합니다. |
| `modules/shopping/static/shopping.js` | 화면 이동과 장보기 데이터 요청을 연결합니다. |
| `requirements.txt` | 서버·DB 풀·OCR·음성·테스트 의존성을 한 파일에 모읍니다. |
| `shared/database.py` | DB 연결 풀과 요청별 사용자·냉장고 범위를 관리합니다. |
| `shared/home_activity/postgres.py` | 홈 전용 스키마를 우선 조회하도록 DB 경로를 조정합니다. |
| `shared/llm.py` | 홈과 각 기능에서 공통 AI 공급자 설정을 사용합니다. |
| `shared/supabase_account.py` | Supabase 이메일 로그인·세션 처리를 보완합니다. |
| `tests/home_activity/test_integration.py` | 통합 AI 설정을 반영해 테스트 환경을 조정합니다. |
| `web/shared/bootstrap.js` | 홈 시작 시 로그인과 냉장고 상태를 연결합니다. |
| `web/shared/router.js` | 홈 메뉴에서 각 팀 화면으로 이동하도록 연결합니다. |

## 추가된 파일

| 파일 | 이유 |
| --- | --- |
| `database/20261209_login_fridge_scope.sql` | 장보기·영수증·가계부를 로그인 냉장고로 한정하는 DB 규칙 기록. |
| `database/20261209_login_fridge_scope_rollback.sql` | 위 규칙의 되돌리기 절차 기록. |
| `database/apply_home_link.py` | 홈 전용 스키마 연결 마이그레이션 실행 도구. |
| `database/migrations/20261209_home_link_before.sql` | 홈 테이블을 팀 DB와 연결하기 전 준비 SQL. |
| `database/migrations/20261209_home_link_after.sql` | 홈 테이블과 팀 테이블 연결 SQL. |
| `database/migrations/20261209_home_link_rollback.sql` | 홈 연결 되돌리기 SQL. |
| `database/migrations/20261209_move_to_public.sql` | 기능 테이블을 `public` 스키마로 이동한 기록. |
| `database/migrations/20261209_move_to_public_rollback.sql` | 스키마 이동 되돌리기 SQL. |
| `database/migrations/20261209_storage_default.sql` | 재료 보관 방법 기본값 설정 SQL. |
| `docs/merge_notice_20261209.md` | 팀원이 설치·환경 변수·접속 주소·주의사항을 확인할 전달 문서. |
| `modules/fridge/store.py` | 냉장고 재고의 DB 저장과 조회 구현. |
| `modules/shopping/home_link.py` | 홈 화면이 장보기·예산 정보를 읽는 연결 코드. |
| `shared/login_scope.py` | 로그인한 사용자와 냉장고의 요청 범위 및 페이지 진입 처리. |
| `docs/pr_change_inventory_20261209.md` | PR의 삭제·수정·추가 파일과 이유를 검토용으로 정리한 이 문서. |
