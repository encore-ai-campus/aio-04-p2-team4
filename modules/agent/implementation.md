# 단일 조회 Agent 구현·검증 보고서

2026-12-13 기준. 이미 적용된 실행기를 재사용하고, 재료명 확인 답변 처리·State·시간 한도·스트리밍 취소를 보강했다. 앞서 연결한 가계부 읽기는 유지한다. 쓰기 Tool, 새 프레임워크, DB 테이블, SQL 변경은 없다.

## 최종 흐름

```mermaid
flowchart TD
    API[기존 FastAPI·인증·냉장고 권한] --> Prepare[prepare_node: 요청별 State]
    Prepare --> Decide[decide_node: State·Observation으로 행동 선택]
    Decide --> Execute[execute_node: 입력·권한·한도 확인 후 Tool 실행]
    Execute --> Observe[observe_node: 성공·실패 반영]
    Observe --> Validate[validate_node: 형식·정책 메타데이터 검증]
    Validate --> Decide
    Decide --> Finish[정상 응답·추가 질문·오류로 종료]
    Finish --> Adapter[기존 API 응답·SSE·메시지 저장]
```

모든 Node는 하나의 `runner.run()`과 동일 State를 사용한다. 별도 Agent나 페르소나가 아니다. 단일 기능이 정해진 API와 일반 레시피 요청은 해당 Tool을 바로 선택해 불필요한 모델 호출을 하지 않는다. 복합 조회의 다음 Tool은 기존 `shared.llm.choose_tool`로 선택한다. 재료명 확인 답변은 같은 공통 호출 코드의 `ask_json`으로 교정 관계만 추출한다. 기존 모델 설정과 공통 LLM 코드는 그대로다.

## 파일별 책임

| 파일 | 역할 |
|---|---|
| `state.py` | 요청 컨텍스트·State·Action·Observation·한도 타입 |
| `nodes.py` | 준비·행동 결정·실행·Observation·검증, 제한 재시도 |
| `tools.py` | 읽기 허용 목록, Pydantic 입력·출력 검증, 얇은 래퍼 |
| `runner.py` | 단일 반복 실행·종료·개인정보 없는 실행 로그 |
| `entrypoints.py` | 기존 API·홈 응답 호환, 쓰기 요청 기존 경로 유지 |
| `clarification.py` | 기존 대화의 질문·원래 요청 복원, 명시적 재료명 교정·사전 확인 |
| `modules/home/ai.py` | 동일 대화 조회 SQL을 원문 행으로 읽는 선택 인자 추가 |
| `modules/home/streaming.py` | meta·중지 가능한 작업 등록 후 실행, 다음 호출 전 취소 검사 |
| `modules/home/api.py`, `transport.py` | 앞서 적용된 Agent 입구·취소 연결 유지 |
| `modules/fridge/router.py`, `modules/recipes/router.py`, `modules/budget/router.py` | 앞서 적용된 기존 API 읽기 연결 유지 |
| `tests/test_single_read_agent.py` | 기본 실행·API·권한·격리·한도 검사 |
| `tests/test_agent_followup.py` | 추가 질문·조건 보존·SSE·재시도·세 가지 통제 시연 |

기존 추천 서비스·추천 SQL·프로필 조건·공통 모델·프론트엔드 코드·DB는 변경하지 않는다.

## State 필드: 타입·생성·사용 Node

모든 필드는 요청 메모리에서만 유지한다. 입구는 `entrypoints.py`, 실행기는 `runner.py`를 뜻한다.

