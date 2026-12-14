# Single read Agent

2026-12-13 보강 내용·State 전체 표·실행 기록·최신 검증 결과는 [implementation.md](implementation.md)를 기준으로 확인합니다. 아래는 최초 연결 구조 설명입니다.

이후 사용자 흐름 점검·회귀 수정·실제 읽기/격리 UI 검증 결과는 [사용자 흐름 점검 보고서](../../docs/user-flow-audit-20261213.md)를 참고합니다.

LangGraph 없이 하나의 요청별 State와 하나의 실행기를 사용합니다. 세 조회 Tool과 재료 확인용 Tool을 연결하며 기존 쓰기 기능은 기존 경로를 사용합니다. API URL, 요청/응답 모델, OpenAI 설정, SQL과 DB 구조를 변경하지 않습니다.

## 실제 실행 흐름

```mermaid
flowchart TD
    API[기존 FastAPI와 인증] --> State[요청별 AgentState]
    State --> Decide[decide_node: 다음 행동 선택]
    Decide --> Execute[execute_node: 허용 Tool 실행]
    Execute --> Observe[observe_node: Observation 반영]
    Observe --> Validate[validate_node: 결과 검증]
    Validate --> Decide
    Decide --> Finish[검증 완료 또는 추가 입력 필요 시 종료]
    Finish --> Adapter[기존 API 응답으로 변환]
```

| 요소 | 실제 파일과 역할 |
|---|---|
| State 타입 | `state.py`: RequestContext, AgentState, Action, Observation, Limits, Phase, ToolName |
| 상태 준비 | `nodes.py: prepare_node`: 실행할 조회 범위를 확인하고 이번 요청의 State 준비 기록 |
| 다음 행동 | `nodes.py: decide_node`: 현재 State의 미완료 조회와 이전 Observation을 모델에 전달해 다음 Tool 선택 |
| Action 실행 | `execute_node`: 허용 목록·인자·권한·횟수를 확인한 뒤 실제 서비스 호출 |
| Observation | `observe_node`: 성공·빈 결과·추가 입력·실패를 공통 State에 반영 |
| 결과 검증 | `validate_node`와 `tools.py`: 결과 형식, 냉장고 범위, 추천 개수·보유율·카드 ID, 읽기 전용 가계부 응답 검증 |
| 반복·종료 | `runner.py`: 미완료 조회가 있으면 재판단, 전부 검증되면 종료. 기존 재료 확인 요청도 종료 조건 |
| 호환 연결 | `entrypoints.py`: 기존 서비스 호출과 기존 응답 형식 조립 |

## 허용 Tool

| Tool | 내부 호출 | 데이터 변경 |
|---|---|---|
| `inventory_read` | 기존 냉장고 `store().all()`, 재료명 필터가 있으면 기존 표준명 조회 재사용 | 없음 |
| `recipe_recommend` | 기존 `recommend()` 또는 홈 레시피 provider 전체를 호출 | 없음 |
| `budget_read` | 기존 가계부 `_report()`/`build_report()` 계산·표현 함수 | 없음 |

레시피 Tool은 기존 사전·동의어, 프로필·알레르기·제외 조건, 기본 양념 제외, 75%/40%, 일반 최대 20개·지정 최대 10개·대체 최대 5개, 기존 정렬을 그대로 사용합니다. 지정 재료 포함과 SQL 내부 대체 검색은 기존 서비스의 책임입니다. Agent가 기준을 바꾸거나 SQL을 생성하지 않습니다. 결과 검증은 반환된 메타데이터를 검사하며, SQL에 이미 있는 재료 포함 판정을 새로 구현하지 않습니다.

## 연결된 기존 입구

- 홈 일반·스트리밍 채팅의 조회성 요청: 하나의 실행기를 사용합니다. 재고와 식비를 함께 물으면 첫 Observation을 본 모델이 다음 조회를 선택할 수 있습니다. 입력 확인이 필요한 기존 재고 변경 대화·일반 대화는 기존 처리기를 유지합니다.
- `POST /api/recipes/recommend`: 기존 요청·응답 그대로. 이미 기능이 정해진 요청이라 정책 Action으로 바로 Tool을 선택하며 불필요한 모델 호출을 추가하지 않습니다.
- `GET /api/fridge/items`: 기존 식재료 목록 모델 그대로.
- `GET /api/budget/report`: 기존 SpendingReport 그대로. 지정한 기간·날짜를 그대로 전달합니다.
- `POST /api/budget/agent/message`: 식비 조회만 공통 실행기로 연결합니다. 기존 기록·수정·예산 설정 초안과 확인 API는 기존 경로입니다.

홈 채팅의 기존 대화·메시지 저장은 유지합니다. ‘조회 Tool만 연결’은 대화 이력 저장을 없앤다는 뜻이 아니라, 재고·거래·영수증·예산 등을 변경하는 Tool을 등록하지 않는다는 뜻입니다. 조회 답변은 재고 계획 생성기와 소비기한 확인 처리기를 다시 통과하지 않습니다.

