# 홈·AI 채팅 / 활동기록 이식 안내

차유진 담당 기능을 데모에서 FastAPI 프로젝트로 이식한 범위입니다. 회원가입·로그인 화면, 냉장고 관리 화면, 레시피·장보기·예산 관리 구현은 포함하지 않습니다. 공통 디자인 파일에는 기존 스타일이 보존되어 있습니다.

## 시작하기

프로젝트 루트에서 실행합니다.

```powershell
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

- 담당 화면: http://127.0.0.1:8000/aimeal/
- API 문서: http://127.0.0.1:8000/docs
- 홈 API: `/api/home/...`
- 활동기록 API: `/api/activity/fridges/{fridge_id}/activities`
- 팀의 기존 `/api/home/status`, `/api/activity/status`와 다른 담당 라우터는 유지합니다.

실행만으로 DB 테이블을 생성하거나 실제 데이터를 이관하지 않습니다. `.env`와 DB·업로드·모델 파일은 복사하지 않았습니다. 루트 `.env` 또는 프로세스 환경변수를 사용하며, 이미 설정된 환경변수가 우선합니다.

## 환경변수

| 이름 | 용도 |
|---|---|
| DATABASE_URL | 팀 PostgreSQL 연결 문자열 |
| OPENAI_API_KEY | 텍스트 대화·식재료 사진 인식 |
| OPENAI_MODEL / AIMEAL_AI_MODEL | 대화 모델 선택. `OPENAI_MODEL`이 우선 |
| OPENAI_VISION_MODEL | 사진 인식 모델 선택 |
| SUPABASE_URL | 기본 인증 어댑터가 호출할 Supabase 프로젝트 HTTPS 주소 |
| SUPABASE_PUBLISHABLE_KEY | Supabase 공개 키. 관리자 키를 사용하지 않습니다. |
| AIMEAL_DATA_DIR | 업로드·모델 저장 경로. 기본 `var/home_activity` |
| AIMEAL_WHISPER_MODEL | 음성 인식 모델 크기. 기본 small |
| AIMEAL_WHISPER_DEVICE / AIMEAL_WHISPER_COMPUTE_TYPE | 기본 cpu / int8 |
| AIMEAL_OCR_MODEL_DIR | OCR 모델 캐시 경로 선택 |

기존 `.env.example`의 사용자 변경은 보존했습니다. 비밀값을 파일이나 Git에 추가하지 않았습니다.

## 팀 인증·화면과 연결하기

백엔드 기본 인증은 `Authorization: Bearer <access_token>`을 Supabase `/auth/v1/user`에서 검증합니다. 임의 사용자 ID 헤더나 확인하지 않은 JWT payload는 신뢰하지 않습니다. 토큰 사용자의 UUID와 `profiles.id`가 일치해야 합니다. 팀 인증이 다른 방식이라면 `shared/home_activity/dependencies.py`의 `get_current_user`를 팀 인증 의존성으로 연결합니다. 테스트의 dependency override는 테스트 프로세스 안에서만 사용합니다.

브라우저에서 팀 인증·라우터가 준비된 뒤 다음 인터페이스를 제공하면 됩니다. 액세스 토큰은 이 기능이 따로 저장하지 않으며 콜백에서 매 요청마다 현재 토큰을 읽습니다.

```javascript
window.aimealIntegration = {
  getAccessToken: () => currentSession?.access_token || '',
  navigate: (feature, detail) => teamRouter.open(feature, detail)
};
window.dispatchEvent(new Event('aimeal:auth-changed'));
```

예시의 `currentSession`, `teamRouter`는 팀 인증·화면 구현의 실제 객체로 연결해야 합니다. 현재 메인 프로젝트의 인증 라우터는 골격이므로 이 연결 전에는 로그인 화면을 새로 구현하지 않고 팀 연결 위치를 안내합니다. 위 코드는 브라우저 부트스트랩 전에 주입하거나, 연결 후 `aimeal:auth-changed` 이벤트를 보냅니다.

다른 담당 화면으로 이동할 때 `navigate(feature, detail)`를 호출합니다. 콜백이 없으면 `aimeal:team-navigation` 이벤트를 전달하고 연결 안내를 보여줍니다. 임박 재료 알림은 `fridgeId`, `ingredientId`, 초대 수락·거절은 `invitationId`, `response`를 전달합니다. 냉장고 관리와 초대 응답 기능을 중복 구현하지 않았습니다.

레시피 담당은 `app.state.home_recipe_provider = callable`로 읽기 서비스를 연결할 수 있습니다. 함수 서명은 `(db, fridge_id, user_id, query)`이며 결과는 추천 레시피 목록입니다. 데모의 하드코딩 레시피는 포함하지 않았습니다. 장보기·예산·지출 테이블이 없는 경우 AI 문맥에 미연결 상태를 전달하며 0원이나 빈 재고로 추측하지 않습니다.

## DB 선행 조건과 마이그레이션

`database/migrations/20261209_home_activity.sql`은 담당 테이블과 인덱스만 생성합니다. 프로필·냉장고·보관 재료 테이블, 인증 세션, 더미 데이터, SQLite 이관용 테이블은 만들지 않습니다.

팀의 공통 DB 마이그레이션을 먼저 적용해야 합니다. 현재 코드의 필드 계약은 다음과 같습니다.

- `profiles`: UUID `id`, `name`, JSON 또는 JSON 문자열 `profile`(알레르기·식단·공유 여부), JSON 또는 JSON 문자열 `shortcuts`(5칸).
- `fridges`: UUID `id`, `name`, `owner_id`.
- `members`: UUID `fridge_id`, `user_id`, `role`.
- `fridge_ingredients`: UUID `id`, `fridge_id`, `ingredient_name`, `display_name`, `quantity`, `unit`, `category`, `expiry`, `notes`, `is_available`, `created_by`, `updated_by`, `created_at`, `updated_at`. `id`·시각은 DB 기본값이 필요합니다. `expiry`는 현재 `YYYY-MM-DD` 문자열 계약입니다.
- 선택 연결: `shopping`, `budgets`, `expenses`, `invitations`. 기능을 연결할 때 현재 SQL의 필드 계약을 해당 팀 서비스와 맞춰야 합니다. 영수증의 가계부 동시 등록은 `expenses`가 필요하며 없으면 재료 등록도 같은 트랜잭션에서 롤백합니다.

마이그레이션은 담당 테이블 `activities`, `conversations`, `messages`, `chat_inventory_actions`, `chat_requests`, `notification_reads`, `uploads`, `receipt_items` 및 공유 이력 `consumptions`, 중복 방지 `operations`를 생성합니다. 기존 `activities.metadata`가 text이면 기존 JSON 값을 보존해 JSONB로 변환합니다. 잘못된 JSON은 전체 트랜잭션을 중단합니다.

기존 API 필드명을 사용하는 `users`·`inventory` 뷰는 없을 때만 추가하며 기존 뷰나 테이블을 교체하지 않습니다. 실제 테이블과 뷰의 열 계약이 다르면 팀 스키마에 맞춰 조율해야 합니다. 등록·수정 SQL은 명시적으로 작성자·수정자 값을 기록하므로 다른 팀의 재고 트리거를 설치하거나 교체하지 않습니다.

공통 스키마 확인 후, 승인된 개발 DB에서 명시적으로 실행합니다. 아래 명령을 앱 시작 과정에 자동 추가하지 않았습니다.

```powershell
psql $env:DATABASE_URL -v ON_ERROR_STOP=1 -f database/migrations/20261209_home_activity.sql
```

## 읽는 순서

1. `modules/home/router.py`, `modules/activity/router.py`: 실제 API 주소와 인증·DB 의존성.
2. `modules/home/transport.py`: FastAPI 요청을 기능 컨텍스트로 연결하고 SSE·연결 종료 처리.
3. `modules/home/api.py`, `conversations.py`, `ai.py`: 질문 → 문맥 → 대화 저장.
4. `chat_inventory.py`, `inventory_dialogue.py`, `chat_inventory_edits.py`: 정보 재질문·소비기한 선택·재고 변경.
5. `modules/activity/api.py`, `repository.py`: 활동 저장·월별 조회·삭제·JSONB 응답 변환.
6. `web/features/main`, `web/features/activity`: 담당 UI. `web/shared/home-activity-bridge.js`는 팀 연결 접점.

활동 저장 함수는 다른 담당 기능에서도 자신의 변경과 **동일한 DB 연결·트랜잭션** 안에서 사용할 수 있습니다.

```python
from modules.activity.repository import activity
activity(db, fridge_id, user_id, 'cook', '조리를 완료했어요.')
```

## 테스트

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests/home_activity -v
```

