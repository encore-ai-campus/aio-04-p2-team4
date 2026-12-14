# 홈·로그인·냉장고·레시피 통합

## 실행과 사용 순서

프로젝트 루트에서 **통합 서버 하나만** 실행합니다.

```bash
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload --port 8000
```

1. `http://127.0.0.1:8000/aimeal/` 접속 → 로그인/회원가입. 이메일 확인이 필요한 계정은 확인 후 로그인합니다.
2. 첫 로그인 때 냉장고가 없으면 사용자 냉장고를 만듭니다. 여러 냉장고에 참여했다면 홈 상단에서 선택합니다.
3. ‘내 냉장고’에서 재료를 등록합니다. 재고는 `public.fridge_ingredients`에 저장됩니다. 일반 추천과 지정 재료 추천 모두 `fridge_ingredients_current`에서 선택 냉장고의 `is_available=true`인 재료명을 조회합니다. `embedding_text`는 사용하거나 갱신하지 않습니다.
4. 홈 메뉴의 ‘레시피 추천’을 누르면 선택 냉장고 ID를 전달하여 바로 추천합니다. 냉장고 화면·장보기·가계부·영수증·마이페이지에서도 레시피 화면으로 이동할 수 있습니다.
5. 요리 카드를 누르면 별도의 상세 페이지에서 재료·영양정보·조리 단계를 확인합니다. 홈 채팅에서 레시피를 요청해도 실제 DB 검색 결과가 상세 카드로 연결됩니다.

회원가입 과정에서 메일 인증이 필요하면 기존 인증 절차를 그대로 따릅니다. 통합 테스트에서 실제 사용자 가입이나 인증 메일 발송은 실행하지 않았습니다.

## 기능별 주소

| 기능 | 주소 |
| --- | --- |
| 홈 | `/aimeal/` |
| 활동 기록 | `/aimeal/#timeline` |
| 로그인·회원가입·마이페이지 | `/api/profile/screen` |
| 냉장고 | `/fridge/` |
| 레시피 추천 | `/api/recipes/page` |
| 선택 냉장고로 즉시 추천 | `/api/recipes/page?mode=fridge&fridge_id={id}` |
| 레시피 상세 | `/api/recipes/page/detail/{recipe_id}` |
| 장보기 | `/api/shopping/page` |
| 영수증 | `/api/receipt/page` |
| 가계부 | `/api/budget/page` |

## 연결 구조

- `app.py`: 모든 기존 라우터를 유지하고 `app.state.home_recipe_provider`에 실제 레시피 검색을 등록합니다.
- `shared/fridge_context.py`: 선택한 냉장고를 저장하는 HttpOnly 쿠키와 서버 구성원 확인을 제공합니다.
- `POST /api/home/active-fridge`: 홈에서 선택한 냉장고를 검증하고 저장합니다. 냉장고·장보기·가계부·영수증의 기존 `login_scope`가 같은 선택을 사용합니다.
- `modules/recipes/auth.py`: 기존 Supabase 로그인 쿠키와 토큰 갱신을 재사용합니다. 로그인·회원가입·로그아웃 시 이전 계정의 냉장고 선택을 지웁니다.
- `modules/recipes/matching.py`: 표준 ID를 중복 제거하고 LIMIT 전 75% 이상 활성 후보 전체 개수를 셉니다. 4개 이상이면 75%, 3개 이하이면 40% 이상 전체에서 정렬 후 최대 20개를 반환하는 읽기 전용 집계 SQL입니다.
- `modules/recipes/service.py`: 검증한 사용자와 선택 냉장고를 전달해 최대 20개를 반환합니다. 문자열·벡터·버전은 갱신하지 않습니다.
- `modules/recipes/integration.py`: 홈 채팅과 레시피 화면을 같은 SQL 서비스에 연결합니다. 일반 냉장고 요청은 OpenAI 없이 기존 최대 20개를 유지합니다. 지정 재료 요청만 기존 OpenAI 모델로 재료 추출과 제한된 안내 문구 선택을 수행합니다. 임베딩·벡터 호출은 두 경로 모두 없습니다.
- 지정 재료 요청은 모든 지정 ID를 포함하는 레시피에만 75%/40% 정책과 최대 10개를 적용합니다. 40% 이상 후보가 0개일 때만 지정 ID 포함 조건을 유지하고 보유율을 적용하지 않은 최대 5개를 제목·ID 순으로 반환합니다. 미인식 이름은 추측하지 않고 확인을 요청합니다. 상세 계약은 `modules/recipes/readme.md`의 ‘특정 재료를 지정한 추천’을 참고하세요.
- 활동 기록·프로필·영수증 결제·장보기 구매·가계부 등 기존 업무 기능은 기존 구현을 사용하며 각 메뉴가 동일한 통합 서버에 연결됩니다. 단순 레시피 조회로 재고를 차감하거나 요리 완료 기록을 만들지는 않습니다.

## 지정 재료 추천 검증과 수정 파일

2026-12-11: 실제 재고 조회 전환 후 레시피·홈·인증 회귀 및 PostgreSQL 읽기 전용 검증 150개 통과, 별도 테스트 DB가 필요한 17개는 건너뛰었습니다. 실제 OpenAI 유료 호출은 하지 않고 모델 설정·구조화 출력·오류 전달을 모의 API로 검증했습니다. 실제 추천 SQL은 운영 DB를 읽기 전용으로 연결해 CTE 가상 관계와 현재 데이터에서 검증했습니다. 과거 embedding_text가 NULL·빈 값·상반된 목록인 경우에도 현재 보유 재료만 사용하며, 빈 현재 재고를 과거 목록으로 대체하지 않는 것을 추가 검증했습니다.