## 판단과 Observation 예

`냉장고에 뭐 있고 이번 달 식비 얼마 남았어?`

1. 승인된 조회 범위는 inventory_read, budget_read입니다.
2. 모델이 둘 중 하나를 선택합니다. 순서가 고정되어 있지 않습니다.
3. 선택한 기존 서비스가 결과를 반환합니다.
4. State에 Tool 이름·결과·검증 상태가 Observation으로 반영됩니다.
5. 미완료 조회와 Observation 요약을 모델에 다시 제공해 다음 Tool을 선택합니다.
6. 필요한 조회가 모두 검증되면 서버가 실제 Tool 결과만 기존 홈 응답으로 조립합니다. 모델이 금액·재료·레시피를 자유롭게 생성하지 않습니다.

단일 기능이 이미 정해진 API와 일반 레시피 요청은 불필요한 LLM 호출을 추가하지 않는 빠른 경로가 있습니다. 모델을 사용할 수 없으면 기존 기간 해석 등 규칙 기반 조회로 제한적으로 대체합니다. 이 경우 실행 기록에는 LLM 판단으로 표시하지 않습니다.

## 범위·실패·한도

- 사용자·냉장고 컨텍스트는 인증된 서버에서 만들며 LLM의 Tool 인자로 받지 않습니다. Tool 인자에 user_id, fridge_id, SQL, 알 수 없는 필드를 넣으면 거부합니다.
- 매 Tool 실행 시 기존 권한을 확인합니다. 실제 레시피 서비스의 구성원 검사도 유지합니다. 계정 간 State를 공유하는 전역 저장소는 없습니다.
- 실행 기록은 `aimeal.agent` 로거와 `AgentState.trace`에 run_id, Node, Tool, 짧은 결정 사유 코드, 검증 상태로 남습니다. 원문·재고 전체·금액 전체·토큰·긴 내부 추론을 로그에 남기지 않습니다. DB 로그 테이블은 추가하지 않습니다.
- Tool 최대 4회, 판단 최대 4회, 같은 일시적 읽기 실패 재시도 최대 1회. 재시도는 원래 인자를 그대로 사용합니다. 성공한 조회 반복·미완료 상태의 조기 종료·허용되지 않은 Tool은 차단합니다.
- 85초 경과 및 취소를 단계 전후에 확인합니다. 기존 서비스 내부의 개별 API/SQL Timeout은 그대로 사용합니다. 진행 중인 외부 호출을 강제로 종료하는 새로운 시스템은 추가하지 않았으며, Agent의 판단 횟수와 기존 서비스 내부 LLM 호출 횟수는 구분됩니다.
- 정확히 분류된 조회만 입장시키는 보수적 입구를 사용합니다. 현재는 한 요청에서 종류별 조회를 한 번씩 수행하며, 임의의 복합 업무나 쓰기 계획을 만들지 않습니다.
- 빈 결과는 검증된 정상 Observation이고 시스템 오류는 별도 실패입니다. 모델에 필수 입력 확인을 새로 맡기기보다 기존 레시피 서비스의 needs_clarification과 문구를 보존합니다.

## 검증

`tests/test_single_read_agent.py`에서 Tool 순서를 모델이 바꾸는 실행, Observation 재입력, 재시도와 인자 보존, 오류/빈 결과 구분, 실행 한도, 권한·가짜 사용자 인자·쓰기 Tool 차단, 동시 사용자 State 격리, 기존 API 응답·쓰기 경로 보존을 확인합니다. 실제 유료 모델 호출은 모의 처리합니다.

실제 DB 확인은 테스트 연결의 각 트랜잭션을 명시적으로 READ ONLY로 설정해 세 조회를 확인했습니다. chacha 재고 6건, 일반 추천 2건, 가계부 리포트 반환과 타 사용자 404 차단을 확인했으며 재고·냉장고·활동·지출 데이터의 전후 해시가 동일했습니다. 이 결과는 검증 당시 데이터 기준입니다.

종합 회귀·읽기 전용 SQL 검사 216개 통과, 별도 테스트 DB 또는 브라우저 설정이 필요한 18개는 건너뛰었습니다. 마지막 SSE 취소·준비 Node 연결 후 관련 검사 62개도 통과했습니다(기존 종합 검사와 중복 포함). 새 Agent 전용 검사는 29개입니다. 기존 레시피 프론트의 로딩·빈 결과·오류·대체 안내·상세 링크 실행 검사도 통과했습니다.

발표에서 모의 모델의 Tool 선택과 Node 전환을 확인하려면:

```powershell
python -m pytest --import-mode=importlib tests/test_single_read_agent.py -k model_chooses --log-cli-level=INFO -q
```

이는 유료 API를 호출하지 않는 실행 검증입니다. 실제 앱의 자연어 조회에서는 기존 `shared.llm.choose_tool`과 현재 설정된 OpenAI 모델을 사용합니다. `aimeal.agent` 로그에 실행 단계가 출력되며 State나 실행 기록을 새 DB 테이블에 저장하지 않습니다.