| 필드·타입 | 생성·수정 | 사용 |
|---|---|---|
| `run_id: str` | State 생성, UUID | 실행 로그 |
| `context: RequestContext` | 인증된 서버 입구, 불변 | Tool 권한·냉장고 검증 |
| `message: str` | 입구 | 행동 결정·교정 해석 |
| `required_tools: tuple[ToolName,...]` | 입구의 보수적 읽기 분류 | 준비·미완료 계산·실행 허용 목록 |
| `intent: str \| None` | 준비 | 상태 확인 |
| `effective_message: str \| None` | 준비·사전 결과 검증 | 기존 추천 서비스 입력 |
| `pending_clarification: RecipeClarification \| None` | 입구, 기존 대화 복원 | 판단·사전 Tool·질문 응답 |
| `constraints: dict` | 입구 | 호출자 개수 제한 검증 |
| `required_ingredient_inputs: tuple[str,...]` | 추천 결과 검증 | 지정 재료 원문 상태 확인 |
| `required_ingredient_names: tuple[str,...]` | 추천 결과 검증 | 지정 표준명 상태 확인 |
| `required_ingredient_ids: tuple[str,...] \| None` | 서비스가 반환하면 검증 단계 | 지정 ID 상태 확인 |
| `actual_inventory_names: tuple[str,...]` | 재고·추천 결과 검증 | 보유명 상태 확인 |
| `search_input_names: tuple[str,...]` | 추천 결과 검증 | 보유명·지정명의 중복 없는 입력명 기록 |
| `missing_fields: tuple[str,...]` | 판단·검증 | 질문 후 종료 |
| `unrecognized_inputs`, `unrecognized_requested_inputs`, `ambiguous_requested_inputs: tuple[str,...]` | 추천 결과 검증 | 기존 서비스의 미인식 구분 유지 |
| `action: Action \| None` | 행동 결정 | 실행·동일 인자 재시도 |
| `validated_arguments: dict \| None` | 실행, Pydantic 검증 | Tool 호출 |
| `observations: list[Observation]` | Observation 반영·검증 | 다음 행동·검증·종료 |
| `results: dict[ToolName,Any]` | 검증 성공 | 미완료 계산·기존 응답 조립 |
| `attempts: dict`, `tool_count: int`, `decision_count: int` | 실행·판단 | 재시도·한도 검사 |
| `limits: Limits`, `started: float`, `remaining_seconds: float` 계산 속성 | 생성·단조 시계 | 실행 전후·재시도 한도 |
| `phase: Phase`, `trace: list[dict]` | 각 Node | 안전한 실행 로그 |
| `clarification: str \| None` | 판단·검증 | 질문 후 종료 |
| `decision_engine: str` | 판단 | 기존 응답의 engine |
| `cancelled: Callable[[],bool]` | 서버 입구 | 단계 전후 취소 확인 |
| `error: dict \| None`, `stop_reason: str \| None` | 실행기 | 실패·종료 상태 |
| `final_response: Any` | 종료 어댑터 | 기존 공개 API 반환 |

대화 참조는 `context.conversation_id`와 `RecipeClarification.source_message`에 둔다. 재료 ID 합집합은 기존 SQL 내부 책임이다. 서비스가 공개하지 않는 ID를 얻으려고 추가 조회하지 않으며 해당 State 필드는 `None`이다. `search_input_names`는 상태 확인용 이름이고 ID 기반 계산을 대체하지 않는다. 인증 ID를 모델이 생성·변경할 수 없다.

## Node와 Tool

준비 Node는 요청 State와 허용 Tool 구성을 확인한다. 판단 Node만 다음 행동을 선택한다. 실행 Node는 허용 목록·입력·권한·한도를 확인한다. Observation Node는 결과를 반영한다. 검증 Node는 형식·냉장고 범위·개수·보유율 메타데이터·카드 ID를 확인한다. 종료 어댑터는 기존 응답으로 변환한다.

| Tool | 입력 타입 | 기존 함수·출력 | 권한·성격 |
|---|---|---|---|
| `inventory_read` | `InventoryArguments(name?: str)` | `store().all()` → 재고 목록, 이름 필터는 기존 `canonical_names()` 재사용 | 서버 냉장고의 기존 구성원 검사, 읽기 |
| `ingredient_lookup` | `IngredientArguments(replacements: list[Replacement])` | 기존 `modules.receipt.fridge_names.canonical_names()` → `IngredientLookupResult` | 구성원 검사, 확인 답변에서만 읽기 |
| `recipe_recommend` | `NoArguments` | 기존 `recommend()` 또는 홈 provider → 기존 추천 dict | 기존 서비스 인증·구성원 검사, 읽기 |
| `budget_read` | `BudgetArguments(period?,anchor?,focus?)` | 기존 `_report()`·`build_report()` → 기존 보고서 | 기존 구성원 검사, 앞서 연결한 읽기 유지 |

