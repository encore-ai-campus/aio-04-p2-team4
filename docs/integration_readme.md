# AImeal 데이터·인식 연동

## 데이터베이스 (Supabase)

DB는 Supabase를 사용합니다. Supabase의 DB는 PostgreSQL이라 서버가 `psycopg`로 직접 연결하며, `supabase` 패키지나 API 키는 필요하지 않습니다.

### 연결 방법

1. Supabase 프로젝트 화면의 **Connect**에서 **Session pooler** 주소를 복사합니다.
2. 프로젝트 최상위 폴더의 `.env`에 넣습니다. 비밀번호에 `@`, `#`, `/` 같은 기호가 있으면 URL 인코딩합니다(`@` → `%40`).

   ```
   DATABASE_URL=postgresql://postgres.<프로젝트 ID>:<DB 비밀번호>@<pooler 주소>:5432/postgres
   ```

3. 서버를 다시 시작합니다.

이미 테이블이 있는 Supabase 프로젝트에 연결할 때는 SQL을 다시 실행하지 않습니다. 새 Supabase 프로젝트를 만들 때만 SQL Editor에서 `20261208_aimeal_initial.sql` → `20261208_household_scope.sql` → `20261208_fridge_scope.sql` → `20261208_expense_payer.sql` 순서로 한 번씩 실행합니다. `.env`는 Git에 올리지 않습니다.

### 팀 테이블과의 연결

![장보기·가계부·영수증 테이블이 fridges, profiles, ingredient_name과 연결되는 방식과 확인한 내용](images/db_links.png)

### 동작

- `DATABASE_URL`은 프로젝트 루트의 `.env` 또는 서버 환경변수에서 읽습니다. 브라우저에는 전달하지 않습니다.
- `database/20261208_aimeal_initial.sql`은 비공개 `aimeal` 스키마에 장보기·영수증·구매 기록·월 예산 테이블을 생성합니다.
- 팀 규칙(2026-12-09)에 따라 이 테이블들은 `database/migrations/20261209_move_to_public.sql`로 `public` 스키마에 옮겼습니다. 새 테이블도 `public`에 만들고, 냉장고·레시피·프로필은 `public`에서 조회합니다. 행 보안(RLS)과 `aimeal_app` 권한은 그대로이고, 도우미 함수(`aimeal.current_fridge()` 등)만 `aimeal` 스키마에 남아 있습니다.
- `database/20261208_household_scope.sql`은 테스트용 공동 냉장고와 멤버 관계, 각 기록의 `household_id`를 추가합니다. 실제 로그인·초대·권한 검사는 아직 구현되지 않았습니다. 현재 서버는 데모 공동 공간 기본값을 사용하므로 여러 계정이 안전하게 분리된 상태가 아닙니다.
- `database/20261208_fridge_scope.sql`은 `household_id`를 팀 테이블과 같은 `fridge_id`로 바꾸고, 겹치는 `households`를 없애고, `created_by`·`updated_by`·`ingredient_name`을 추가합니다.
- `database/20261208_expense_payer.sql`은 지출에 돈을 낸 사람(`paid_by`)을 추가합니다.
- `database/after_login/connect_members.sql`은 로그인과 냉장고가 Supabase에 연결된 뒤 한 번 실행합니다. 기존 기록을 실제 냉장고로 옮기고 `public.fridges`·`public.profiles`와 연결합니다.
- 누가 저장했는지는 `shared.database.acting_as(user_id)`로 감싸면 자동으로 남습니다. 로그인 전에는 비어 있습니다.
- `DATABASE_URL`이 없으면 기존 메모리 저장소를 사용합니다. DB가 설정되어 있으면 앱 시작 시 DB 저장소를 사용합니다.
- 영수증 확정·취소는 장보기 수량·상품별 구매 기록·결제 총액을 한 DB 트랜잭션으로 처리합니다.

## 영수증 OCR

- `pip install -r requirements.txt` 후 `/api/receipt/recognize`에 JPG·PNG·WEBP를 보내면 EasyOCR가 로컬 CPU에서 글자를 읽습니다.
- 영수증의 구매처·날짜·합계·상품 줄은 보수적으로 추출합니다. 확실하지 않은 값은 빈칸으로 두고 사용자가 확인 화면에서 고칩니다. 인식 결과만으로 구매나 지출을 확정하지 않습니다.
- 최초 실행 시 OCR 모델 파일을 내려받습니다. 실제 영수증별 정확도 검증은 별도로 필요합니다.

## 음성 인식

- `POST /api/speech/transcribe`의 multipart `file`에 WEBM·WAV·MP3·MP4·OGG 음성(10MB 이하)을 보내면 `{text,engine,language}`를 돌려줍니다.
- 장보기 마이크는 이 API로 변환한 문장을 입력칸에 채우며, 전송은 사용자가 확인한 뒤 합니다. 메인 AI 채팅도 같은 API를 호출할 수 있습니다.
- 최초 실행 시 faster-whisper `base` 모델을 내려받습니다. CPU `int8`로 실행합니다.

## LLM (장보기·가계부 도우미, 영수증)

Gemini를 먼저 쓰고, 한도 초과나 오류면 Groq로, 둘 다 안 되면 규칙 기반으로 넘어갑니다. 추가로 설치할 파이썬 패키지는 없습니다. 프로젝트 루트의 `.env`에 넣고 서버를 다시 시작합니다.

```text
LLM_PROVIDER=gemini,groq
GEMINI_API_KEY=<발급받은 키>
GROQ_API_KEY=<발급받은 키>
```

| `LLM_PROVIDER` | 필요한 값 | 기본 모델 |
| --- | --- | --- |
| `gemini` | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` |
| `groq` | `GROQ_API_KEY` | `openai/gpt-oss-120b` |

`LLM_PROVIDER`에 적은 순서대로 씁니다. 하나만 적어도 되고, 키가 없는 서비스는 건너뜁니다. 모델은 `shared/llm.py`의 `PROVIDERS`에서 바꿉니다. Gemini 무료 사용 때 보낸 내용은 구글의 제품 개선에 쓰일 수 있습니다.

- 키는 깃에 올리지 않습니다. `LLM_PROVIDER`나 키가 없으면 규칙 기반으로 동작합니다.
- 한도 초과나 연결 실패가 난 서비스는 잠시 쉬었다가 다시 씁니다.
- 사용자가 입력한 문장, 최근 대화, 마트 목록, 영수증에서 읽은 글자(전화·주소·카드 줄 제외)가 외부 LLM 서비스로 전송됩니다. 화면에서 안내합니다.
- 다른 모듈에서도 `shared.llm.choose_tool()`을 쓸 수 있습니다.

## 메인 통합 이후

메인 채팅 사진 첨부와 음성 입력, 사용자 계정·공동 냉장고 권한, 냉장고 전달, 가계부 화면은 각 기능과 합친 뒤 연결·검증해야 합니다. 작업 목록은 별도 `AIMeal_통합후_할일.md`에 기록했습니다.
