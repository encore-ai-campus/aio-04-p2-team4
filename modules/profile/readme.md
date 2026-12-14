# 마이페이지

- 담당: 정한
- API 경로: `/api/profile`
- 브라우저에서 사용할 화면: `/api/profile/screen`
- 회원가입, 로그인, 로그아웃: `/api/auth`

가입에는 닉네임·이메일·비밀번호를 입력하고 가입 이메일과 비밀번호로 로그인합니다. 냉장고 초대는 상대가 가입에 사용한 이메일을 입력해 닉네임을 확인한 뒤 전송합니다. 받은 초대, 초대 대기 목록, 수락한 구성원에는 닉네임을 표시합니다. 구성원 이메일은 조회 결과에 포함되지 않습니다.

로컬 실행에는 SQLite를 사용합니다. 기본 위치는 `.cache/accounts.sqlite3`이며, `AIMEAL_ACCOUNT_DB`로 다른 파일을 지정할 수 있습니다. HTTPS를 종료하는 프록시 뒤에서 실행할 때는 `AIMEAL_SECURE_COOKIE=1`을 사용하고, FastAPI가 원래의 HTTPS 스킴과 호스트를 인식하도록 프록시를 구성합니다.

조리 완료를 저장하는 코드에서 `modules.profile.consumption.record_cooking_consumption`에 사용자 ID, 고유한 완료 ID, `(재료 이름, 단위, 사용량)` 항목을 전달합니다. 내 소비 통계는 이 기록에서 최근 30일 동안의 사용 횟수 상위 3개를 계산하고, 수량은 단위별로 합산합니다.

## 팀 Supabase 연동

팀 DB 스키마(`database/apply_schema.py`)를 먼저 적용합니다. 팀 개발 프로젝트의 `profiles` 스키마와 기존 가입 트리거 및 접근 정책을 확인한 뒤 `database/supabase_accounts.sql`을 적용합니다. Supabase Auth의 **Confirm email**을 켭니다. 가입 요청 후 화면에 메일 확인 안내를 표시합니다. 이메일 확인을 완료하면 가입 트리거가 Auth UUID, 이메일, 닉네임을 `public.profiles`에 저장하며, 그때부터 로그인할 수 있습니다.

기존 `profiles.id`와 `auth.users.id`의 외래 키가 있으면 그대로 사용합니다. 추가하는 외래 키는 가입 전에 만들어 둔 데모 프로필을 보존하면서 새 프로필의 Auth 연결을 검사합니다. Auth에 대응하지 않는 데모 프로필은 팀에서 정리한 뒤 같은 마이그레이션을 다시 실행하면 외래 키의 전체 행 검증까지 진행됩니다.



가입 확인 메일은 `SUPABASE_EMAIL_REDIRECT_URL`로 이동합니다. 로컬 기본값은 `http://127.0.0.1:8000/auth/confirmed`입니다. 배포에서는 실제 앱의 HTTPS 주소에 `/auth/confirmed`를 붙여 서버 환경변수로 지정합니다. 같은 주소를 Supabase의 **Authentication → URL Configuration → Redirect URLs**에 추가합니다. 가입 메일 템플릿은 Supabase 기본 `{{ .ConfirmationURL }}`을 사용해야 확인 링크에 해당 주소가 포함됩니다. 확인 화면에서 로그인 화면으로 이동할 수 있습니다.

## 계정 복구와 회원탈퇴

로그인 이메일 찾기는 가입 확인 메일의 수신 주소를 확인하는 화면입니다. 비밀번호 재설정은 이메일을 요청한 브라우저에서 링크를 열고 새 비밀번호를 저장합니다.

Supabase 설정의 **Authentication → URL Configuration → Redirect URLs**에 `http://127.0.0.1:8000/auth/reset-password`를 추가합니다. 배포 환경에서는 HTTPS 주소를 추가하고 필요하면 `AIMEAL_PASSWORD_RESET_URL`을 지정합니다. 비밀번호 재설정 메일 템플릿은 기본 `{{ .ConfirmationURL }}`을 사용합니다. SQLite 단독 실행에선 `AIMEAL_SMTP_*`로 재설정 메일을 보낼 SMTP 서버를 지정합니다.

Supabase 회원탈퇴는 `database/20261210_account_withdrawal.sql`을 적용하고 같은 프로젝트의 `SUPABASE_SECRET_KEY`를 서버에 설정해야 사용할 수 있습니다. 소유 냉장고나 보호할 기록이 있는 계정은 삭제를 중단합니다.

## 가입 이메일 확인과 닉네임

SQLite 단독 서버에도 가입 확인 메일을 보내는 SMTP 설정이 필요합니다. 메일을 확인하기 전에는 계정으로 로그인하거나 마이페이지를 열 수 없습니다. 이전 SQLite 앱에서 이메일 확인 없이 가입한 계정은 기존 비밀번호로 로그인 요청하면 확인 메일을 받을 수 있습니다.

Supabase에서는 **Confirm email**을 활성화합니다. `database/20261210_unique_nicknames.sql`은 `supabase_accounts.sql` 이후에 적용합니다. 이메일 확인 대기 중인 가입에서도 닉네임을 예약하고, 기존 닉네임이 중복돼 있으면 데이터가 변경되기 전에 마이그레이션을 중단합니다.

팀 DB의 가입 트리거가 이전 아이디 기반 버전이라면 `database/20261210_confirmed_profiles.sql`을 적용합니다. 신규 가입의 프로필은 이메일 확인 후 생성되며 기존 프로필은 유지됩니다.