- 검증: 보유/지정 ID 합집합과 중복 제거, 모든 지정 ID 포함, 사전 동의어, 기본 양념 포함 검사와 계산 제외, 75% 후보 3개/4개, LIMIT 전 개수 판단, 최대 10개, 40% 후보가 하나라도 있으면 보유율 미적용 대체 금지, 대체 최대 5개와 제목/ID 정렬, 미인식·중의적 이름 확인, 미존재 결과 문구, 다른 사용자 접근 차단, 냉장고·재고·임베딩 불변.
- 프론트 실행 검사: 사용자 입력 전달, 로딩과 오류 분리, 미인식 확인, 지정 재료 미존재 문구, 보유율 미적용 표시, 잘못된 0%/부족 재료 없음 표시 방지, 기존 상세 링크.
- 서버: `modules/recipes/config.py`, `matching.py`, `repository.py`, `intent.py`, `service.py`, `integration.py`.
- 화면: `modules/recipes/static/index.html`, `modules/recipes/static/recommendations.js`, `web/features/main/chat.js`.
- 테스트: `modules/recipes/tests/test_requested_standard_matching.py`(신규), `test_required_ingredients.py`, `test_recipes.py`, `recommendations_ui_test.mjs`.
- 문서: `modules/recipes/readme.md`, 이 문서.

## 기존 일반 추천 검증 기록

일반 회귀와 실제 PostgreSQL 읽기 전용 검증을 합쳐 117개 통과, 별도 테스트 DB가 필요한 기존 테스트 17개는 건너뛰었습니다. 기본 양념 제외·현재 보유 재료·권한·중복·정렬을 유지하고, 전체 75% 후보가 0/1/3/4/25개인 경우와 LIMIT 2/20을 조합해 기준 선택을 검증했습니다. 반올림 전 75% 미만은 1차 개수에서 제외하고 반올림 전 40% 미만은 대체 결과에서 제외합니다.

`recommendations_ui_test.mjs`에서 실제 프론트 코드와 지연 응답을 실행해 로딩, 정상 0개, 서버 오류, 네트워크 오류, 대체 결과, 기본 결과의 안내 표시도 확인했습니다. 정상 0개에서만 요청한 문구가 정확히 표시되며 오류를 빈 결과로 바꾸지 않습니다.

- 기존 기능의 상태 API, 홈 HTML, 레시피 라우터 등록을 회귀 검증했습니다.
- 읽기 전용 PostgreSQL CTE 가상 데이터로 동의어, 중복, 정확히 75%, 반올림하면 75%이지만 실제 미달인 경우, 부족 재료, 미인식 입력, 빈/NULL 목록, 결과 없음, 권한 차단, 정렬과 최대 20개를 확인합니다. 테스트 테이블이나 행은 만들지 않습니다.
- 실제 DB의 계란/달걀 연결, 키위/참다래 분리, 구성원 접근 검사와 추천 전후 냉장고·레시피 벡터 불변을 확인했습니다.
- HTTP에서 보유율·미인식 입력, 비로그인 401과 다른 사용자 404를 확인했습니다. 홈 스트리밍의 LLM 호출 차단과 20개 카드 전달도 검증했습니다.
- 실제 로그인 브라우저에서 현재 보유 재료 22종과 양배추감자전 80.00%(8/10종), 부족 재료 부침가루·오렌지즙 표시를 확인했습니다. 과거 목록 경고는 표시되지 않습니다. 앞선 가상 냉장고 검증에서도 미인식 입력 표시와 실제 레시피 상세 이동을 확인했습니다.
- 회원가입·메일 발송·재고·사전·매핑·벡터 변경은 수행하지 않았습니다.

## 이번 변경 파일

- 추천 SQL과 서버: `modules/recipes/matching.py`(신규), `repository.py`, `service.py`, `router.py`, `schemas.py`, `config.py`.
- 홈 연결: `modules/recipes/integration.py`, `modules/home/api.py`, `modules/home/transport.py`, `modules/home/streaming.py`.
- 결과 표시: `modules/recipes/static/index.html`, `modules/recipes/static/recommendations.js`, `web/features/main/chat.js`.
- 검증: `modules/recipes/tests/test_standard_matching_sql.py`(신규), `test_required_ingredients.py`, `test_recipes.py`, `test_integration.py`, `test_ingredient_comparison.py`, `modules/recipes/smoke_test.py`.
- 안내: `modules/recipes/readme.md`, 이 문서.

## 현재 제한사항

- 일반 추천과 지정 재료 추천 모두 현재 보유 뷰만 사용합니다. 현재 재고가 비어 있어도 과거 `embedding_text`로 대체하지 않고, 임베딩 버전 차이에 따른 오래된 목록 경고도 표시하지 않습니다. DB 데이터·버전·임베딩은 어느 경로에서도 갱신하지 않습니다.
- `EXCLUDED_PANTRY_NAMES`의 기본 양념 이름을 사전·동의어에서 ID로 찾아 분자·분모·부족 재료에서 제외합니다. 계산 대상이 0종인 레시피는 제외하며 인식된 양념은 미인식 입력에 넣지 않습니다. 코드의 추가 동의어는 적용하지 않으므로 간장과 저염간장도 현재 DB에서 다른 ID이면 다르게 계산합니다.
- 특정 재료 포함 조건은 적용하지만 음식 분류·제외 재료 필터는 이번 범위가 아닙니다. 수량 충족이나 바로 조리 가능 여부도 판단하지 않습니다. 보유율 미적용 대체 결과는 수치·부족 재료를 `null`로 반환해 보유 재료로 조리 가능하다는 오해를 방지합니다.

코드 변경 후 통합 서버를 재시작하고 브라우저에서 **Ctrl+Shift+R**로 새로고침하세요. `modules.recipes.dev_app:app`용 별도 서버를 함께 실행할 필요는 없습니다.
