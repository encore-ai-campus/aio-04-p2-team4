# main 병합 전달사항 (2026-12-09, 정민)

로그인·화면 연결과 팀 DB 연결을 main에 올렸어요. 받은 뒤 아래 순서대로 한 번만 해 주세요 🙏

## 1. 받은 뒤 할 일

```powershell
git checkout main
git pull origin main
python -m pip install -r requirements.txt
```

- 설치 파일은 **`requirements.txt` 하나**로 합쳤어요. `requirements-ai.txt`, `requirements-home-activity*.txt`는 지웠어요.
- 영수증 사진 인식(EasyOCR)·음성 인식(faster-whisper)·torch가 들어 있어서 **약 1GB**예요. 처음 사진·음성을 쓸 때 인식 모델을 한 번 더 내려받아요.
- 새로 들어간 패키지: `psycopg-pool`(DB 연결 재사용), `python-dotenv`

## 2. `.env` (깃에 올리지 마세요)

프로젝트 맨 위 폴더의 `.env`에 아래 이름으로 넣어요. 값은 단톡방·깃에 올리지 말고 개인 메시지로 주고받아요.

| 이름 | 필요 | 설명 |
| --- | --- | --- |
| `DATABASE_URL` | 필수 | 팀 Supabase **Session pooler** 주소 (한 줄만, 두 번 적지 않기) |
| `SUPABASE_URL` | 필수 | 팀 Supabase 프로젝트 주소 `https://<프로젝트ID>.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` | 필수 | 공개 키 `sb_publishable_...` |
| `SUPABASE_SECRET_KEY` | 없어도 됨 | 서버 키. 없으면 로그인은 이메일로만 돼요 (지금 방식) |
| `LLM_PROVIDER` | 필수 | 전체 AI를 OpenAI로: `openai` / 무료 키로: `gemini,groq` |
| `OPENAI_API_KEY` | `openai`일 때 + 레시피 | 레시피 검색(임베딩)은 항상 OpenAI |
| `OPENAI_LLM_MODEL` | 없어도 됨 | 비우면 `gpt-4.1-mini` |
| `OPENAI_EMBEDDING_MODEL` | 레시피 | `text-embedding-3-small` |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | `gemini,groq`일 때 | 각자 무료 키 |

- AI 한 곳: 장보기·가계부·영수증 도우미, 홈 채팅, 재료 해석, 사진 인식이 모두 `LLM_PROVIDER` 하나를 따라요 (`shared/llm.py`).
  레시피를 찾는 부분만 데이터 코드가 OpenAI 임베딩 기반이라 OpenAI를 써요.
- `LLM_PROVIDER`가 비었거나 키가 없으면 AI 없이 규칙 기반으로 동작해요.
- 테스트할 때 개인정보를 넣지 마세요. 입력한 문장이 외부 AI로 전송돼요.