PostgreSQL 통합 검사는 `AIMEAL_TEST_DATABASE_URL`이 없으면 명시적으로 건너뜁니다. 설정한 테스트 서버에 `aimeal_test_<UUID>` DB만 생성하고, 검사가 끝나면 그 DB만 제거합니다. 운영 접속 정보를 자동으로 읽지 않습니다. 테스트 전용 PostgreSQL 인스턴스의 CREATEDB 권한 계정을 지정하세요. 팀 공통 테이블의 최소 계약은 테스트 픽스처로 생성하며 제품 데이터로 배포하지 않습니다.

선택 브라우저 검사: Playwright와 Edge 설치 후 `python tests/home_activity/browser_smoke.py`. 동일한 테스트 DB 설정이 필요합니다. 실제 인증·OpenAI·마이크·OCR 모델 품질 검사는 별도이며, 자동 검사의 외부 AI 응답은 모의 처리합니다.

Git 커밋·push·main merge는 수행하지 않았습니다. 현재 브랜치에서 변경을 검토하고 팀 절차에 따라 PR을 생성하세요.

## 이식 시 검증 결과

- 2026-12-09: 새 일회용 PostgreSQL 16 컨테이너에서 자동 검사 20개 통과. 기존 접속 설정·볼륨·운영 데이터는 사용하지 않았습니다.
- 소비기한 누락 시 선택 후 등록, 날짜 명시 시 직접 등록, 수량 후속 질문, 병 단위, display_name·작성자 저장, 수량 수정, 확인 후 2개만 차감·폐기 기록, 중복 요청, 대화 조회·삭제를 검사했습니다.
- 활동기록 JSONB, 월별 조회·페이지 이동·삭제 충돌, 알림 읽음·새 알림, 권한 차단, 스트리밍·재요청·중지 시 부분 저장을 검사했습니다.
- 사진 등록·OCR 품목 최종 등록 및 가계부 미연결 시 전체 롤백, 업로드 소유권, 사진·음성 인식 API 계약을 검사했습니다. 외부 인식 응답과 느린 AI 생성은 모의 처리했습니다.
- 실제 Edge 브라우저 1280×900, 390×844에서 홈 → 넓은 채팅 → 소비기한 선택 → 재고 저장 → 캘린더 → 날짜 상세창을 검사했습니다. JavaScript 오류와 화면 가로 넘침이 없었습니다.
- 원본 참조 파일 57개의 SHA-256이 변경되지 않았음을 확인했습니다. 기존 대상 파일은 앱 연결 및 담당 라우터 3개만 수정했고 나머지 34개(기존 `.env.example` 변경 포함)는 동일합니다. 공통·기능 CSS 9개는 원본과 바이트 단위로 동일합니다.
- Python 파일 30개 구문 분석·정적 검사, JavaScript 파일 23개 문법 검사, `git diff --check`를 통과했습니다. 검사 종료 후 임시 서버·DB 컨테이너는 정리했습니다.
- 실 OpenAI 요청, Supabase 실제 계정 로그인, 마이크 녹음·Whisper 추론·EasyOCR 모델의 인식 품질은 이번 자동 검사에 포함하지 않았습니다. 비밀값·모델·실제 업로드 파일을 옮기지 않았습니다.

로컬 개발 서버는 단일 worker를 기준으로 합니다. 실행 중인 스트림의 중지 상태는 프로세스 메모리를 사용하므로 다중 worker 배포에는 공유 작업 저장소가 필요합니다. 프로세스 재시작 후 남은 generating 기록 복구 함수는 `streaming.recover_abandoned_streams`이며, 다른 생성 프로세스가 없음을 확인하고 실행해야 합니다. 운영 DB에 자동 복구 작업을 실행하지 않았습니다.