모든 입력은 알 수 없는 필드를 금지한다. 모델 인자로 사용자 ID·냉장고 ID·SQL을 받지 않는다. 상세 화면은 기존 카드 링크·상세 API를 그대로 사용하므로 별도 Tool을 만들지 않는다. 일반 추천에서는 서비스 내부 사전 조회를 추가로 중복 호출하지 않는다.

내부 공통 `Observation`은 Tool·상태·기존 데이터·오류 코드·재시도 가능·검증 여부를 갖는다. 상태는 `ok/empty/needs_input/error`다. State·Observation을 공개 API에 새 응답 구조로 노출하지 않는다.

정확한 재료 포함·알레르기·프로필 조건은 기존 SQL·서비스가 처리한다. Agent 검증은 반환된 형식·정책 메타데이터를 검사하며 SQL을 복제하거나 사용자 조건을 완화하지 않는다. 추천 서비스의 75%/40%·일반 20개·지정 10개·최종 대체 5개·안내 문구·정렬은 그대로다.

## 이전 Observation에 따른 다음 행동

1. 추천 결과가 정보 부족이면 질문 후 종료한다. 같은 실행에서 추측 검색하지 않는다.
2. 다음 답변에서는 동일 사용자·냉장고·대화의 기존 질문과 원래 요청을 복원한다. 모델은 사용자 답변에 실제 있는 교정명만 추출한다.
3. 사전 Tool에서 모든 미확인 재료가 확인되면 원래 요청의 해당 이름만 교정하고 기존 추천을 한 번 호출한다. 알려진 다른 재료·제외 조건·AND는 유지한다.
4. 일부만 확인되거나 정상 재료까지 바꾸려 하면 질문 후 종료한다. 일반 냉장고 재료의 미인식 입력에는 새 질문을 강제하지 않는다.
5. 일시적 읽기 오류이면 동일 인자로 최대 1회 재시도한다. 권한 실패·잘못된 형식·정책 위반은 실패로 종료한다.
6. 정상 빈 결과는 기존 서비스의 결과 없음·대체 안내를 사용한다. 오류를 빈 결과로 바꾸지 않는다.

## 한도·취소·저장

- 기본 Tool 4회, 판단 4회, 일시적 읽기 재시도 1회, 전체 85초. 기존 스트리밍 90초 감시보다 짧다.
- 일반 읽기 재시도는 최소 20초가 남아야 시작한다. 재료 교정 해석도 최소 12초가 필요하다.
- 기존 DB·API Timeout을 유지한다. 공통 LLM의 공급자 fallback 위에 Agent LLM 재시도를 추가하지 않는다. 추천 Tool 전체는 외부 호출을 포함하므로 Agent에서 재시도하지 않아 중첩 호출을 막는다.
- SSE meta와 중지 가능한 작업 등록 후 Agent를 시작한다. 각 단계·다음 Tool·기존 처리기로 넘어가기 전 취소를 확인한다.
- 이미 진행 중인 동기 DB·LLM 호출을 강제로 끊는 장치는 추가하지 않았다. 반환 후 한도·취소를 확인하며 다음 Tool은 시작하지 않는다. 85초도 단계 경계에서 검사하는 한도다.
- 기존 `ChatJob.finish()`와 `stop()` 본문은 그대로다. 메시지 저장·재고 반영·요청 중복 방지 책임도 유지한다. Agent 읽기 결과를 기존 재고 계획기로 다시 넘기지 않는다.
- 추가 질문은 실행을 종료한다. 다음 답변은 기존 최근 20개 메시지로 이어간다. 원래 요청을 찾지 못하면 전체 조건을 다시 묻는다. 새 State 영속 저장·서버 재시작 후 복구를 보장하지 않는다.
- 별도 레시피 API에는 기존 계약상 대화 ID가 없다. 기존 확인 안내를 유지하며 완전한 수정 요청으로 재검색한다. 홈 채팅처럼 다음 짧은 답변을 자동 복원한다고 가정하지 않는다.
- 쓰기·장보기·영수증 등 범위 밖 요청은 기존 처리 경로를 유지한다.

