# AImeal

**배포 서비스:** https://aimeal.onrender.com/aimeal/

### Render 배포판 기능 안내

- **영수증 사진 자동 인식(OCR):** Render용 경량 패키지를 사용하며 `RECEIPT_RECOGNIZER=none`으로 설정되어 있어 로컬 인식기가 비활성화됩니다. 배포판에서는 영수증 사진을 올려 항목을 자동 추출하는 기능을 시연하기 어렵습니다.
- **음성 입력·변환:** Render용 패키지에서 무거운 로컬 모델이 제외될 수 있습니다. 배포 화면에서 실제 동작을 확인해야 합니다.
- **AI 채팅·로그인·데이터 저장:** 각각 OpenAI API 키, Supabase 설정, 데이터베이스 연결 상태에 따라 동작이 달라집니다. Render 배포만으로 이 기능들이 모두 비활성화되는 것은 아닙니다.

냉장고 속 재료를 바탕으로 레시피를 추천하는 서비스입니다. 홈·회원가입/로그인·냉장고·레시피·활동 기록·프로필·영수증·장보기·가계부를 하나의 FastAPI 앱에 연결했습니다.

**통합 시작 화면:** http://127.0.0.1:8000/aimeal/

프로젝트 루트에서 `python -m pip install -r requirements.txt` 후 `python -m uvicorn app:app --reload --port 8000`으로 실행하세요. Supabase 및 OpenAI 설정은 기존 `.env`를 사용합니다. 회원가입·로그인 후 냉장고에 재료를 등록하고 레시피 추천을 요청하면 됩니다.

[전체 기능 연결·사용 방법](docs/RECIPES_INTEGRATION.md) · [레시피 코드 설명](modules/recipes/readme.md)

## 폴더 구조

```text
AIO_project2/
├── app.py                 # 서버 진입점, 8개 기능 라우터 등록
├── modules/               # 담당자별 기능 구현
│   ├── fridge/            # 내 냉장고 + 식료품 메모
│   ├── recipes/           # 식단·알레르기 기반 레시피 찾기
│   ├── shopping/          # 장보기
│   ├── budget/            # 가계부
│   ├── activity/          # 활동 기록
│   ├── profile/           # 마이페이지·공유·설정·통계
│   ├── auth/              # 회원가입·인증
│   └── home/              # 메인 화면용 API
├── shared/                # 공통 설정·DB 연결·인증·서비스
├── docs/                  # 기획·설계·협업 문서
├── database/              # 테이블 생성 SQL·마이그레이션·초기 데이터
├── requirements.txt       # 실행 패키지
└── .gitignore             # 비밀키·가상환경·로컬 데이터 제외
```

8개 기능 폴더에는 각각 `router.py`, `readme.md`, `__init__.py`가 있습니다. 문서·DB·공통 폴더에는 용도에 맞는 README를 두며 API 라우터는 기능 모듈에 작성합니다.

## 담당 기능

| 폴더 | 기능 | 담당 |
| --- | --- | --- |
| `modules/fridge` | 내 냉장고 | 지훈 |
| `modules/recipes` | 레시피 찾기 | 미정 |
| `modules/shopping` | 장보기 | 정민 |
| `modules/budget` | 가계부 | 정민 |
| `modules/activity` | 활동 기록 | 유진 |
| `modules/profile` | 마이페이지 | 정한 |
| `modules/auth` | 회원가입·인증 | 정한 |
| `modules/home` | 메인 페이지 | 유진 |

`activity`는 개별 활동 기록을, `profile`은 사용자 설정·공유·집계 통계를 담당합니다. `home`은 화면에 필요한 요약을 제공하고 실제 재고·레시피 처리는 각 모듈이 담당합니다.

## 실행

Python 3.10 이상을 권장합니다. 프로젝트 폴더에서 실행하세요.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

- API 확인 화면: http://127.0.0.1:8000/docs
- 서버 상태: http://127.0.0.1:8000/health
- 모듈 연결 확인 예: http://127.0.0.1:8000/api/fridge/status

각 모듈의 `/status`는 연결 확인용입니다. 기능별 동작과 필요한 설정은 각 모듈 문서를 참고하세요. `/`에 접속하면 통합 홈 `/aimeal/`로 이동합니다.

## 구현 규칙

기능 API는 각 `router.py`에 작성하고 업무 로직이 커지면 같은 폴더의 `service.py`, `schemas.py`, `repository.py` 등으로 분리합니다. 여러 모듈에서 함께 사용하는 코드는 `shared`, 테이블 변경은 `database`, 설명 문서는 `docs`에 둡니다.

GitHub 최초 연결, 팀원 클론, 기능별 브랜치 작업 명령은 [Git/GitHub 안내](docs/git_workflow.md)를 참고하세요.
