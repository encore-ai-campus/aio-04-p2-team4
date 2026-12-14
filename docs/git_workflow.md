# Git / GitHub 사용 방법

`YOUR_GITHUB_ID`와 `AImeal`은 실제 GitHub 소유자와 저장소 이름으로 바꾸세요. 아래 절차는 새 프로젝트를 기준으로 합니다. 

## 1. 현재 폴더를 GitHub에 처음 연결하기

GitHub에서 **빈 저장소** `AImeal`을 먼저 만드세요. README, .gitignore, License를 자동 생성하지 않으면 첫 연결이 단순합니다. 저장소 생성과 아래 명령은 사용자가 실행합니다.

```bash
cd ~ AIO_project2
git init -b main
git status
git add .
git diff --cached --stat
git commit -m "chore: initialize AImeal module structure"
git remote add origin https://github.com/YOUR_GITHUB_ID/AImeal.git
git push -u origin main
```

`git diff --cached --stat`에서 업로드할 파일을 확인한 뒤 커밋하세요. GitHub 인증은 브라우저 로그인/자격 증명 관리자 또는 개인 액세스 토큰을 사용하며, GitHub 계정 비밀번호로 Git 인증을 할 수는 없습니다. 토큰을 원격 URL에 넣지 마세요.

이미 Git 저장소라면 `git init`을 반복할 필요가 없습니다. `git remote -v`로 연결을 확인하고, 기존 `origin`을 바꿔야 할 때에만 다음 명령을 사용합니다.

```bash
git remote set-url origin https://github.com/YOUR_GITHUB_ID/AImeal.git
```

원격 저장소에 이미 커밋이 있다면 먼저 아래의 클론 방식으로 시작하세요. 강제 푸시로 기존 이력을 덮어쓰지 마세요.

## 2. 팀원이 GitHub 코드를 클론하기

클론할 이름의 폴더가 아직 없는 위치에서 실행합니다. 기존 `AIO_project2`와 겹치지 않도록 예시는 `AIO_project`에 받습니다.

```bash
cd ~/AIO_project
git clone https://github.com/YOUR_GITHUB_ID/AImeal.git AIO_project2
cd AIO_project2

python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

`cd` 경로를 본인 작업 폴더로 바꾸세요. 모든 팀원이 저장소 전체를 클론한 뒤, 담당 모듈을 각자의 브랜치에서 수정합니다.

## 3. 담당 기능 개발하기

각 팀원은 최신 `main`을 기준으로 **본인 이니셜 브랜치**를 만들고, 같은 이름의 GitHub 브랜치에 연결합니다. 아래의 `mj`는 본인 이니셜(예: `sy`, `jh`)로, `fridge`는 담당 기능 폴더명으로 바꾸세요. 명령은 프로젝트 최상위 폴더에서 실행합니다.

### 3-1. 이니셜 브랜치 만들고 GitHub에 연결하기 (처음 한 번)

작업 전 `git status`로 상태를 확인하고, 미커밋 변경사항이 있다면 먼저 커밋하거나 임시 보관하세요.

```bash
git switch main
git pull --ff-only origin main
git switch -c mj
git push -u origin mj
```

`-c`는 브랜치를 만들고 이동하는 옵션입니다. `-u`는 로컬 `mj`와 원격 `origin/mj`의 추적 관계를 설정합니다. 이후 기본 push 설정에서는 `mj`에서 `git push`, `git pull`을 실행하면 원격 `mj`를 대상으로 동작합니다. 이미 로컬 브랜치를 만들었다면 `git switch mj`로 이동하고, `git switch -c mj`를 반복하지 마세요.

### 3-2. 담당 기능 수정하고 자기 브랜치에 올리기

```bash
git switch mj
```

`modules/fridge/` 안에서 기능을 구현한 뒤 다음 명령을 실행합니다.

```bash
git add -- modules/fridge/파일명
git status
git diff --cached --stat
git commit -m "feat: implement fridge inventory"
git push
```

`app.py`, `shared`, `database` 같은 공동 파일 변경은 팀원과 조율하고, 변경한 파일 경로도 함께 `git add` 하세요. 커밋 전에는 다른 작업이나 비밀값이 스테이징되지 않았는지 확인합니다.

### 3-3. 다른 팀원의 main 변경사항 가져오기

내 수정사항을 먼저 커밋하고, 본인 브랜치에서 원격 `main`을 병합합니다.

```bash
git switch mj
git pull --no-rebase origin main
git push
```

`git pull --no-rebase origin main`은 원격 `main`을 **현재 mj 브랜치에 병합**합니다. 로컬 `main`으로 이동하거나 매번 로컬 `main`까지 업데이트할 필요는 없습니다. 원격 `main`에 아직 병합되지 않은 다른 팀원의 작업은 가져오지 않습니다.

충돌이 발생하면 다시 pull하지 말고, `git status`에 표시된 충돌 파일의 내용을 정리하세요. `<<<<<<<`, `=======`, `>>>>>>>` 표시를 제거하고 저장한 뒤, 해결한 파일을 `git add -- 파일경로`로 등록합니다. 모든 충돌을 해결하면 아래 명령으로 병합을 완료하고 올립니다.

```bash
git commit -m "merge: integrate main changes"
git push
```

### 3-4. Pull Request로 main에 반영하기

GitHub 저장소에서 **Pull requests → New pull request**를 선택하고 **base: `main`, compare: 본인 이니셜 브랜치(`mj`)**로 설정합니다. 변경 내용을 확인하고 PR을 생성한 뒤, 팀원 검토 후 병합합니다. 같은 브랜치에 추가 커밋을 push하면 열려 있는 PR에도 자동 반영됩니다.

`git push origin main`은 로컬 `main`을 올리는 명령이므로 `mj`의 작업을 올리지 않습니다. 자기 브랜치에서는 `git push` 또는 `git push origin mj`를 사용하고, 팀의 `main`에는 PR로 반영하세요.
