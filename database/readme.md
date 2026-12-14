# AImeal 데이터베이스

첨부 설계의 핵심 11개 테이블을 PostgreSQL / Supabase에 생성하고 식약처 COOKRCP01을 적재합니다.
재료 사전은 사용하지 않습니다. 레시피는 recipes.ingredients_raw 원문을 그대로 임베딩하므로 수량·단위·줄바꿈도 포함됩니다. 냉장고·사용자 선호는 재료명 조합 벡터를 유지합니다.

## 폴더와 테이블

```text
database/
  profiles/
    profiles.sql
    user_ingredient_preferences.sql
    user_ingredient_preferences_embeddings.sql
  fridges/
    fridges.sql
    fridge_members.sql
    fridge_ingredients.sql
    fridge_ingredients_notes.sql
    home_inventory_compat.sql # 기존 앱 재고 뷰·저장 함수 연결
    queries.sql            # 최신 재고와 전체 묶음 메모 조회 예시
  recipes/
    recipes.sql
    recipe_ingredients.sql
    recipe_steps.sql
    recipe_embeddings.sql
    parse_ingredients.py
    import_recipes.py
    embed_vectors.py     # 레시피 원문 임베딩
    refresh_user_vectors.py # 냉장고·선호 재료명 벡터
  bootstrap.sql          # vector 확장, 수정 시각 함수
  triggers.sql           # 수정 시각 및 벡터 무효화
  apply_schema.py        # 의존 순서대로 SQL 실행; 전체를 한 트랜잭션으로 적용
  recreate_fridge_ingredients.py # 재고·메모 백업 후 삭제·재생성; 냉장고 자체는 유지
  _common.py             # 프로젝트 .env 로드·DB 연결
  requirements.txt
  results/               # 원본·실행 통계·검증 결과; 별도 검증 코드는 저장하지 않음
```

## 반드시 추후 수정: 회원가입 / profiles

**현재 profiles는 Auth 미연결 데모 테이블이며 실제 사용자 행은 없습니다.**

- `id`: UUID PK 자리만 생성했습니다. `auth.users(id)` FK와 자동 생성 기본값을 두지 않았습니다.
- `email`: 데모에서는 NULL을 허용합니다. Auth에서 이메일을 가져오거나 동기화하는 코드가 없습니다.
- 회원가입 구현 시 기존 데모 행이 있는지 정리하고 `id → auth.users(id)` FK를 연결해야 합니다.
- 프로필 생성 시 가입한 Auth 사용자 UUID를 그대로 넣고, 이메일은 Auth에서 확정된 값을 서버가 동기화해야 합니다.
- 이메일 가입만 지원한다면 기존 데이터 정리 후 email의 NOT NULL 여부를 결정하세요.
- 회원 탈퇴 시 공유 냉장고 소유권 이전·created_by 등의 FK 처리 정책을 먼저 정해야 합니다.
- 현재 개인/냉장고 테이블은 RLS를 켜고 브라우저 읽기·쓰기를 허용하지 않았습니다. 가입 기능과 함께 본인/활성 구성원 정책 및 서버 API를 구현해야 합니다.
- 레시피 관련 공개 테이블만 SELECT 정책이 있습니다. 익명 사용자에게 쓰기 권한은 없습니다. DB 관리자 연결은 서버·관리 스크립트 전용입니다.

## 설계에서 수정한 부분

1. recipe_id만 recipes(id)에 FK로 연결합니다. embedding_text에는 실제 임베딩에 전달한 recipes.ingredients_raw를 변형 없이 복사합니다. embedding_text 자체에는 FK를 두지 않습니다.
2. recipe_embeddings는 사용자 표의 10개 컬럼만 사용합니다. 레시피용 `ingredients_version`, `embedded_ingredients_version`은 제거했습니다.
3. 냉장고 상태에 NOT NULL / DEFAULT 'empty'를 적용하고 ready의 필수값·버전 일치를 검사합니다.
4. 레시피 재료(recipe_ingredients)는 수량만 있으면 단위 NULL을 허용합니다. 적당량/약간/적당히/조금은 수량 NULL의 단독 단위로 허용합니다. 그 외 단위만 있고 수량이 없는 조합은 거부합니다. 숫자 필드에는 문자열 빈값 검사를 사용하지 않습니다.