## 세 가지 통제 시연

모델·서비스 응답·일시 오류를 통제한 검사다. 가짜 추천 제목을 실제 DB 결과로 보고하지 않는다.

| 사례 | 실행 기록 요약 | 검증 |
|---|---|---|
| 정상 | `recipe_recommend(1) → observe:ok → validate:true → completed` | 기존 추천 1회, 검증한 카드 반환 |
| 정보 부족·답변 | `recipe_recommend → needs_input → 종료`, 다음 답변 `ingredient_lookup → ok → recipe_recommend → completed` | 전복·새우 제외 유지, 미확인 이름만 청경채로 교정, AND 유지 |
| 일시 오류 | `inventory_read(1) → error → retry_same_read_after_observation → inventory_read(2) → validate:true → completed` | 통제된 연결 오류 뒤 같은 인자로 1회 재시도 |

`tests/test_agent_followup.py`에서 모두 실행한다. 추가로 복수 미확인 재료의 부분 교정·정상 재료 변경 시도·답변에 없는 교정명·이력 누락·시간 부족·취소·meta 선전송·중첩 재시도 방지를 검사한다.

```powershell
python -m pytest --import-mode=importlib -p no:cacheprovider tests/test_agent_followup.py -k demo -s --log-cli-level=INFO -q
```

로컬 시연 원본은 `.cache/agent-demo.log`다. 운영 로그는 `aimeal.agent` 이름으로 서버 터미널에 출력된다. run ID·단계·행동·Tool·상태·짧은 이유 코드·시도 횟수·숫자/불리언 요약만 남긴다. 키·토큰·원문·재료명·긴 추론은 기록하지 않는다.

## 검증 결과

- Agent·추천·프로필·영수증 활동·세션·홈 및 읽기 전용 SQL: **235 통과, 18 건너뜀**. 별도 테스트 DB/브라우저가 필요한 검사는 건너뛰었다.
- Agent 전용은 기존 29개와 추가 18개다. 위 세 시연도 통과 검사에 포함된다.
- 실제 Supabase 읽기: 재고 6건·일반 추천 2건·가계부 보고서, 타 사용자 요청 3종 모두 기존 404 차단.
- smoke와 SQL 검사 연결에 `SET TRANSACTION READ ONLY`를 명시했다. 냉장고·재고·활동·지출 해시와 매핑 수가 전후 동일했다. 유료 모델 호출은 하지 않았다.
- 기존 SQL CTE fixture로 동의어·중복·기본 양념·정확한 경계·75% 후보 3/4개·대체 검색·지정 AND·프로필 조건을 검증했다. 저장 데이터를 변경하지 않았다.
- 기존 UI JavaScript 검사 통과: 로딩·빈 결과·서버/네트워크 오류·대체 안내·지정 재료·확인 질문·상세 링크.
- 소스 비교: 기존 어댑터 7개 파일의 SQL 문자열이 HEAD와 같고, `ChatJob.finish/stop` AST가 같다. 추천 서비스·저장소·프로필·공통 LLM 코드는 수정하지 않았다.
- `pyflakes modules/agent modules/home/streaming.py` 통과.

실제 브라우저와 유료 모델을 이용한 모든 자연어 표현의 종단 간 수동 검증은 하지 않았다. 통제 시연과 실제 DB 조회 결과를 구분한다.

다음 쓰기 연결은 별도 범위다. 재고·장보기·거래·영수증 Tool을 추가할 때 기존 확인 토큰·트랜잭션·활동 기록·중복 방지 키를 재사용해야 한다. 현재는 연결하지 않았다.