## 3. 실행

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8766
```

| 화면 | 주소 |
| --- | --- |
| 첫 주소 (홈으로 이동) | http://127.0.0.1:8766/ |
| 홈 (유진) | http://127.0.0.1:8766/aimeal/ |
| 로그인·마이페이지 (정한) | http://127.0.0.1:8766/api/profile/screen |
| 냉장고 (지훈) | http://127.0.0.1:8766/fridge/ |
| 장보기·영수증·가계부 (정민) | /api/shopping/page, /api/receipt/page, /api/budget/page |
| API 문서 | http://127.0.0.1:8766/docs |

- **포트 8766**으로 맞춰 주세요. 인증 메일 링크가 돌아올 주소(Supabase Redirect URLs)에 `127.0.0.1:8766`, `localhost:8766`만 등록돼 있어요.
  다른 포트를 쓰면 Supabase → Authentication → URL Configuration → Redirect URLs에 추가해야 해요.
- 서버는 한 개만 켜 주세요. Supabase 무료 플랜은 동시 연결 수가 적어요 (서버 하나가 최대 5개 사용, `AIMEAL_DB_POOL_MAX`).

## 4. 바뀐 동작

- **로그인은 이메일로** 해요. 회원가입 때 받는 아이디는 냉장고 초대용이에요. 가입 후 인증 메일 링크를 눌러야 로그인돼요.
- **첫 로그인 때 「OOO의 냉장고」가 자동으로 생겨요.** 초대를 수락하면 그 냉장고도 같이 써요.
- **로그인해야** 냉장고·장보기·영수증·가계부를 열 수 있어요. 로그인 안 했으면 로그인 화면으로 갔다가, 로그인하면 원래 화면으로 돌아와요.
- 각자 **자기 냉장고 데이터만** 보여요. 장보기·영수증·가계부는 DB 규칙(RLS)이 막아 줘요.
- 모든 화면의 로고 → 홈, 메뉴 → 각 담당 화면으로 연결돼요.

## 5. 담당별로 바뀐 곳

**유진님 (홈·활동 기록)**
- 홈 테이블은 팀 테이블과 이름이 달라서 새 스키마 `aimeal_home`에 만들었어요 (Supabase 적용 완료).
  홈이 찾는 `users`, `members`, `fridges`, `invitations`, `inventory`는 팀 테이블을 이어 주는 뷰예요.
  `shared/home_activity/postgres.py`가 `search_path`를 `aimeal_home`부터 봐요.
- 홈 AI 요청은 `shared.llm.open_chat` 한 곳으로 바뀌었어요 (프롬프트·기능은 그대로).
- 로그인: `app.py`에서 홈 인증이 마이페이지 로그인 쿠키를 읽어요.
- 메뉴 연결: `web/shared/router.js`의 `teamPages`, `window.aimealIntegration.navigate`

**지훈님 (냉장고)**
- 냉장고 API가 Supabase에 저장해요 (`modules/fridge/store.py`). 주소·요청·응답 형식은 그대로고 홈과 같은 재고를 봐요.
- `fridge_ingredients`는 **기록형 테이블이라 UPDATE·DELETE를 DB가 막아요.** 재고를 바꿀 땐 `aimeal_home.inventory`에 쓰면 기록이 추가돼요.
- 메모는 `notes` 한 칸(재료마다 500자)에 줄바꿈으로 저장해요. **분류(group)는 칸이 없어 저장되지 않아요.**

**정한님 (로그인·마이페이지)**
- 로그인 칸이 아이디 → 이메일로 바뀌었고, 서버 키 없이 동작해요 (`modules/auth/router.py`, `shared/supabase_account.py`).
- 가입·이메일 변경 인증 링크가 에이밀 로그인 화면으로 돌아와요. 로그인 후 `?next=`로 원래 화면으로 가요.
- 회원가입 아이디 칸 아래 안내 문구를 넣었어요.

**미정님 (레시피)**
- 홈 채팅이 레시피를 받는 자리: `app.state.home_recipe_provider = callable` (`(db, fridge_id, user_id, query)` → 레시피 목록).
  레시피 검색은 OpenAI 임베딩, 채팅 답은 `LLM_PROVIDER`를 따라요.
- 레시피 화면이 생기면 메뉴 연결 주소를 알려 주세요.

**데이터 담당분**
- Supabase에 적용한 것: `aimeal_home` 스키마(홈), `aimeal_app` 역할과 장보기·영수증·가계부 테이블 규칙(로그인 냉장고별), Redirect URLs. 자세한 건 6번
  팀 테이블(`public.*`) 구조는 바꾸지 않았어요. 새 냉장고·구성원 행만 생겨요.

## 6. 주의사항 — SQL은 다시 실행하지 마세요

**아래 SQL은 팀 Supabase에 이미 적용돼 있어요. 다시 실행하거나, 같은 테이블을 새로 만들지 마세요.** 기록용으로만 올려요.

| 파일 | 내용 | 상태 |
| --- | --- | --- |
| `database/migrations/20261209_home_link_before.sql`, `..._after.sql`, `database/apply_home_link.py` | 홈 전용 공간 `aimeal_home`: 유진님 홈 테이블 10개(`20261209_home_activity.sql` 그대로), 바로가기 `user_shortcuts`, 팀 테이블을 이어 주는 뷰 | 적용됨 |
| `database/20261209_login_fridge_scope.sql` | 장보기·영수증·가계부를 로그인한 냉장고로 한정 (`aimeal_app` 역할, 냉장고별 규칙) | 적용됨 |
| `database/migrations/20261209_move_to_public.sql`, `20261209_storage_default.sql` | 장보기·영수증·가계부 테이블을 `public`으로 이동, 재료 보관방법 기본값 | 적용됨 |

- 지금 장보기·영수증·가계부 테이블은 **`public` 스키마**에 있어요 (`public.shopping_items`, `public.expenses`, `public.receipts` …).
- 홈 테이블(대화·활동 기록 등)은 **`aimeal_home` 스키마**에 있어요. 같은 이름의 테이블을 `public`에 또 만들지 마세요.
- 새 테이블이 필요하면 먼저 데이터 담당분과 정민에게 알려 주세요. 기존 팀 테이블(`profiles`, `fridges`, `fridge_members`, `fridge_ingredients` …)을 기준으로 맞춰요.
- `database/apply_schema.py`는 `.env`의 주소를 강제로 읽어요. 실행하면 팀 Supabase에 적용될 수 있으니 실행하지 마세요.
- 장보기·영수증·가계부 테이블은 `shared.database.connection()`으로만 읽고 써 주세요. 그래야 로그인한 냉장고로 한정돼요.
- 되돌리기 SQL(`*_rollback.sql`)은 홈 대화·활동 기록까지 지워지니 실행 전에 꼭 팀에 알려 주세요.

## 7. 아직 안 된 것

- 레시피 화면과 홈 레시피 연결 (미정님)
- 냉장고 재료 분류 저장 칸 (지훈님·데이터 담당분)
- 재료가 다 떨어지면 장보기 자동 추가: `POST /api/shopping/auto/run` 호출 (지훈님)
- `tests/home_activity`의 `test_public_pages_and_team_status_preserved`는 원래부터 실패해요 (다른 모듈 status가 `not_implemented`이길 기대)