## 실행

프로젝트 루트에서 실행하는 예입니다. 환경변수는 다른 수업 폴더가 아닌 **AIO_project2/.env만** 읽습니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r database/requirements.txt

python database/apply_schema.py
python database/recipes/import_recipes.py
python database/recipes/embed_vectors.py --target recipes
```

이번 실행에 설치한 환경은 `/private/tmp/aimeal-db-venv`입니다. 임시 환경이므로 이후에는 위처럼 프로젝트 전용 환경을 만드세요.

필요한 .env 변수:

```dotenv
DATABASE_URL=본인의_Supabase_PostgreSQL_연결문자열
FoodandDrugSafety_API_KEY=본인의_식약처_API키
OPENAI_API_KEY=본인의_OpenAI_API키
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
# OPENAI_LLM_MODEL은 향후 추천 문장 생성용이며 이 DB/임베딩 코드에서는 사용하지 않음
```

최종 확인한 프로젝트 .env의 모델명은 `text-embedding-3-small`입니다.
작업 중에는 모델명 끝부분이 누락되어 아래 옵션으로 명시했으며, 현재는 기본 명령으로도 같은 모델을 사용할 수 있습니다. 이 작업에서 .env를 수정하지는 않았습니다.

```bash
python database/recipes/embed_vectors.py --target recipes --model text-embedding-3-small
```

기본 실행은 같은 모델·입력 규칙의 ready 벡터를 건너뜁니다. `--force`는 다시 OpenAI를 호출하므로 필요한 경우에만 사용하세요.
OpenAI 임베딩은 외부 API이며 API 키와 사용료가 필요합니다. DB의 vector 타입 자체가 임베딩 모델을 실행하는 것은 아닙니다.

## 수업 코드 참조와 핵심 설명

참조한 실제 로컬 파일:

- `/Users/imijeong/Downloads/AIO_4_class/aio02/day33/U2-12_Pgvector_RAG/s2_ingest_wine_pgvector.py`
  - `OpenAIEmbeddings` → `embed_documents(texts)` → `psycopg.connect()` → `register_vector()` → DB 저장 흐름을 참조했습니다.
  - 원본 수업의 와인 데이터셋을 식약처 API로 바꿨습니다. 원본의 DROP TABLE 방식은 사용하지 않습니다.
- `/Users/imijeong/Downloads/AIO_4_class/aio02/day31/U2-10-TextEmbedding_FAISS/s1_embedding_basics.py`
  - `dimensions` 옵션을 명시하는 예제를 참조했습니다. 수업의 256 대신 설계의 384를 사용합니다.

`recipes/embed_vectors.py`의 핵심 호출:

```python
embeddings = OpenAIEmbeddings(
    model=model,
    api_key=required_env('OPENAI_API_KEY'),
    dimensions=384,
)
vectors = embeddings.embed_documents(texts)
```

`embed_documents()`에서 재료명 문장들을 OpenAI 서버에 보내 숫자 벡터를 받습니다. API 키는 이 요청의 인증·과금에 사용됩니다.
입력문은 recipes에서 가져온 ingredients_raw이며 strip·정렬·분리·치환하지 않습니다. check_embedding_ctx_length=False로 라이브러리의 문서 분할/벡터 평균을 사용하지 않습니다. 반환값은 길이 384, 유한한 숫자, 0이 아닌 벡터인지 검사한 후 DB에 저장합니다.

## 식약처 적재 방식

- 공식 원본: https://www.foodsafetykorea.go.kr/api/newDatasetDetail.do?svc_no=COOKRCP01
- HTTPS API를 1,000개씩 페이지 조회하고 total_count / 수집 수 / 고유 RCP_SEQ 수가 일치해야 저장합니다.
- recipes는 source_recipe_id 기준 upsert합니다. 내부 UUID는 최초 수입 시 결정적으로 생성하고, 기존 UUID가 있으면 유지합니다.
- source_hashtag, 소·대 이미지, 영양정보 등은 원본 필드와 대응시킵니다. 전체 응답 한 건은 raw_payload에도 보존합니다.
- 숫자 공백은 NULL입니다. 영양값을 임의로 0이나 100g 기준으로 바꾸지 않습니다.
- MANUAL01~20과 같은 번호의 MANUAL_IMG01~20을 recipe_steps에 저장합니다. 중간 빈 단계는 건너뛰되 번호를 당기지 않습니다.
- 재료는 괄호 밖 쉼표·줄바꿈을 기준으로 나누고 재료명/수량 표기를 추출합니다. 원문 전체는 raw_text, 한 재료의 원문은 raw_ingredient에 보존합니다.
- 1/2, 1½ 같은 분수는 소수점 3자리로 반올림합니다. 원래 분수는 원문에 남습니다. ver1/ver2는 같은 분량의 대체 표기이며 서로 더하지 않습니다.
- 범위 수량은 사용자 지정 규칙에 따라 앞 숫자(하한)를 저장합니다. 단위가 없으면 수량만 저장합니다. 재료명이 모호한 파생 행은 검토 목록에 남기며, 레시피 원문 임베딩에는 영향을 주지 않습니다.
- 재료 분리 검토 결과는 화면·부족 재료 설명 등에 사용할 파생 데이터입니다. 레시피 벡터 입력에는 이 분리 결과를 사용하지 않습니다. 검토 목록은 원문 기반 임베딩과 별도로 유지합니다.
- 같은 원본으로 재실행해도 레시피·재료·단계가 중복 추가되지 않습니다. 변경된 파생 필드는 동기화되므로 원본 수입 테이블에 수동으로 적은 값은 별도 관리하는 편이 좋습니다.

## 벡터·백그라운드 처리

- 레시피: recipes.ingredients_raw 문자열 전체를 그대로 사용합니다. recipe_ingredients를 조회·병합하지 않습니다. 레시피 하나당 문서 하나/벡터 하나이며, 64개 레시피를 한 배치로 제출합니다.
- 냉장고: fridge_ingredients_current에서 묶음별 최신 기록을 먼저 고른 뒤 is_available=true인 재료명만 중복 제거·정렬해 포함합니다. 과거 이력 전체를 조회하지 않습니다.
- 선호: preference='like'인 재료명만 포함합니다. dislike/exclude/알레르기는 벡터에 섞지 않고 추천 시 별도로 검사합니다.
- 냉장고·선호만 기존 재료명 변경 트리거/버전을 유지합니다. 레시피의 재료 행별 버전 증가 트리거와 함수는 삭제했습니다. recipe_ingredients 행 변경은 레시피 벡터를 변경하지 않습니다.
- 레시피는 API 호출 전의 원문과 저장 직전 원문이 같을 때만 결과를 저장합니다. 원문 행을 잠그는 시간은 DB 저장 시점으로 제한합니다. 냉장고·선호는 기존 목록 버전으로 보호합니다.
- 레시피의 ready에는 벡터·입력문·모델·입력 규칙·생성 시각만 필요합니다. 버전 숫자는 없습니다. 원문 일치 여부를 직접 비교합니다. 냉장고·선호는 반영 버전 검사도 유지합니다.
- 실제 주기 실행/앱 작업자는 아직 연결하지 않았습니다. 재고 화면은 저장 응답 후 바로 표시하고, 아래 명령을 별도 작업자로 호출하도록 앱과 연결해야 합니다.

```bash
python database/recipes/embed_vectors.py --target fridges --model text-embedding-3-small
python database/recipes/embed_vectors.py --target preferences --model text-embedding-3-small
```

추천 검색 벡터도 같은 모델·384차원으로 만드세요. 개인 요청 문장은 공동 냉장고 캐시에 저장하지 않습니다.
검색에는 활성 레시피·활성 벡터·ready·동일 모델·차원을 적용하고, 레시피의 입력 규칙 버전은 recipes_ingredients_raw_v1인지 확인합니다. 반드시 e.embedding_text IS NOT DISTINCT FROM r.ingredients_raw 조건도 추가합니다. RLS 조회 정책에도 원문 일치 검사를 적용했습니다. 냉장고/선호와 레시피는 입력 구성 방식이 다르므로 전처리 버전 문자열이 서로 같아야 하는 것은 아닙니다. 코사인 거리 `<=>`로 정렬합니다.
유사도는 `1 - 거리`이며, 조리 가능 확률이나 수량 충족 여부를 뜻하지 않습니다.

## 결과 파일

- `results/import_summary.json`: API 전체 수·수집 수·원본 저장 수·파생 행 수·검토 대상 수.
- `results/mfds_source.json`: 이번에 실제 수집한 API row 배열. 인증키는 포함하지 않습니다.
- `results/ingredient_review.csv`: 정상 처리 행까지 포함한 전체 재료 확인 목록. 엑셀에서 review_required=True만 필터하면 남은 검토 항목을 볼 수 있습니다.
- `results/embedding_recipes_summary.json`: OpenAI 임베딩 실행 결과.
- `results/validation_report.json`, `results/validation_report.md`: DB 원본 필드·단계·재료·벡터 검증 결과.
- `results/transaction_checks.json`: 롤백한 트랜잭션으로 확인한 버전 갱신·중복/오래된 결과 차단 결과.
- `results/mapping_samples.json`: 실제 원본과 저장값 대응 예시.

검증 코드는 파일로 남기지 않고 실행 결과만 저장했습니다. 구조·원본 매핑 검증과 재료 분해의 의미적 정확성은 구분합니다.
규칙 기반 재료 추출은 모든 비정형 원문의 의미를 보장하지 않으므로 검토 CSV를 확인한 뒤 필요하면 파생 재료명을 수정하세요. 파생 재료명만 수정하면 레시피 원문 벡터는 다시 생성하지 않습니다. recipes.ingredients_raw 자체를 수정한 경우에만 다음 실행에서 원문 벡터를 갱신합니다.

SQL의 CREATE TABLE IF NOT EXISTS는 이미 존재하는 다른 구조를 자동 변경하는 마이그레이션이 아닙니다.
이번에는 public에 기존 테이블이 없는 것을 확인한 뒤 생성했습니다. 인증키·DB 비밀번호·.env는 Git에 올리지 마세요.

## 원문 기반 재생성 결과

- recipe_embeddings만 삭제·재생성했습니다. 원본 recipes, recipe_ingredients, recipe_steps는 유지했습니다.
- 기존 레시피별 버전 컬럼 2개·재료 행별 버전 트리거·기존 레시피명 조합 임베딩 코드는 제거/교체했습니다.
- 코드 핵심: `texts = [raw for _, raw in batch]` → `embed_documents(texts)` → 같은 raw를 embedding_text에 저장합니다.
- 원문이 비었거나 기호뿐인 4건은 임베딩하지 않습니다. 원문이 정상인 나머지 레시피만 새로 생성합니다.
- 동일 원문·모델·입력 규칙의 ready 벡터는 재실행 시 건너뜁니다. 원문이 바뀌면 다음 실행에서 다시 생성합니다.
- 원문 업데이트 자동 작업자는 아직 없으며, 임포트 또는 스크립트 실행으로 갱신합니다.
- 이전 방식의 결과 보고서는 results/history_before_raw_*에 보관했습니다. 최신 결과는 results/raw_embedding_validation.json 및 results/validation_report.md를 보세요.

## 재료 전처리 규칙 갱신 (2026.12.08)

현재 DB의 recipes.ingredients_raw를 기준으로 재료 테이블만 다시 적재하려면 다음 명령을 사용합니다. API 원본 재호출·임베딩 재생성은 하지 않습니다.

```bash
python database/recipes/import_recipes.py --ingredients-only
```

- 수량/단위 제약 변경 SQL은 recipes/migrate_ingredient_units.sql이며 위 명령에서 함께 적용합니다. apply_schema.py의 실행 순서에도 포함했습니다.
- Ts / ts는 대소문자를 구분해 그대로 저장합니다. cm, 봉, 장, g, 단, 캔 등 단위를 추가로 처리합니다.
- 수량만 있는 배즙 37.5는 37.500 / NULL로, 후추적당량은 NULL / 적당량으로 저장합니다.
- `[` 그룹 시작, 괄호 밖 쉼표·세미콜론·마침표, 수량 뒤 새 재료 시작으로 분리합니다. 소수점과 괄호 안 쉼표는 유지합니다.
- `흰후춧가루 0.1g레몬즙 5g`, `물 17g 황설탕 7g`도 두 재료로 분리합니다.
- 그룹명 소스1/2/3·재료 1인분·속재료를 제거합니다. 육수와 수량 없는 주먹밥은 재료로 보존합니다.
- 2가지색 파프리카는 파프리카, 3가지색 소면은 사용자 지정 총량인 소면 75g으로 정리합니다. 원문의 각 25g씩 3색과 대응합니다.
- 2배 양조식초 / 3배 식초의 숫자는 이름에 남기고 뒤 수량만 추출합니다.
- 양파 1cm 정사각형 14g은 양파 / 14g으로 저장합니다. 정사각형 앞의 크기 설명은 재료명에서 제외합니다.
- 통조림 연어(1캔=130g)는 1/캔 + 130/g, 통조림 홀토마토(2캔=822g)는 2/캔 + 822/g으로 저장합니다.
- 마늘(6~7쪽)은 6/쪽, 방울토마토(6~7개=50g)는 6/개 + 50/g으로 저장합니다. 하한 적용 사실은 applied_rules에 남깁니다.
- 괄호 속 배합/세부 배분과 가로×세로 규격은 원문에 남기며, 같은 분량의 두 번째 표기와 혼동하지 않습니다.
- 포도씨유, 12g처럼 이름과 수량 사이 잘못 들어간 쉼표와 원문의 미완결 괄호도 가능한 범위에서 복구합니다. 이름이 없는 단독 10g은 임의로 재료를 만들지 않습니다.

CSV에는 source_recipe_id, recipe_title, ingredient_name, raw_ingredient, quantity_ver1, unit_code_ver1, quantity_ver2, unit_code_ver2, ingredient_id, use_yn과 함께 다음 정보를 저장합니다.

- review_required: 추가 확인 필요 여부
- reason: 확인이 필요한 이유
- applied_rules: 범위 하한·이름 정리 등 적용한 규칙

이전 CSV는 results/history_before_ingredient_rules_*에 보관했습니다. 최신 재적재·검증 통계는 ingredient_reprocess_summary.json 및 ingredient_reprocess_validation.json을 확인하세요. 기존 import_summary.json은 마지막 전체 API 수집 당시의 통계입니다.


## 냉장고 재고 이력으로 변경 (2026-12-08)

`fridges`, `fridge_ingredients`를 비어 있는 상태에서 삭제·재생성했습니다. `fridge_members`는 유지하고 외래키만 재연결했습니다. 레시피·프로필 테이블의 데이터는 변경하지 않았습니다.

- `fridge_ingredients`는 현재 상태 테이블이 아니라 추가 전용 이력입니다. UPDATE/DELETE는 트리거가 거부합니다. 보관방법이나 소비기한 수정도 새 행을 추가합니다. 메모는 별도 테이블에서 작성·수정합니다. 이력이 있는 냉장고는 일반 DELETE 대신 fridges.use_yn=false로 비활성화합니다.
- 새 구매·보관 묶음에는 새 `lot_id` UUID를 발급합니다. 해당 묶음 소비·정보 수정은 같은 lot_id를 사용합니다. 같은 재료의 추가 구매도 별도 묶음으로 만들면 소비기한을 따로 관리할 수 있습니다.
- `quantity`: 이번 증감량입니다. 구매 +6, 소비 -2, 보관방법·소비기한만 수정 0. 처음 수량을 모르면 NULL입니다. 수량 NULL·단위 NULL인 묶음의 정보 수정도 quantity=NULL로 기록합니다.
- `total_quantity`: 트리거가 같은 냉장고·묶음의 직전 잔액에 quantity를 더해 저장합니다. 클라이언트 입력값은 무시하며 음수 잔액은 거부합니다. 미상 잔액에 숫자를 더해도 NULL을 유지합니다. 정확한 수량을 처음 등록하려면 기존 미상 묶음을 보유 종료하고 새 묶음에 등록합니다.
- `unit`: 숫자 증감량 또는 잔액이 있으면 필수입니다. 같은 묶음의 단위를 변경할 수 없습니다. 다른 단위의 묶음은 변환 없이 합산하지 않습니다.
- `use_by_date`: DATE, NULL·과거 날짜 허용. `storage_method`: 냉동보관/냉장보관/실온보관 중 필수 선택, 기본값 없음. 재고 테이블의 notes는 제거했습니다.
- 각 행은 해당 기록 시점의 전체 정보입니다. 소비·보관정보 수정 시 최신 행의 ingredient_name/display_name/unit/storage_method/use_by_date를 복사하고 변경할 항목만 바꿔 INSERT하세요. NULL을 보내면 해당 정보가 NULL인 새 상태가 됩니다.
- `created_by`, `created_at`은 이번 기록의 작성자·시각입니다. `updated_by`, `updated_at`, 기존 UNIQUE(fridge_id,ingredient_name)은 제거했습니다.
- `record_no`는 최신 기록을 판별합니다. identity 값이 잠금 대기 중 역전되지 않도록 냉장고 잠금 후 최종 번호를 할당합니다. 연속 번호가 아니며 번호 사이에 간격이 생기는 것은 정상입니다.
- 동일 냉장고의 입력은 부모 행 잠금으로 직렬화하므로 동시 소비가 이전 잔액을 중복 사용하지 않습니다.

현재 재고 조회:

```sql
-- 최신 행부터 선택한 뷰에서 보유 여부를 필터링합니다.
SELECT * FROM public.fridge_ingredients_current
WHERE fridge_id = :fridge_id AND is_available = true;

-- 화면에 같은 재료·같은 단위의 총 수량을 표시합니다.
-- NULL 잔액이 하나라도 있으면 정확한 합계를 알 수 없으므로 NULL입니다.
SELECT ingredient_name, unit,
       CASE WHEN count(*) = count(total_quantity)
            THEN sum(total_quantity) ELSE NULL END AS total_quantity
FROM public.fridge_ingredients_current
WHERE fridge_id = :fridge_id AND is_available = true
GROUP BY ingredient_name, unit;
```

`fridge_ingredients_current`는 호출자의 RLS를 따르는 security_invoker 뷰입니다. 현재 Auth 미구현으로 브라우저 권한은 열지 않았습니다. 서버 관리 연결에서 사용합니다.

`fridges`의 기존 컬럼은 유지했습니다. 현재 보유 재료명 집합이 바뀔 때만 ingredients_version을 증가시킵니다. 동일 재료의 추가 구매, 일부 소비, 메모·소비기한 변경에는 벡터를 유지합니다. 마지막 묶음을 다 쓰면 이름이 제거되어 pending, 재료 전체가 사라지면 empty로 바꾸고 벡터 생성 정보를 비웁니다. 실제 벡터 생성은 기존 refresh_user_vectors.py를 명시 실행하며, 트리거는 OpenAI를 호출하지 않습니다.

```bash
# 이미 생성된 테이블에 CREATE IF NOT EXISTS만 실행하면 기존 구조가 바뀌지 않습니다.
# 아래 명령은 기존 재고·메모를 백업한 뒤 삭제·재생성합니다.
# 기존 재고는 자동 복원하지 않습니다. 계정·냉장고·구성원·레시피는 유지합니다.
python database/recreate_fridge_ingredients.py
```

검증 결과는 `results/fridge_recreation_validation.json`에 저장했습니다. 검증 코드는 프로젝트에 추가하지 않았고 임시 데이터는 제거했습니다. 과거 notes 전용 검증 등은 당시 구조에 대한 기록이며, 보관방법·별도 메모까지 반영한 최신 구조 검증은 아래 2026-12-09 결과를 기준으로 확인하세요.


## 보관방법·별도 메모 최신안 (2026-12-09)

- `fridges/fridge_ingredients.sql`: 기존 notes 컬럼 제거, storage_method 필수·3가지 값 제한, UNIQUE(id,fridge_id) 추가. 기존 수량 증감·잔액·보유 여부 제약은 유지합니다.
- `fridges/fridge_ingredients_notes.sql`: 메모 여러 개를 저장합니다. id는 메모 자체 ID, ingredient_id는 연결한 재고 이력 ID입니다. 내용은 필수·빈 문자열 금지·500자 이내이며, (ingredient_id,fridge_id) 복합 FK로 다른 냉장고 재료에 연결하는 것을 막습니다. updated_at은 기존 타임스탬프 트리거로 갱신합니다.
- `lot_id`는 여러 재료를 한꺼번에 등록한 그룹이 아닙니다. 같이 산 대파와 우유는 서로 다른 lot_id를 발급합니다. 동일 대파 묶음의 소비·보관 변경만 기존 lot_id를 유지합니다.
- 메모 조회는 `fridge_ingredients_notes_by_lot` 뷰에서 **fridge_id와 lot_id**를 함께 필터링합니다. 해당 뷰가 메모 → 원래 재료 기록 → lot_id를 연결합니다. 최신 기록 ID로만 필터링하지 않습니다.
- `fridges/queries.sql`의 첫 쿼리는 묶음별 최신 재고에 과거·최신 기록의 메모 전체를 JSON 배열로 붙입니다. 대파 A에 작성한 메모가 보관 변경 후 최신 C에도 표시되며 우유에는 섞이지 않습니다.
- 메모 등록·수정·삭제는 메모 테이블에서 처리합니다. 재고 기록이나 벡터 버전을 변경하지 않습니다.
- `home_inventory_compat.sql`은 기존 aimeal_home.inventory 뷰와 저장 트리거를 새 테이블에 연결합니다. 조회 시 같은 묶음의 여러 메모를 줄바꿈으로 표시합니다. 구형 inventory.notes 입력의 변경은 새 메모 추가로 처리하며, 기존 메모 개별 수정·삭제는 별도 메모 테이블에서 수행합니다.
- **신규 재료 등록 시 storage_method를 반드시 전달해야 합니다.** 기본값으로 임의 지정하지 않습니다. 기존 화면·서버가 해당 필드를 보내지 않는 경우 보관방법 선택과 전달을 연결해야 합니다. 이번 변경 범위는 DB·생성 코드이며 프런트엔드는 변경하지 않았습니다.
- 신규 메모 테이블은 RLS를 활성화하고 일반 클라이언트 접근을 열지 않았습니다. 기존 서버의 관리 연결에서 사용하며, 메모 API 연결 시 활성 냉장고 구성원 확인·작성자 수정/삭제 검사를 적용해야 합니다. Auth 토큰으로 직접 접근할 때에는 부모 재고 테이블을 포함한 RLS 정책 연결도 필요합니다.

이번 재생성은 기존 재고 기록 1건을 results/fridge_inventory_before_20261209_152419.json에 백업한 뒤 비웠습니다. 기존 계정 2건, 냉장고 1건, 구성원 1건과 모든 레시피 데이터를 유지했습니다. 재고가 비워진 냉장고는 벡터 캐시도 empty로 초기화했습니다. 백업 파일은 로컬에 보관하고 Git에서는 제외합니다.

`results/fridge_inventory_notes_validation.json`: 31개 검증 통과, 실패 0. 보관 변경 후 메모 유지·우유/별도 구매 묶음 분리·복합 FK·메모 길이·벡터 유지·앱용 DB 뷰 연결을 확인했습니다. 검증 데이터는 롤백했으며 별도 검증 소스는 프로젝트에 추가하지 않았습니다. 임베딩 API 호출은 0회입니다.
