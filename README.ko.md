# Agent2Topic

[English](README.md) · **한국어**

[![CI](https://github.com/Rubidius37/Agent2Topic/actions/workflows/ci.yml/badge.svg)](https://github.com/Rubidius37/Agent2Topic/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent2topic.svg)](https://pypi.org/project/agent2topic/)
[![Release](https://img.shields.io/github/v/release/Rubidius37/Agent2Topic?color=2563eb&label=Release)](https://github.com/Rubidius37/Agent2Topic/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B%20(Zero%20Deps)-0f766e)](pyproject.toml)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](LICENSE)

**Agent2Topic**은 날짜별 Markdown 일지에서 설계 결정, 버그 수정, 실험 기록을 찾아주는 도구입니다. 주제·파일·커밋으로 후보를 좁히고 `source_id`로 원문의 근거를 확인할 수 있습니다.

[PyPI 설치](#빠른-시작) · [검색 예시](#compact-search) · [동작 흐름](#동작-흐름) · [CLI 명령어](#commands) · [에이전트 지침](AGENTS.md)

---

## 왜 만들었나

날짜별로 쓴 연구·개발 일지를 주제별로 다시 읽기 위해 [Log2Topic](https://github.com/Rubidius37/Log2Topic)을 만들어 사용하면서, **특정 마크다운 편집기나 플러그인에 종속되지 않는 표준 파일 구조**가 주는 장점을 크게 체감했습니다. 일반 마크다운 파일로 결과가 구체화되어 있으면 어떤 환경에서든 도구를 가리지 않고 읽고 쓸 수 있기 때문입니다.

이후 코딩과 연구에 AI 에이전트(Codex, Claude Code, OpenCode 등)를 본격적으로 활용하면서 똑같은 필요성을 느꼈습니다. 에이전트가 세션마다 쏟아내는 설계 결정, 디버깅 원인 분석, 실험 결과들도 시간순으로 흩어지는데, **에이전트가 다양하게 남기는 기록들도 연구 기록과 마찬가지로 주제(Topic)별로 모아서 보고 다음 작업에서 바로 맥락을 복구하게 만들고 싶었습니다.**

그래서 `Log2Topic`의 결정론적 분류·리뷰 엔진을 바탕으로, 에이전트가 직접 CLI(`agent2topic` / `a2t`)로 개별 작업 이벤트(`Entry`)를 기록·검색하고, 사람도 마크다운 편집기나 내장 웹 뷰어(`a2t view`)로 언제든 주제별 흐름을 함께 확인할 수 있는 **`Agent2Topic`**을 만들었습니다.

---

## 동작 흐름

<p align="center">
  <img src="assets/agent2topic-demo-ko.gif" alt="Agent2Topic 3단계 동작 데모" width="100%">
</p>

```mermaid
flowchart TD
    A["AI 에이전트 / 개발자<br/>a2t append --path ... --files ... --kind ... --git"]
    B["단일 원본 (Single Source of Truth)<br/>Workspace/Daily_Logs/*.md<br/>Workspace/Classification_Rules.md"]
    C["결정론적 Python 컴파일러<br/>hierarchical_classifier.py (LLM 토큰 소모 0)"]
    D["주제별 문서 & 사전 검색 인덱스<br/>Workspace/Subject/ + organizer_metadata.json"]
    E["계층별 요약/상세 리뷰<br/>Workspace/Topic_Reviews/"]
    F["관련도순 검색과 원문 발췌<br/>a2t search --compact / a2t source --around ..."]
    G["대시보드·문서 뷰어·Agent Rewind<br/>a2t dashboard"]
    H["에이전트 22종의 로컬 기록<br/>a2t import"]

    H --> B
    A --> B
    B --> C
    C --> D
    C --> E
    D --> F
    E --> F
    D --> G
    E --> G
```

1. **토픽 계층(`#`~`#####`) 공유 + 개별 작업 이벤트(`######`) 독립 식별**:
   - `a2t append`에 전체 `--path`를 넘기면 같은 일지에서 기존 주제를 찾아 빠진 단계의 제목만 작성함.
     - A → B → A 순으로 기록하면 마지막 작업도 원문에서 A 아래에 들어감.
     - 상위 주제에 직접 쓴 작업은 하위 주제 앞에 두며, 각 `###### <제목>`은 고유 `Source ID`와 메타데이터를 유지함.
     - 기존 중복 제목은 그대로 두고 마지막으로 일치하는 경로를 사용함.
     - 직접 쓴 본문의 소제목 아래에 새 작업이 잘못 들어갈 경우에만 마지막 주제 제목을 다시 작성함.
     - `--no-merge`를 지정하면 파일 끝에 전체 경로를 다시 작성함.
   - `a2t append --compact`는 저장 상태와 원문 ID, 색인 갱신 여부를 짧은 JSON으로 반환함.
2. **변경 기록 검색**
   - `a2t search --compact`는 제목·파일·본문·메타데이터·주제 경로의 일치도를 따져 결과를 정렬합니다.
   - 검색 색인은 기록당 본문을 최대 4,000자까지 보관합니다. 색인에서 일치하지 않은 긴 기록은 원문까지 확인합니다.
3. **필요한 근거만 읽기**
   - `a2t context --compact`로 주제별 최근 기록을 훑고 `a2t source --compact`로 특정 문구 주변을 읽습니다.
   - JSON 응답의 기본 한도는 경량 모드에서 1,200자이며 일반 `search`와 `context`에서는 12,000자입니다.
4. **로컬 대시보드와 문서 뷰어**
   - `a2t dashboard`로 기록 흐름과 프로젝트 지도를 확인하고 개별 기록의 원문까지 열어 볼 수 있음.
   - Obsidian이나 VS Code에서도 작업공간의 Markdown 문서를 직접 열 수 있음.

---

## 기존 방식과의 비교

| 방식 | 컨텍스트 비용 | 시간순 인과관계 | 출처 추적 (`Source ID` + Git SHA) | 편집기 / 외부 서비스 종속 |
| :--- | :--- | :--- | :--- | :--- |
| **단일 `MEMORY.md` / `CLAUDE.md`** | 기록이 쌓일수록 컨텍스트 폭발 | 여러 주제가 한 파일에 뒤섞임 | 없음 | 없음 |
| **Vector DB / 임베딩 메모리** | 임베딩 API 및 DB 필요 | 손실됨 (유사도 검색 $\neq$ 시간순 흐름) | 불투명한 청크 단위 | 벡터 DB 종속 |
| **Obsidian 플러그인 (Dataview 등)** | 사람용 GUI 전용 | 플러그인 쿼리에 의존 | 제목 변경 시 연결 끊김 | Obsidian 앱 필수 |
| **Agent2Topic (`a2t`)** | **`--max-chars` 엄격 보장 & 분류 시 LLM 토큰 0** | **토픽별 연대기 리뷰(`Topic_Reviews/`)로 보존** | **영구 `Source ID` + `Files` + `Commit` + `Agent`** | **100% 표준 Markdown + Python 표준 라이브러리** |

---

## 빠른 시작

### 여러 에이전트의 작업을 한 일지에 모으기

**각 에이전트 → A2T → 날짜별 일지·주제별 문서 → Agent Rewind**

- 연결한 에이전트가 같은 작업공간에 작업 결과를 짧게 기록함.
- A2T가 날짜별 일지에 원문 ID를 부여하고 주제별 문서와 검색 색인을 갱신함.
- 한 기록이 여러 주제에 걸쳐도 월간·분기·연간 결산에서 원문 ID별로 한 번만 집계함.

```sh
python -m pip install "agent2topic[rewind]"
a2t dashboard
```

- 소스 저장소에서는 Python 3.10 이상 가상환경에서 `python -m pip install ".[rewind]"`로 설치함.
  - Python 3.10~3.13에서 Zstandard로 압축한 Codex 로그와 Zed 대화를 읽으려면 `rewind` 추가 패키지가 필요함.
- 이미 사용하던 에이전트가 있으면 **기존 기록 가져오기**에서 22종의 로컬 기록을 한 번에 확인함.
  - 저장 전에 프로젝트명과 주제별 분류 결과를 검토할 수 있음.
- 첫 화면의 **에이전트 연결하기**에서 현재 일지의 경로가 포함된 명령을 확인함.
  - 기록을 허용할 프로젝트 폴더에서 명령을 실행함.
  - `a2t connect`는 Codex, Claude Code, Gemini CLI용 설정을 제공함.
  - 그 밖의 제품은 실시간 기록을 위해 호스트 이벤트를 `a2t agent-hook` 형식으로 전달할 수 있음.
  - 기존 로컬 기록을 가져올 때는 훅 설정이 필요 없음.
  - 연결한 모든 에이전트의 작업 결과가 같은 날짜별 일지에 쌓이며 여기서 주제별 문서와 월간·분기·연간 결산을 생성함.
  - 수동 일지는 **첫 기록 남기기**로 시작하며 결산 포함 여부는 저장 후 직접 결정함.
- `a2t rewind` 또는 `a2t rewind --year 2026`으로 통합 일지의 연간 결산을 열 수 있음.
  - 에이전트를 따로 고르거나 과거 대화를 스캔할 필요가 없음.
  - 12월 20~31일에 처음 개봉한 편지는 이후 연중 열람할 수 있음.
  - 이야기는 12월 20일까지, 연간 통계는 12월 31일까지 반영함.
- 로컬 대시보드의 **결산 포함 설정**에서 기록별로 포함 범위를 조정함.
  - 세션·주제의 제외 설정이 우선함.
  - 범위 변경 시 자동 생성한 초안은 초기화되며 공개본은 다시 승인해야 함.
  - 문서 뷰어인 `a2t view`에서는 첫 기록 작성과 결산 범위 변경 기능을 제공하지 않음.

#### 기존 로컬 기록을 일지로 가져오기

1. **기존 기록 가져오기**에서 수집 범위를 선택함.
   - 기본값인 **업무**는 업무 요청만 선별함.
   - 일상 주제도 포함하려면 별도의 빈 작업공간에서 **개인 포함**을 선택함.
   - 첫 가져오기 후 일지의 범위가 고정되며 개인 포함을 선택하면 수집 보호도 활성화됨.
2. 연도 또는 **모든 연도**를 선택하고 **가져올 기록 미리보기**를 누름.
   - 에이전트를 하나씩 선택할 필요 없이 이 기기의 지원 로그를 함께 읽음.
   - 작업 폴더 이름이 프로젝트명으로 남거나 개인정보 필터가 일부 내용을 놓칠 수 있으므로 에이전트별 건수와 주제 경로를 확인함.
3. 미리보기 후 15분 이내에 가져오기를 확정하면 날짜별 일지와 누락된 분류 규칙을 추가하고 주제별 문서와 검색 색인을 갱신함.
   - 완료 화면에서 **일지 보기** 또는 최근 연도 결산을 선택함.
   - 월간·분기·연간 결산 모두 같은 일지를 기준으로 집계함.

- 같은 에이전트·세션·현지 날짜·주제의 사용자 요청을 활동 한 건으로 묶음.
  - 에이전트명과 활동 시각, 기존 규칙과 정해진 어휘로 분류한 주제를 기록함.
  - 대화 본문을 저장하지 않으며 작업 완료 여부는 미확인으로 표시함.
  - 다시 실행하면 이미 가져온 활동은 건너뜀.

| 로컬 기록 형식 | 지원 에이전트 |
| --- | --- |
| 세션 파일·대화 로그·편집기 작업 기록 | Codex, Claude Code, Gemini CLI, Antigravity, Cline, Roo Code, GitHub Copilot(VS Code 및 CLI), Amp, Factory Droid, Aider, Pi, Qwen Code, Kimi CLI, Windsurf, Grok Build |
| SQLite 또는 파일과 데이터베이스를 함께 사용 | Cursor, OpenCode, Kilo Code, Crush, Goose, Zed, Kiro CLI |

- 지원 경로와 형식이 일치하는 로컬 기록만 읽음.
  - 시각이 없는 기록이나 지원하지 않는 버전, SQLite 쓰기 전 로그(WAL)에만 남은 최신 변경분은 누락될 수 있음.
  - 복사본을 사용할 때는 원본 앱을 종료한 뒤 복사하는 것이 좋음.

**터미널에서 가져오기**

- 첫 명령으로 미리본 뒤 출력된 확인 코드를 `TOKEN` 자리에 넣고 같은 옵션으로 실행함.

```sh
a2t import --year 2026
a2t import --year 2026 --confirm TOKEN
a2t rewind --year 2026
```

- `--year`를 생략하면 모든 연도를 확인하며 `--include-archived`를 추가하면 Codex 보관 세션도 포함함.
- `--home DIR`로 `.codex`, `.claude` 등이 들어 있는 사용자 폴더 복사본만 확인할 수 있음.
  - Codex 복사본만 확인하려면 `--codex-home DIR`로 `sessions/`가 들어 있는 폴더를 지정함.
- 개인용 일지는 `a2t --vault-dir ./Personal import --mode personal`로 미리보고 확정할 때도 같은 작업공간과 옵션을 사용함.
- 보호된 일지에는 허용한 프로젝트 폴더와 기존 주제 경로, 수집 일시 중지 및 차단 설정이 적용됨.
  - 프로젝트 폴더에서 실제 주제 경로로 바꿔 `a2t policy allow --project . --path "Projects/Alpha"`를 실행함.
- 이후 `a2t import --sync`를 실행하면 **명시적으로 허용한 프로젝트와 주제 범위**의 새 활동만 미리보기 없이 저장함.
  - 한 번 실행되며 훅이나 예약 작업은 설치하지 않음.

#### 저장공간 관리와 백업 보관

- 로컬 대시보드 상단의 **저장공간 관리**에서 일지·주제별 문서·백업·검색 인덱스·첨부 파일 등의 크기를 확인할 수 있음.
  - A2T가 관리하는 파일의 크기를 합산하므로 운영체제에서 표시하는 디스크 할당량과 차이가 있을 수 있음.
  - **에이전트 원본 로그 용량 확인**을 누르면 22종의 알려진 저장 위치와 Crush 프로젝트 목록을 조회해 별도로 표시함.
  - 대화 본문을 열지 않으며 Codex 보관함과 편집기 공유 데이터베이스 전체를 포함한 추정치임.

```sh
a2t storage
a2t storage --sources
a2t storage clean --days 7
a2t storage clean --days 7 --confirm TOKEN
```

- **정리 효과 미리보기**에서 삭제·압축 대상 수와 예상 확보 용량을 먼저 확인함.
  - 실행하려면 같은 옵션으로 `TOKEN`을 미리보기에서 받은 값으로 교체함.
  - 대상 백업이나 설정이 바뀌면 다시 미리봐야 하며 삭제된 사본은 복구할 수 없음.
- 기본 미리보기는 오늘을 포함해 최근 7일의 자동 백업을 모두 보존함.
  - 이전 날짜는 일지 파일별로 백업한 날의 마지막 사본을 남김.
  - 크기가 줄어드는 사본은 `.md.gz`로 압축한 뒤 원본과 대조함.
  - 복구 시 gzip 호환 프로그램으로 별도 폴더에 풀어 확인할 수 있음.
  - 개인정보 삭제 시 압축된 백업도 함께 검사함.
- 정리 대상은 `source_id_backups/automatic` 아래의 표준 날짜 형식 자동 백업으로 한정함.
  - 원본 일지, 에이전트 로그, 첨부 파일, ID 재생성·수동 분류 백업은 유지함.
- 자동 정리는 기본으로 꺼져 있음.
  - 미리보기 전에 자동 정리를 선택하거나 위 두 정리 명령에 모두 `--automatic`을 추가한 후 확정하면 활성화됨.
  - 일지 갱신이 성공한 날에 최대 한 번 실행하며 `a2t storage disable`로 백업을 건드리지 않고 해제할 수 있음.
- 가져오기를 확정하거나 허용된 동기화를 실행하면 변경 판별용 파일 지문과 건수를 저장할 수 있음.
  - 미리보기만으로는 캐시를 저장하지 않음.
  - Codex·Claude Code·Gemini CLI는 세션 헤더를 확인한 뒤 변경 없는 본문을 건너뜀.
  - 나머지 19종은 에이전트별로 연관된 파일 묶음을 확인함.
  - 범위·정책·분류 규칙·파일 등이 바뀌면 다시 읽을 수 있으며 `a2t import --json`의 `unchanged_files`와 `unchanged_bytes`로 건너뛴 규모를 확인할 수 있음.
- 기존 검색 인덱스를 그대로 읽을 수 있으며 일지 갱신 시 불필요한 공백을 제거한 JSON으로 저장함.

#### 일지가 없을 때 기존 세션 미리보기

- `a2t rewind --sessions`에서 Work 또는 Personal 범위를 확인하고 시작하면 지원하는 로컬 로그를 프로젝트별로 합산함.
  - 세션 시작 횟수를 세며 대화 본문을 일지에 가져오거나 일지 결산에 더하지 않음.
  - 보호된 작업공간은 지정된 모드와 허용한 프로젝트, 차단 설정을 따름.
  - Work는 명확한 업무 요청을 찾고 Personal은 일상 주제도 포함함.
- 지원 경로와 형식은 다음과 같음.
  - Codex는 `CODEX_HOME` 또는 `~/.codex`의 rollout JSONL과 JSONL.ZST를 지원함.
  - Claude Code는 `CLAUDE_CONFIG_DIR` 또는 `~/.claude`의 프로젝트별 기본 JSONL을 지원함.
  - Gemini CLI는 `~/.gemini`에서 프로젝트 경로를 확인할 수 있는 세션 JSONL과 16 MiB 이하의 기존 JSON을 지원함.
  - 버전이나 형식에 따라 일부 세션이 누락될 수 있음.
- 복사본은 `--codex-home DIR`, `--claude-home DIR`, `--gemini-home DIR` 중 경로를 하나 이상 지정함.
  - 경로를 지정하면 지정한 폴더만 확인함.
  - Codex 보관 세션은 `--include-archived`로 추가함.
- 자동 필터는 오분류나 누락이 가능하므로 편집 화면과 저장 전 프로젝트명 목록을 확인함.
  - 개인용 HTML에 프로젝트명과 활동 날짜가 들어가며 저장 후 제외 설정은 기존 사본에 반영되지 않음.

#### Work와 Personal 일지 분리하기

계속 기록하려면 원하는 모드의 작업공간을 별도 폴더에 만듭니다. 아래 예시에서 원하는 모드의 두 명령을 해당 프로젝트 폴더에서 실행합니다.

```powershell
a2t --vault-dir ./Work init --mode work
a2t --vault-dir ./Work policy allow --project . --path "Projects/Sample Project"

a2t --vault-dir ./Personal init --mode personal
a2t --vault-dir ./Personal policy allow --project . --path "Personal/Daily Life"
```

- 새 Personal 작업공간은 별도의 빈 폴더에 만들며 기본 분류에 `Personal/Daily Life`와 `Personal/Interests`를 추가합니다. 기존 보호 작업공간은 Work로 유지됩니다. 같은 작업공간에서 모드를 바꿀 수 없습니다.
- `a2t init`만 실행하면 기존 수동 기록 방식을 유지합니다. `a2t --vault-dir ./Work policy status --json`으로 모드와 보호 여부를 확인합니다. 훅과 기록 명령에는 같은 작업공간을 지정합니다. 두 모드 모두 보호된 기록에 차단 설정을 적용하고 인증정보가 감지되면 기록을 거부합니다.

### 1. PyPI에서 설치하기

Python 3.10 이상이 필요합니다. 가상환경을 활성화한 뒤 [agent2topic](https://pypi.org/project/agent2topic/)을 설치하고 버전을 확인합니다.

```powershell
python -m pip install agent2topic
a2t --version
```

`a2t`와 `agent2topic`은 같은 명령입니다. 아래 경량 검색 예시는 **v1.1.0 이상**에서 실행할 수 있습니다. 도구 전용 환경을 쓰려면 `uv tool install agent2topic` 또는 `pipx install agent2topic` 중 하나를 선택하세요.

<details>
<summary>개발용 설치 · 소스 코드를 수정하는 경우</summary>

```powershell
git clone https://github.com/Rubidius37/Agent2Topic.git
cd Agent2Topic
python -m pip install -e .
```

</details>

### 2. 작업 공간 만들기

빈 폴더에서 예시를 실행합니다. `init --here`는 현재 폴더에 일지와 분류 규칙을 보관할 `Workspace/`를 만듭니다.

```powershell
a2t init --here
```

이후 명령도 같은 폴더에서 실행합니다. 이미 `AGENT2TOPIC_VAULT_DIR` 또는 `PAGENT_VAULT_DIR`를 설정했다면 `a2t --vault-dir ./Workspace status`처럼 각 하위 명령 앞에 `--vault-dir ./Workspace`를 넣으세요. 그래야 기존 일지에 예제 기록이 섞이지 않습니다.

개인 일지는 공개 저장소 밖에 보관하거나 버전 관리에서 제외하세요.

### 3. 설계 결정과 버그 수정 기록하기

첫 명령은 `--create-rule`로 주제를 등록합니다. 두 명령은 각각 별도 기록을 남기고 검색 색인을 갱신합니다. Git 저장소에서 현재 커밋도 기록하려면 `--git`을 추가합니다.

```powershell
a2t append `
  --path "Projects/Alpha/Auth" `
  --title "세션 쿠키 정책" `
  --kind decision `
  --files "src/auth.py" `
  --content "브라우저 세션에 HttpOnly 쿠키를 사용하기로 결정함." `
  --create-rule

a2t append `
  --path "Projects/Alpha/Auth" `
  --title "로그인 시간 초과 수정" `
  --kind bugfix `
  --files "src/login.py" `
  --content "시간 초과가 발생하면 재시도를 중단하고 로그인 화면을 표시하도록 수정함."
```

<a id="compact-search"></a>

### 4. 수정 이력 검색과 원문 확인

먼저 제목을 훑어봅니다. `--max-entry-chars 0`을 지정하면 미리보기를 생략하고 제목·날짜·일치 필드·출처 ID를 볼 수 있습니다.

```powershell
a2t search --compact --query "로그인 시간초과" --max-entry-chars 0
```

`results`에서 **로그인 시간 초과 수정**을 찾습니다. `시간초과`로 검색해도 띄어 쓴 `시간 초과`가 일치합니다. 아래 `SOURCE_ID`를 해당 결과의 `source_id`로 바꾸고 실행하면 원문에서 “재시도를 중단하고 로그인 화면을 표시”한다는 내용을 확인할 수 있습니다.

```powershell
a2t source --compact --id SOURCE_ID --around "시간 초과" --max-chars 800
```

#### 목적에 맞는 검색 방법

| 목적 | 명령어 |
| --- | --- |
| 관련도순으로 본문 미리보기 | `a2t search --compact --query "로그인 시간초과" --limit 5 --max-chars 1200` |
| 특정 파일의 최근 수정 확인 | `a2t search --compact --file "src/login.py" --kind bugfix --sort latest` |
| 이번 검색에만 동의어 적용 | `a2t search --compact --query "로그인 타임아웃" --alias "타임아웃=시간초과"` |
| 말단 주제 경로 찾기 | `a2t rules --compact --query "Alpha"` |
| 주제별 최근 기록 확인 | `a2t context --compact --topic "Projects/Alpha" --mode index` |

- **관련도** · 경량 검색은 모든 검색어가 일치해야 하며 동점이면 최신 기록이 먼저 나옵니다. `--topic`, `--file`, `--commit`으로 범위를 좁힐 수 있습니다. 결과가 없으면 검색어를 줄이거나 `--alias`를 추가하세요. 일반 검색은 최신순이며 `--sort relevance`와 `--flex-space`를 지원합니다.
- **출력 한도** · `--compact`는 JSON을 바로 반환합니다. 기본값은 목록당 최대 5건, 응답당 최대 1,200자입니다. 한도는 유니코드 문자 수로 계산하며 모델 토큰 수와 다릅니다. 최소 항목도 담을 수 없으면 `--max-chars`를 늘리세요.
- **이어 읽기** · `next_offset`이 `null`이 아니면 같은 검색 조건에서 그 값을 `--offset`에 입력합니다. 목록에서는 기록 순번, 원문에서는 문자 위치를 뜻합니다. 원문을 이어 읽을 때는 `--around`를 빼세요. 전체 기록은 `a2t source --id SOURCE_ID --json`으로 확인합니다.

#### 현재 결정과 정확한 수치 찾기

- 아래 옵션은 저장소 개발 버전에서 지원함.
  - 배포 패키지에서는 `a2t search --help`로 지원 여부를 확인함.

```powershell
a2t search --compact --query "Alpha 로그인" --sort decision
a2t search --compact --query "Alpha" --quantity "200 ms"
a2t status --compact
```

- 확정된 결정은 `append --kind decision --state active`로 남길 수 있음.
  - 추가한 기록의 영구 식별자 `source_id`는 JSON 응답에 포함됨.
  - 정정 사항을 기록할 때 새 항목에 `--supersedes OLD_ID`를 지정하면 기존 원문을 유지하고 대체 관계를 연결함.
  - 새 기록의 상태는 `active`로 설정되며 즉시 색인을 갱신해야 함.
- `--sort decision`은 이번 결정에 참고할 수 있는 기록 중 결정 항목을 우선 표시함.
  - 상태를 지정하지 않은 기존 기록도 후보에 포함됨.
  - 시간순 확인에는 `--sort latest`를 사용함.
  - `--state`로 `active`, `deferred`, `completed`, `rejected`, `superseded` 중 하나를 선택할 수 있음.
  - 결정의 근거는 원문에서 확인함.
- `--quantity "200 ms"`는 `200.0ms`를 포함하고 `1200 ms`는 제외함.
  - 단위의 대소문자를 구별하며 접두사에 따른 단위 환산은 하지 않음.
  - 음수는 `--quantity=-5mV`처럼 지정함.
- 명시적 경로, 환경 변수, 현재 폴더와 상위 폴더에서 작업공간을 찾지 못하면 초기화 방법을 안내함.
  - 새 작업공간은 `init --here`로 생성함.
- 기록 추가 시 분류 규칙과 원문이 같은 항목의 분류 결과를 재사용함.
  - ID 충돌 검사와 생성 문서 갱신은 계속 수행함.
  - 수동 편집 후 새 항목까지 반영하려면 `update`를 실행함.
  - `--deep`은 색인에 등록된 항목의 원문을 다시 읽음.
- `update --dry-run`은 파일을 변경하지 않고 예상 통계를 표시함.
  - `--rebuild-ids`는 기존 ID를 교체하므로 외부 인용이 끊길 수 있음.
  - 미리보기와 함께 사용하거나 대체 관계가 있는 일지에 적용할 수 없음.

### 5. 기록 중복 방지와 실패 복구

- 작업마다 고유한 `--task-id`를 지정함.
  - 같은 ID로 같은 옵션과 본문을 보내면 기존 Source ID를 반환함.
  - 내용이 달라지면 요청을 거부함.
  - 작업 ID를 사용하는 경우 `--no-update`를 함께 지정할 수 없음.

```powershell
a2t append --task-id test-42 --path "Projects/Sample Project/Testing/Functional Test" --content "시간 제한 변경을 확인함." --json
a2t recover --dry-run --limit 5
a2t recover --task-id test-42 --json
```

- 잠금 경합으로 대기 중인 `pending` 항목은 최초 요청 날짜의 일지에서 Source ID를 먼저 확인함.
- 저장이 끝난 `saved` 항목은 분류와 색인 확인만 다시 실행함.
  - 원문의 ID가 사라지면 자동으로 다시 쓰지 않으므로 일지를 확인해야 함.
- `recover`는 기본 한 건씩 처리하며 `--limit`으로 처리 건수를 조절함.
  - `status --compact`의 `pending_recordings`에서 남은 건수를 확인함.
- 작업 공간의 `scripts/.runtime/recordings/`에는 저장 전까지 요청 본문이 남고 저장 후에는 처리 내역이 남음.
  - 일지와 같은 수준으로 보호해야 하며 삭제하면 대기열과 중복 방지 정보가 사라짐.

#### 여러 에이전트에 같은 일지 연결하기

- 작업 공간별로 수집 보호를 설정함.
  - 업무 프로젝트 폴더에서 다음 명령을 실행함.
  - 별도 작업 공간을 쓰면 각 명령의 하위 명령 앞에 같은 `--vault-dir`을 지정함.
  - 기록할 주제는 분류 규칙에 미리 등록함.

```powershell
a2t policy status --json
a2t policy allow --project . --path "Projects/Sample Project"
a2t policy block-topic --path "Projects/Sample Project/Planning"
# 아래 훅을 연결한 뒤 새 업무 요청에서 확인함
a2t policy check --path "Projects/Sample Project/Testing/Functional Test" --json
```

- 보호 설정이나 첫 요청 훅 실행 전에는 기존 수동 입력 방식을 유지함.
  - 훅을 먼저 연결하면 자동 기록 허용 목록이 비어 있는 상태로 시작함.
  - 허용된 프로젝트와 주제에 해당하며 에이전트 훅의 세션과 실행 폴더가 일치하는 턴만 자동 기록함.
  - 연결을 확인할 수 없는 에이전트는 기록을 건너뜀.
  - 사람의 수동 기록에도 일시 정지와 차단을 적용함.
- `policy check`의 `allowed`가 참일 때만 선택한 범위의 결과를 짧게 작성함.
  - 본문은 UTF-8 표준 입력인 `--stdin`으로 전달하고 관련 파일은 상대 경로로 지정함.
  - 보호 모드에서는 날짜 형식의 일지 파일과 기존 주제를 사용함.
  - 세션 직접 지정, 본문의 분류 지시문과 `--create-rule`은 거부함.
  - 분류 규칙 관리는 수동으로 진행함.
  - `status=skipped`는 종료 코드가 0이어도 저장하지 않은 상태이므로 재시도하지 않음.
- `policy skip-turn`은 현재 턴을 제외하고 `policy block-session`은 현재 세션을 차단함.
  - `policy block-project --project .`과 `policy block-topic --path PATH`는 하위 폴더와 하위 주제까지 차단함.
  - 전체 정지는 `policy pause`를 사용함.
  - `unblock-*`과 `policy resume`으로 이후 요청의 차단을 해제함.
  - 차단은 허용보다 우선하며 해당 대기 본문을 폐기하고 재시도를 중지함.
  - 기존 일지는 보존하고 차단 대상은 A2T 색인에서 숨김.
- 이전 버전의 대기 작업은 보호 기능을 켜기 전에 `recover`로 먼저 처리함.
  - 출처를 확인할 수 없는 미저장 요청은 활성화 시 보류하고 `policy status`의 `held`에 건수를 표시함.
  - 일시 정지 또는 차단을 적용하면 출처 미확인 대기 본문도 폐기함.
  - `scripts/.runtime/recordings/`에는 보호 설정과 세션 참조 및 원문 ID의 연결이 있으므로 폴더 전체를 보존함.
- 자동 판정에는 오탐과 누락 가능성이 있으므로 개인정보, 자격 증명과 대화 전문을 제출하지 않음.
  - 보호 범위는 A2T의 수집에 한정됨.
  - 호스트의 대화 기록과 셸 명령 이력, 파일 직접 접근은 통제하지 않음.

- `a2t connect`로 같은 작업공간을 사용하는 [Codex](https://developers.openai.com/codex/hooks/), [Claude Code](https://code.claude.com/docs/en/hooks), [Gemini CLI](https://geminicli.com/docs/hooks/reference/)의 훅 설정을 출력함.
  - `a2t connect --json`으로도 확인할 수 있으며 기존 설정 파일을 읽거나 수정하지 않음.
  - 사용하는 제품의 설정에 해당 훅을 중복 없이 병합하고 실행 경로와 권한을 검토함.
  - Windows 셸 예시는 PowerShell 기준임.
- 그 밖의 에이전트는 호스트의 이벤트를 공통 형식으로 변환해 `a2t --vault-dir ./Workspace agent-hook --agent my-editor`의 표준 입력으로 전달할 수 있음.
  - 고정된 영문 소문자 ID와 동일한 작업공간 절대 경로를 사용함.
  - 시작 이벤트는 `{"hook_event_name":"UserPromptSubmit","session_id":"s1","turn_id":"t1","cwd":"/project","prompt":"Fix the parser"}` 형식이며 실제 세션, 고유 턴 ID, 실행 폴더를 사용함.
  - 반환된 `hookSpecificOutput.additionalContext`를 현재 턴에만 전달함.
  - 에이전트는 같은 `--binding`으로 `policy check`를 실행하고 허용된 경우에만 `append --stdin --compact`로 결과를 한 번 기록함.
  - 완료 시 동일한 ID 및 폴더와 함께 `hook_event_name`에 `Stop`, `last_assistant_message`에 완료 응답을 전달함.
  - 취소 시 `Interrupt`를 전달함.
  - 기록 누락 알림인 `decision=block`을 한 번 처리한 뒤 재시도 시 `stop_hook_active`를 참으로 설정함.
  - 호스트의 이벤트 전달 기능이나 별도 어댑터가 필요함.
- 기존 Codex 훅은 `CODEX_THREAD_ID` 또는 `CODEX_SESSION_ID`로 작업 키를 자동 연결함.
  - 각 제품의 이벤트는 동일한 기록 대기열을 사용함.
  - 훅은 질문과 답변을 일지 본문으로 복사하지 않음.
  - 에이전트가 요약을 보내지 않으면 누락될 수 있으므로 `a2t status --compact`와 `a2t recover --dry-run`으로 확인함.

### 6. 로컬 대시보드와 문서 뷰어 열기

```powershell
a2t dashboard
```

![가상 기록으로 구성한 연간 대시보드의 기록 흐름, 연말 편지함, 프로젝트 지도](assets/dashboard-ko.png)

- **대시보드**에서 전체·월간·분기·연간 기록 수, 활동일, 프로젝트 수, 최장 연속 기록을 확인함.
  - 프로젝트 지도에서 타일을 누르면 하위 주제를 탐색하고 기록 원문을 열 수 있음.
- **그룹 관리**에서 과제나 관심사별로 여러 프로젝트를 묶고 표시 이름을 바꿀 수 있음.
  - **새 그룹**을 누르고 이름을 입력함. 그룹 옆 아이콘을 누르면 기호와 색상을 바꿀 수 있음.
  - 프로젝트를 그룹으로 끌어 놓거나 선택 목록에서 그룹을 지정함. 분류명에 일치하는 그룹이 하나면 추천으로 표시하며 수락해야 배정됨.
  - 프로젝트 아래 **하위 주제**를 열면 특정 경로만 다른 그룹으로 보낼 수 있음. 가장 구체적인 경로의 설정을 우선하며 **상속**을 선택하면 상위 설정을 따름.
  - **미분류**를 선택하면 상위 그룹에서 빠짐. 그룹 삭제 시 그 그룹에 직접 연결한 항목은 미분류로 돌아감. **저장** 전에는 취소할 수 있음.
  - 저장한 그룹이 있으면 **그룹별**로 열림. **프로젝트별**은 원래 분류의 앞 두 단계로, **주제별**은 기록의 전체 분류 경로로 집계함.
  - 그룹 지도에서 그룹 → 프로젝트 → 하위 주제 → 원문 순으로 탐색함. 한 기록은 하나의 그룹에만 포함되며 같은 그룹의 활동일은 날짜별로 한 번만 셈.
  - 설정은 작업공간의 로컬 기록 데이터베이스에 보관함. 원문, 분류 규칙, Source ID는 유지됨. 표시 이름 변경은 익명화 기능이 아님.
- **내 결산**에서 집계를 허용한 주제의 주요 성과를 히트맵·한눈에·칸반으로 확인함.
  - 월간 대표 후보, 분기 포트폴리오, 연간 대표 성과와 Rewind 다시 보기에 현재 그룹 설정을 반영함.
  - 대표 카드에는 서로 다른 그룹의 성과를 우선 배치하고 실제 프로젝트 이름을 함께 표시함.
  - 그룹을 바꿔도 원문 연결, 검토 이력과 공개 승인 상태는 유지됨.
  - 기존 결산을 다시 열면 현재 그룹을 적용함. 저장한 초안은 갱신할 때 반영하며 이미 내려받은 파일은 그대로 유지됨.
  - 간단한 통계 명령인 `a2t recap --period`는 기존 프로젝트 기준임. 그룹별 대표 성과는 `a2t recap show`에서 확인함.
  - **문서**에서 왼쪽 문서함으로 파일을 검색하고 오른쪽 목차로 원하는 제목에 이동할 수 있음.
    - 양쪽 패널을 접어 본문을 넓게 볼 수 있음.
    - 좁은 화면에서는 상단 도구 모음에서 문서함이나 목차를 열고 항목을 선택하거나 Esc를 눌러 본문으로 돌아갈 수 있음.
    - 일지는 주제별·시간순·Markdown으로 볼 수 있으며, 기록 정보를 펼치면 파일 경로와 커밋을 확인할 수 있음.
- **연말 편지함**에 개봉한 결산이 해마다 한 통씩 쌓임.
  - 연도를 누르면 현재 허용한 기록으로 해당 연도의 이야기를 다시 볼 수 있음.
  - 12월에는 모서리에 도착 예고가 표시되고 개봉 가능한 결산이 있을 때만 큰 봉투로 바뀜.
  - 12월 20~31일에 개봉하면 그해 편지가 편지함에 추가됨.
  - 이야기에는 12월 20일까지, 연간 통계에는 12월 31일까지의 기록이 반영됨.

![새 연말 결산 봉투와 이전에 개봉한 연도](assets/rewind-ready-ko.png)

- 브라우저의 첫 번째 선호 언어가 한국어이면 대시보드와 Rewind가 한국어로 열리고 그 외에는 영어로 열림.
  - 상단의 **EN** 또는 **한글** 버튼으로 전환하거나 주소에 `?lang=en` 또는 `?lang=ko`를 지정함.
  - 기본 언어를 고정하려면 `AGENT2TOPIC_LANGUAGE` 환경 변수에 `ko` 또는 `en`을 지정함.
  - 자동 모드에서 새로 저장한 개인용 Rewind HTML은 파일을 여는 브라우저의 언어를 따름.
  - 직접 선택한 언어는 저장한 파일에 유지되며 프로젝트명과 기록 원문은 그대로 표시됨.

- `a2t dashboard`는 비어 있는 로컬 포트를 선택하므로 Log2Topic과 함께 사용할 수 있음.
  - `a2t view`는 기본 포트 8000을 유지함.
- Windows 소스 배포본에서 `Dashboard.bat`를 더블클릭하면 대시보드가 열림.
  - 작업공간에서 `a2t shortcut`을 실행하면 해당 공간 전용 바로가기를 바탕 화면에 생성함.
  - 외부 폴더는 `a2t --vault-dir PATH shortcut`으로 지정함.
  - `--output PATH.lnk`를 사용하면 저장 경로를 선택할 수 있음.
  - 기존 파일은 덮어쓰지 않음.
  - 바로가기는 터미널 창과 업데이트 확인 없이 대시보드를 열며 마지막 탭을 닫으면 로컬 서버가 종료됨.
- `a2t tray`로 선택형 트레이 아이콘을 띄울 수 있음.
  - `a2t shortcut --tray`는 트레이 실행용 바로가기를 만듦.
  - 아이콘을 더블클릭하거나 **대시보드 열기**를 선택함.
  - **트레이 종료**로 아이콘을 닫음.
  - 자동 시작, 자동 분류, 예약 작업을 등록하지 않음.

- 날짜별 일지는 기본적으로 **주제별** 보기로 열림.
  - 본문과 목차에서 H1~H5의 상위 경로가 같은 주제를 처음 등장한 위치에 한 번만 표시함.
  - 각 주제에 직접 기록한 H6 작업은 기록 순서대로 하위 주제보다 먼저 표시함.
  - 제목이 같아도 상위 경로가 다른 주제와 개별 작업은 각각 유지함.
- **시간순** 보기에서는 원문 ID 주석의 순번으로 같은 파일 안의 작성 순서를 복원함.
  - 순번이 없는 기존 기록은 파일에 있는 순서대로 먼저 표시함.
  - 앞부분에 작업이 추가되면 뒤쪽 줄 번호가 달라질 수 있으므로 원문 참조에는 ID를 사용함.
- **Markdown** 보기에서는 원문을 확인할 수 있음.
- 보기 전환은 일지 파일과 원문 ID를 변경하지 않음.

---

<a id="commands"></a>

## 세션과 주제 관리

- 터미널에서 `a2t privacy`를 실행한 뒤 대상과 작업을 선택함.
  - 로컬 대시보드는 기록별 결산 포함 여부를 변경할 수 있으며 차단·삭제와 공개 승인은 CLI로 관리함.
  - `a2t privacy list --json`으로 직접 설정과 상위 주제에서 상속한 설정, 열람 가능 건수, 결산 후보 수와 세션 참조를 확인함.
  - `a2t privacy inspect --topic "Projects/Alpha" --json`으로 하위 주제를 포함한 원문 ID와 적용 상태를 확인함.
  - 세션은 `--current-session` 또는 `--session-ref REF`로 선택함.
  - 세션을 확인할 수 없는 원문은 날짜나 제목으로 소속을 추정하지 않음.

| 작업 | 적용 결과 |
|---|---|
| `exclude` / `include` | 기록과 일반 검색을 유지하고 `a2t search --for-recap`의 결산 후보 포함 여부를 설정함 |
| `block` / `unblock` | 원문을 보존하면서 검색·뷰어·재처리에서 숨기고 새 기록을 거부하거나 차단을 해제함 |
| `delete` | 확인한 원문 전체와 관리 사본을 정리하고 이후 수집 정책은 유지함 |
| `delete-block` | 차단을 먼저 적용한 뒤 확인한 원문과 관리 사본을 정리함 |
| `detach` | 다른 분류가 남는 공유 기록에서 선택한 분류 연결만 해제하고 원문과 헤딩 및 ID는 유지함 |

```sh
a2t privacy exclude --topic "Projects/Alpha/Planning"
a2t privacy delete --topic "Projects/Alpha/Testing" --json
a2t privacy delete --topic "Projects/Alpha/Testing" --confirm TOKEN
```

- 결산에서는 제외 설정이 우선함.
  - 수집 허용 여부가 불명확한 과거 기록은 명시적으로 포함한 범위에서만 결산 후보가 됨.
  - 결산 후보 조회는 자동 결산이나 보고서 작성까지 실행하지 않음.
- 첫 차단은 보호 모드를 활성화하고 출처를 검증할 수 없는 대기 요청도 폐기함.
  - 자동 기록에 사용할 프로젝트와 주제의 허용 설정을 확인함.
  - 차단 해제 시 보존한 원문을 다시 표시하며 누락된 대화나 삭제한 원문을 소급 수집하지 않음.
  - 차단 중에는 혼합 일지에서 확인된 항목만 표시하고 첨부 직접 조회를 중단함.
  - 색인 갱신이 중단되면 `a2t update`로 갱신할 때까지 이전 색인을 읽지 않음.
- 삭제 전 미리보기에서 원문 ID와 관련 주제, 대기 요청, 첨부, 백업 및 비공개 문서의 영향을 확인함.
  - 확인한 경우에만 `TOKEN`을 미리보기의 `confirm` 값으로 바꿔 실행함.
  - `delete-block`과 `detach`도 같은 절차를 따름.
  - `--id ID`로 개별 기록 조회, 결산 포함·제외 및 삭제가 가능함.
  - 원문이나 정책이 바뀌면 미리보기를 다시 실행함.
  - 정리 중에는 접근을 중단하고 작업이 중단되면 `a2t privacy resume`으로 재개함.
- 삭제할 원문의 백업을 새로 만들지 않음.
  - 첨부와 불확실한 백업 및 사용자 편집본은 보존하고 `partial` 결과에 점검할 범주를 표시함.
  - 파일 탐색기에서 원문을 여는 동작, 외부 사본, Git 이력 및 원래 대화 기록은 통제 범위 밖임.
  - 규칙과 세션 참조 및 복구 상태가 저장되는 `scripts/.runtime/recordings/` 폴더를 작업 공간과 함께 보존함.

## 월·분기·연간 기록 집계

```sh
a2t recap --period 2026-04
a2t recap --period 2026-Q2 --topic "Projects/Alpha" --compact
a2t recap --period 2026 --compact --limit 5 --max-chars 1200
```

- 일지 파일명에서 얻은 기록일을 기준으로 달력의 월·분기·연도별 활동을 조회함.
  - 시작일은 포함하고 다음 기간의 첫날은 제외함.
  - 월별 건수가 0이면 해당 범위에서 확인된 기록이 없다는 뜻임.
- 차단과 결산 제외 설정을 모든 수치에 먼저 적용함.
  - 수집 허용 여부가 불명확한 이전 기록은 직접 범위를 선택해야 집계됨.
  - `a2t privacy list`로 대상을 확인한 뒤 필요한 경우에만 `a2t privacy include --topic "Projects/Alpha"`로 포함함.
- `record_count`와 `month_counts`는 허용된 원문을 식별자별로 한 번씩 집계함.
  - `total_entries`는 검토할 성과 후보 수이며 실제 성과로 확정하려면 근거 확인이 필요함.
  - 완료 상태와 상태 미상의 기록은 후보에 포함함.
  - 보류·기각·대체된 기록과 결산 작성 기록인 `kind=recap`은 활동 수에만 포함함.
  - 다음 해에 정정한 원문도 이전 기간의 후보에서 제외함.
  - 응답 공간이 충분하면 `corrections`에 허용된 정정 원문의 식별자와 실제 기록일을 표시함.
- `--topic`은 모든 분류 경로에서 해당 주제와 하위 주제를 찾음.
  - 프로젝트별 건수는 기본 분류의 상위 두 단계에 한 번만 귀속함.
  - 프로젝트별로 최신 후보를 한 건씩 번갈아 보여줌.
  - 프로젝트가 많으면 `--topic`으로 범위를 좁혀 확인함.
- `undated_in_scope`는 허용된 주제 범위에서 날짜가 불분명한 기록 수이며 기간 합계에서 제외함.
  - `pending_in_scope`는 기간과 적용 범위를 확인할 수 있는 미처리 기록 수임.
  - 세션 제외 규칙이 있으면 세션 정보를 확인할 수 없는 구형 저장 내역은 미처리 건수에서 빠질 수 있음.
- 집계 시 현재 색인과 정책 및 대기열의 범위 정보만 읽음.
  - 일지 원문과 생성 문서를 열거나 색인 갱신·기록 복구·초안 작성·예약 실행을 수행하지 않음.
  - 일지를 직접 수정한 경우 별도로 `a2t update`를 실행해야 변경 사항이 반영됨.
- `--compact`의 기본값은 후보 최대 5건과 메타데이터를 포함한 전체 JSON 1,200자임.
  - `--json`의 기본값은 후보 최대 10건과 전체 JSON 12,000자임.
  - 동일한 색인과 조회 조건에서 `next_offset` 값을 다음 호출의 `--offset`에 전달함.
  - 필수 요약과 후보 한 건이 들어가지 않으면 `--max-chars`를 늘려야 함.

## 비공개 월간·분기·연간 결산

- 외부 작업 공간을 쓰는 경우 모든 명령에서 `recap` 또는 `view` 앞에 `--vault-dir PATH`를 지정함.
- 뷰어 홈의 **프로젝트 지도**에서 열람할 수 있는 전체 기록을 탐색함.
  - 프로젝트와 하위 주제를 선택한 뒤 최근 기록 목록에서 원문 한 건을 열 수 있음.
  - 제목·주제·날짜 검색과 기간 필터를 함께 사용할 수 있음.
  - **문서**에서 기존 폴더와 일지 전체를 열 수 있음.
  - 결산에서만 제외한 기록은 홈에 남으며 차단한 세션과 주제는 표시되지 않음.
- **내 결산**에서 월·분기·연도를 선택함.
  - 월간은 **히트맵**으로 열림.
  - 분기는 세 달의 대표 후보를 모아 **히트맵**으로 표시함.
  - 연간은 월별 흐름과 그룹별 또는 프로젝트별 **히트맵**으로 열림.
  - 모든 기간에서 **한눈에**, **칸반**, **히트맵**으로 전환할 수 있음.
  - 프로젝트 도형과 색상은 분류 경로에 따라 로컬에서 정해짐.
- 히트맵의 면적 기준을 후보 기록 수 또는 기록일 수로 선택할 수 있음.
  - 같은 날 같은 그룹의 여러 프로젝트에 기록하면 그룹별 보기에서 하루로 계산함.
  - 작은 타일에는 프로젝트 아이콘을 표시하고 오른쪽이나 아래 목록에는 순위를 표시함.
- 프로젝트를 열고 **전체 후보**를 선택하면 재검토할 기록부터 20건씩 볼 수 있음.
- 그룹이 있으면 매월 그룹별로, 없으면 프로젝트별로 대표 후보를 최대 3건 선별함.
  - 사용자가 확정한 사례를 우선하고 직접 작성한 결과, 완료 상태, 기록 유형, 제목과 검증 항목 등을 참고함.
  - 같은 제목과 겹치는 근거는 중복 선정을 피하고 다른 하위 주제에 가중치를 둠.
  - **선정 이유와 근거**에서 선별 기준과 원문 식별자를 확인할 수 있음.
  - 선별만으로 성과가 확정되지는 않음.
  - 근거가 부족하면 대표 후보가 없을 수 있음.
- `show`와 **내 결산**은 현재 허용 범위에서 추가 기록과 정정을 반영하는 읽기 전용 미리보기임.
  - `show`의 기본 출력은 여러 그룹 또는 프로젝트의 대표 후보를 우선해 총 3건까지 표시함.
  - `--all`로 모든 후보를 조회할 수 있음.
  - 뷰어는 사용자가 적은 결과가 없을 때 확인한 원문을 최대 160자까지 발췌하며 이 발췌문은 초안에 저장하지 않음.
- `refresh`는 선택한 기간의 비공개 초안을 저장함.
  - 같은 주기로 이미 준비한 다른 기간은 입력이 바뀐 경우에만 갱신함.
  - 기준일 이후의 기록은 제외하고 입력이 같으면 기존 파일과 기준 시각을 유지함.
  - 대기 기록 복구, 인공지능 호출 및 외부 전송은 수행하지 않음.

```sh
a2t recap show --period 2026-04
a2t recap refresh --period 2026-04
a2t recap show --period 2026-04 --project "Projects/Alpha" --all
a2t view --no-update-check
```

### 사례 수정과 확정

- `show` 결과의 원문 식별자와 버전을 확인함.
  - 아래 PowerShell 예시의 `ID`를 실제 식별자로 교체함.
  - 첫 저장은 `--revision 0`을 사용함.
  - 이후에는 현재 버전이 일치할 때만 수정한 항목을 병합함.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
a2t source --compact --id ID --max-chars 800
'{"problem":"간헐적 오류","my_role":"재현 조건 설계","team_role":"코드 수정","outcome":"오류 재현","verification":"시험"}' |
  a2t recap review --period 2026-04 --id ID --revision 0 --stdin
a2t recap show --period 2026-04 --id ID
a2t recap review --period 2026-04 --id ID --revision 1 --state confirmed
a2t recap refresh --period 2026-04
```

- 수정한 사례는 기본적으로 검토 중인 초안임.
  - `--add-id ID`를 반복해 다른 달이나 분기의 근거도 연결할 수 있음.
  - `--remove-id ID`로 보조 근거를 분리하면 그 근거를 다른 사례에서 사용할 수 있음.
  - 정정된 보조 근거는 기존 식별자 제거와 새 식별자 추가를 한 번에 지정함.
  - `--state confirmed`는 본인 역할과 결과를 작성한 사례를 비공개로 확정함.
  - 원문 지문이 바뀌면 재검토 대상으로 표시함.
  - 개인 기여도와 수치의 타당성은 사용자가 확인함.
  - `recap review --help`에서 인공지능 역할, 비교 조건, 표본 수, 귀속 월, 공개용 문장 등 지원 항목을 확인함.
- `--state excluded`로 사례를 후보 목록에서 제외함.
  - `show --id ID`로 버전을 확인하고 `--state draft`로 복원함.
  - 집계 수치에서도 제외하려면 `privacy exclude`를 사용함.
- `Career/private/`에 자동 초안과 사용자 사례를 별도 파일로 저장함.
  - 사용자 수정 후에는 이전 자동 초안을 무효화함.
  - 연결한 원문이 차단·삭제되면 결산에서 해당 사례를 숨김.
  - 사용자가 작성한 파일은 보존되므로 별도로 점검해야 함.
  - Git 추적에서 제외된 평문 파일이므로 작업 공간 접근 권한을 관리해야 함.
- 선택형 `a2t-career` 스킬 원본은 저장소의 `skills/a2t-career/`와 설치 경로의 `share/agent2topic/skills/a2t-career/`에 포함됨.
  - 전역 스킬을 자동 설치하지 않음.

### 분기 포트폴리오

- **내 결산**에서 분기를 선택하고 **분기 포트폴리오**를 열면 새 사례, 기존 사례 갱신, 검증 단계 변경, 재검토 대상과 대표 후보를 확인할 수 있음.
  - 히트맵은 활동 비중을 표시함.
  - 실적 합계에는 사용자가 확정하고 `credit_period`로 해당 분기에 귀속시킨 사례만 포함함.
  - 같은 사례에 다른 분기의 근거를 추가해도 실적을 중복 집계하지 않음.
  - 월간 초안이나 월말 예약 없이도 허용된 기록으로 작성할 수 있음.
- 분기 초안은 `Career/private/quarterly/YYYY-Qn.json`에 저장함.
  - `review`는 원본 사례의 버전과 이전 문장을 별도로 보존함.
  - 사용자 편집을 감지한 자동 생성 파일은 덮어쓰지 않고 갱신을 중단함.
  - `--focus validation`은 근거를 공유하면서 검증 조건과 전후 결과를 앞에 배치함.

```powershell
a2t recap show --period 2026-Q2
'{"credit_period":"2026-04","verified_on":"2026-06-15","my_role":"시험 설계","outcome":"오류 재현"}' |
  a2t recap review --period 2026-Q2 --id ID --revision 0 --add-id OTHER_ID --stdin
a2t recap show --period 2026-Q2 --id ID --focus validation
a2t recap refresh --period 2026-Q2
```

### 연간 종합 결산

- 월간·분기 초안을 작성한 적이 없어도 기존 색인에서 연간 결산을 시작할 수 있음.
  - 월별 기록 수를 비교해 첫 기록 월부터 마지막 기록 월까지의 변화를 표시함.
  - 월별 막대를 선택하면 해당 월의 카드 보드가 열림.
  - **연간 결산 상세**에서 검토 범위, 주요 프로젝트, 커리어 문장, 수치 합계와 근거를 확인함.

```sh
a2t recap show --period 2025
a2t recap show --period 2025 --project Projects/Alpha --all
a2t recap refresh --period 2025
```

- 실적은 해당 연도에 귀속 월(`credit_period`)을 지정한 확정 사례만 집계함.
  - 다른 연도에 추가된 검증 근거는 실적으로 다시 세지 않음.
  - 근거 수는 사례·대표 후보의 중복을 뺀 원문 수와 수동 증빙 수를 합산함.
  - `recap review --period 2025`로 판단이 바뀐 계기(`turning_point`)와 커리어 문장(`career_statement`)을 기록할 수 있음.
  - 기본 조회는 커리어 문장, 원문 정정, 수동 증빙을 각각 최대 3건까지 표시함.
  - `--all`은 전체 목록을 표시하고 프로젝트·ID 필터는 연간 총계를 유지한 채 상세 항목을 좁힘.
- 합산 가능한 측정에만 `"aggregation":"sum"`을 지정함.
  - 확정 실적 2건 이상에서 지표(`metric`), 단위, 비교 대상, 조건, 표본 수와 제외 범위가 일치해야 함.
  - 변경 전후 값이 숫자일 때만 더하며 백분율과 dB는 제외함.
- 근거가 없는 달은 **미확인**으로 남김.
  - **실적 없음**은 직접 확인한 달에만 지정하며 입력이 달라지면 다시 검토함.
  - 기록 대기, 검토 전, 확정 실적, 예정 월을 구분함.
- 수동 증빙은 결산에 명시적으로 포함한 주제에 날짜와 짧은 출처명만 연결함.
  - 파일 경로나 URL은 받지 않으며 외부 자료를 읽지 않음.
  - `show`의 `annual.annotations_revision`을 사용하며 최초 값은 0임.
  - 전달한 목록만 통째로 교체하며 빈 목록을 전달하면 해당 항목을 지움.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
'{"sources":[{"date":"2025-04-10","source":"Test report","topic":"Projects/Alpha/Testing"}],"no_results":["2025-05"]}' | a2t recap annotate --period 2025 --revision 0 --stdin
a2t recap refresh --period 2025
```

- 자동 생성한 초안은 `Career/private/annual/`에 저장함.
  - 직접 지정한 내용은 초안이 무효화돼도 `Career/private/annotations/`에 별도로 보존함.
  - 차단·제외한 주제의 증빙은 결산 조회에서 숨김.

### Rewind 연말 이야기와 포트폴리오 출력

- **연말 결산 열기**로 현지 날짜 기준 12월 20일부터 31일까지 처음 개봉할 수 있음.
  - 지난 연도의 미개봉 결산도 다음 개봉 기간에 열 수 있음.
  - 해당 연도 12월 20일까지의 허용 기록이 있어야 개봉됨.
  - 연간 통계와 포트폴리오는 12월 31일까지의 기록을 반영함.
  - 연간 페이지 조회만으로는 개봉되지 않음.
- 작업공간에 연도와 최초 개봉일만 저장함.
  - 개봉 후에는 연중 다시 볼 수 있으며 현재 허용한 기록으로 재계산함.
  - 이미 내려받은 개인용 HTML에는 이후의 삭제나 제외 설정이 반영되지 않음.

- **내 결산 → 회고 카드**에서 월간·분기·연간 회고 카드를 재생함.
  - 연간 카드는 입력을 기다리며 월간·분기 카드는 기본 6초마다 바뀜.
  - 근거를 펼치거나 브라우저 탭을 벗어나면 자동으로 멈춤.
  - 동작 줄이기를 설정한 환경에서는 재생 버튼으로 시작함.
  - 월간·분기 카드의 **영상 보기**로 개인용 영상을 만듦.
  - 연간 이야기에는 프로젝트명이 표시되며 일지 원문은 포함되지 않음.
  - **공개본 미리보기**에는 별도로 승인한 유효한 버전만 표시함.
- 연간 Rewind는 결산에 포함된 후보에서 최대 일곱 가지 이야기를 찾음.
  - 같은 프로젝트의 연속 기록일, 월간 1위 교체, 두 프로젝트의 공통 기록일을 비교함.
  - 자주 기록한 활동 유형, 하루에 기록한 프로젝트 수, 14일 이상 공백 후 재등장, 연도 내 뒤늦은 첫 등장을 찾음.
  - 날짜는 기록일을 뜻하며 작업 시간, 실제 프로젝트 시작일, 확정 실적을 추정하지 않음.
  - **답 열어보기**를 누르면 자동 재생이 멈추고 **기록 예시 보기**에서 근거를 확인할 수 있음.
  - 조건에 맞는 이야기가 없으면 기본 회고 카드를 표시함.
  - 뷰어를 열 때마다 현재 결산 범위로 다시 계산하며 기존 월간·분기·연간 초안은 그대로 유지됨.
- 대시보드의 **연말 결산 열기**를 누르면 브라우저 크기에 맞춰 개인용 Rewind를 표시함.
  - 개봉 가능한 봉투를 눌러도 밀랍이 떨어지고 편지가 펼쳐진 뒤 원형 달력이 나타남.
  - 저장한 HTML에서는 밀랍을 눌러 시작하며 **건너뛰기**를 누르면 바로 첫 기록을 볼 수 있음.
  - 원형 달력의 긴 눈금은 기록을 남긴 날을 뜻함.
  - 가운데 숫자를 누르면 월별 기록일 수를 확인할 수 있음.
  - 책등에는 기록일 수가 많은 프로젝트를 최대 4개까지 표시함.
    - 같은 일수라면 기록 수가 많은 프로젝트를 앞에 표시함.
    - 책을 펼치면 프로젝트 요약과 세부 분류별 기록 수, 기간, 기록일 수가 나타남.
    - 한 권을 펼친 뒤 다른 책을 더 읽거나 다음 이야기로 갈 수 있음.
  - 연속 기록 패스를 뒤집으면 날짜별 표시가 나타남.
  - 결과 공개가 끝나면 **다음 이야기 →**가 나타남.
    - 오른쪽 방향키로 안내된 동작을 실행하고 결과가 나타난 뒤 다시 누르면 다음 장면으로 이동함.
    - 왼쪽 방향키로 돌아가면 이미 확인한 결과가 유지됨.
  - 자동 재생을 켜기 전까지 각 장면에서 입력을 기다림.
    - 대기 중에도 음악과 움직임이 이어짐.
    - 기기에서 동작 줄이기를 설정하면 장면이 정지함.
    - 음표와 별 아이콘으로 음악과 효과음을 각각 끌 수 있음.
  - 카드 아이콘으로 근거와 공개본 미리보기 화면을 열 수 있음.
  - 마지막 장면에서 앞으로 이동하거나 닫으면 연간 통계로 돌아감.
  - 내려받기 화살표로 프로젝트명과 세부 분류명, 기록일, 집계 수치, 음악을 포함한 개인용 HTML을 저장함.
  - 개인용 Rewind는 FFmpeg 없이 동작함.
  - 기록 패턴에 따라 테마곡 세 곡 중 한 곡을 자동으로 선택함.
    - 한 프로젝트의 후보 비중이 70% 이상이면 **In Orbit**을 재생함.
    - 그 외에 한 프로젝트에 14일 이상 연속 기록이 있으면 **Day by Day**를 재생함.
    - 두 조건에 해당하지 않고 프로젝트가 3개 이상이며 최상위 비중이 60% 미만이면 **Crossfade**를 재생함.
    - 그 밖의 경우에는 **Day by Day**를 사용함.
  - 선택된 테마곡은 개인용 HTML에 포함되며 외부 음원 파일을 읽지 않음.
  - 파일은 자바스크립트를 지원하는 브라우저에서 오프라인으로 열 수 있음.
  - 개인용 파일에는 활동 통계가 포함되며 나중에 기록을 제외해도 이미 저장한 파일은 변경되지 않음.
  - 일반 MP4와 공개 승인용 영상은 선택 없이 재생됨.
- 카드 재생과 제출용 HTML은 기본 설치로 사용할 수 있음.
  - PDF와 PNG는 `python -m pip install "agent2topic[export]"`와 한글을 지원하는 TrueType 글꼴이 필요함.
  - Windows의 기본 글꼴은 맑은 고딕임.
  - 명령줄에서는 `--font`로 문서에 포함할 수 있는 글꼴을 지정할 수 있음.
  - 영상 생성에는 `PATH`에 등록된 FFmpeg와 libx264 인코더도 필요함.

#### 공개할 내용 검토

1. 사례 검토 시 역할과 결과를 확인하고 귀속 월을 지정함.
   - 공개용 제목(`public_title`, 50자), 역할(`public_role`, 100자), 결과(`public_copy`, 160자), 증빙 요약(`public_evidence`, 100자)을 따로 작성함.
   - 경로, 주소, 원문 식별자와 개인 정보를 넣지 않음.
2. `approve`로 해당 버전의 공개 문장만 미리 확인함.
   - 지표, 변경 전후 값, 단위, 비교 대상, 조건과 선택한 표본·제외 범위까지 공개하려면 미리보기와 승인에 모두 `--include-metric`을 붙임.
   - 미리보기에서 이름과 사내 식별자를 직접 확인하고 승인할 때만 반환된 `confirm` 값을 사용함.
3. `export`로 전체 승인 목록을 다시 확인함.
   - 뷰어에서 다운로드하거나 전체 목록의 `confirm` 값으로 작업공간 밖의 새 폴더에 저장함.
   - 공개 승인 버전이 없으면 출력하지 않음.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
'{"my_role":"시험 설계","outcome":"반복 검증 완료","credit_period":"2025-04","public_title":"빌드 검증","public_role":"테스트 설계","public_copy":"오류 조건 재현","public_evidence":"반복 시험 결과"}' | a2t recap review --period 2025 --id ID --revision 0 --state confirmed --stdin
a2t recap approve --period 2025 --id ID --revision 1
a2t recap approve --period 2025 --id ID --revision 1 --confirm CASE_TOKEN
a2t recap export --period 2025
a2t recap export --period 2025 --confirm EXPORT_TOKEN --output ./portfolio-2025 --format all
a2t recap revoke --period 2025 --id ID --revision 1
```

- `--format`에서 `html`(기본), `pdf`, `cards`(PNG), `mp4`, `movie`(영상 내장 HTML), `all`을 선택함.
  - 영상 내장 HTML은 네트워크 연결 없이 화면 폭에 맞춰 재생할 수 있음.
  - 사례 수정, 근거 변경, 공개 승인 취소와 결산 범위 변경은 이후 출력에 반영함.
  - 이미 내려받은 파일은 자동으로 회수되지 않음.
  - 자동 예약은 공개를 승인하거나 파일을 외부로 전송하지 않음.

### Windows 월말·분기말·연말 예약

```sh
a2t recap schedule enable --at 18:00 --timezone +09:00
a2t recap schedule enable --cycle quarterly --at 18:00 --timezone +09:00
a2t recap schedule status --cycle quarterly
a2t recap schedule enable --cycle annual --at 18:00 --timezone +09:00
a2t recap schedule status --cycle annual
a2t recap schedule status
a2t recap schedule pause
a2t recap schedule resume
a2t recap schedule disable
```

- 예약과 알림은 기본적으로 꺼져 있음.
  - 월간·분기·연간 중 원하는 주기만 `enable`로 등록함.
  - 주기를 생략하면 월간이며 `pause`, `resume`, `disable`에도 `--cycle quarterly` 또는 `--cycle annual`을 붙여 해당 주기를 제어함.
  - 한 작업 공간의 다음 마감 중 가장 이른 시각에 Windows 작업 한 건을 예약함.
  - 분기 마감은 3월, 6월, 9월, 12월 말일임.
  - 연간 마감은 설정한 시간대의 12월 31일임.
  - `run`은 활성화한 모든 주기의 마감을 함께 확인하며 마감이 겹쳐도 완료 알림은 한 번만 표시함.
  - 시간대는 `local`, `UTC`, 고정 시차 또는 설치된 표준 시간대 이름을 지원함.
  - `--notify`를 추가하면 업무 내용 없이 완료를 한 번 알림.
  - 설치 경로나 시간대가 바뀌면 다시 설정함.
- 에이전트를 열지 않아도 실행되며 장치와 계정이 다시 사용 가능해지면 놓친 기간을 보완함.
  - 최초 설정 전과 의도적으로 정지한 기간은 건너뜀.
  - `pause`와 `resume`은 예약만 제어함.
  - `policy pause`는 수집만 정지함.
  - `recap schedule pause-all`과 `resume-all`은 두 동작을 함께 제어함.
  - `disable`은 예약을 해제하고 기존 초안은 보존함.
- `status`에서 예약 등록 여부, 마지막 성공 시각, 미완료 상태, 다음 실행 시각을 확인함.
  - 색인 문제를 해결한 뒤 `a2t recap schedule run`으로 누락분을 다시 시도함.
  - 수동 갱신은 예약 여부와 관계없이 지원 운영체제에서 사용할 수 있음.

## CLI 명령어 요약 (`a2t` / `agent2topic`)

| 명령어 | 설명 |
| :--- | :--- |
| `a2t import [--year YYYY] [--include-archived] [--json]` | 22종의 로컬 기록을 미리보고 `--confirm TOKEN`으로 확정함. 보호된 일지에서 `--sync`로 허용 범위의 새 기록을 가져옴 |
| `a2t storage [show\|clean\|disable] [--json]` | 파일 용량을 확인하고 백업 정리를 미리 보거나 자동 정리를 해제함 |
| `a2t rewind [--year YYYY] [--no-browser] [--port PORT]` | 통합 일지의 연간 결산을 열고 `--sessions`로 기존 세션을 별도 미리보기함 |
| `a2t connect [--json]` | 지원하는 로컬 기록 출처와 현재 작업공간의 가져오기 명령, 훅 설정을 출력함 |
| `a2t init [--here] [--mode MODE] [--json]` | `Workspace/Daily_Logs/`, `attachments/`, `Classification_Rules.md` 초기 생성. `work` 또는 `personal`을 지정하면 수집 보호를 적용함 |
| `a2t update [--incremental] [--dry-run \| --rebuild-ids] [--json]` | Python 분류기를 실행하여 `Subject/`, `Topic_Reviews/`, 검색 색인 갱신 |
| `a2t rules [--compact --query "Alpha"] [--json]` | 전체 분류 규칙 조회 또는 경량 모드에서 말단 경로 검색 |
| `a2t rule-add --path "..." [--keywords "..."] [--json]` | 규칙표에 새 카테고리 경로 행 자동 삽입 |
| `a2t append --path "Projects/Alpha/Auth" --title "Login" --kind bugfix --files "src/login.py" --content "Fixed timeout" --create-rule` | 독립 기록 추가와 색인 갱신. 여러 줄의 본문은 `--stdin`으로 입력 |
| `a2t search [--compact] [--query "..."] [--sort relevance\|latest\|decision] [--quantity "200 ms"] [--deep]` | `--topic`, `--file`, `--kind`, `--state`, `--commit`, `--agent`, `--session`으로 필터링. 검색어 변형에 `--alias a=b`, `--flex-space` 사용 가능 |
| `a2t context --topic "Projects/Alpha" [--compact] [--mode index\|entries\|review]` | 경량 모드는 색인이 기본값. `entries`는 본문 미리보기, `review`는 남은 공간에 리뷰 추가 |
| `a2t status [--compact] [--json]` | 경량 모드는 집계만 반환함. 전체 JSON에는 검토 필요 항목이 포함됨 |
| `a2t recover [--dry-run] [--task-id KEY] [--limit 1] [--json]` | 미완료 기록 조회와 복구 |
| `codex-hook`, `claude-hook`, `gemini-hook`, `agent-hook --agent ID` | 표준 입력에서 에이전트 이벤트를 읽고 JSON 응답을 반환함 |
| `a2t policy check --path "Projects/Alpha" --json` | 업무 요약 작성 전 현재 턴의 자동 기록 허용 여부를 확인함 |
| `a2t privacy list --json` | 세션·주제별 차단 및 결산 포함 상태와 적용 범위 확인 |
| `a2t recap --period 2026-Q2 [--topic "Projects/Alpha"] [--compact]` | 월·분기·연도별 활동 수와 프로젝트별 성과 후보 조회 |
| `a2t classify --source-id <ID> --path "..."` | 특정 `Source ID`에 수동 `Category:` 지정 또는 해제(`--clear-manual`) |
| `a2t source --id SOURCE_ID [--compact] [--around "phrase" \| --offset N] [--max-chars N] [--json]` | 문자 위치 또는 첫 일치 문구 주변의 원문 조회. 한도를 지정한 JSON은 원문 위치를 포함하고 중복 색인 필드를 생략 |
| `a2t dashboard` | 비어 있는 로컬 포트로 대시보드 열기 |
| `a2t view [--port 8000] [--refresh]` | 로컬 대시보드와 문서 뷰어 실행 |
| `a2t version [--check] [--json]` | 설치 정보 확인 및 설치 경로에 맞는 최신 버전 수동 조회 |
| `a2t upgrade [--dry-run] [--version X.Y.Z] [--yes] [--json]` | 프로그램 업그레이드 미리 보기 및 설치 |

---

## 업데이트 방법

- 2.0.0부터 `a2t upgrade --dry-run`으로 대상 버전과 실행 명령을 확인한 후 `a2t upgrade`로 설치를 승인함.
  - 기존 `a2t update`는 일지 색인 갱신에 사용함.
- 1.2.0 이하에서는 처음 설치한 환경에서 아래 명령 중 하나로 먼저 업그레이드함.

| 설치 방식 | 업데이트 명령 |
| --- | --- |
| pip | `python -m pip install --upgrade agent2topic` |
| uv | `uv tool upgrade agent2topic` |
| pipx | `pipx upgrade agent2topic` |
| Git | `git pull --ff-only` |

- `a2t version --check`는 pip·uv tool·pipx 설치 시 PyPI를, 소스 설치 시 GitHub 릴리즈를 조회함.
  - `--repo`는 조회에만 적용함.
  - Git은 공식 저장소의 변경 사항 없는 `main`에서 지정한 릴리즈 태그까지 fast-forward 방식으로만 갱신함.
  - 소스 압축 파일은 수동 설치가 필요함.
- `--version X.Y.Z`로 정식 버전을 지정할 수 있음.
  - 이전 버전으로의 변경은 차단함.
  - 비대화형 설치에는 `--yes`가 필요함.
  - Windows에서는 실행 파일이 종료된 뒤 설치하므로 `started` 응답의 결과 파일에서 `upgraded` 또는 `error`를 확인함.
  - 설치 버전은 `a2t --version`으로 확인함.
- 기록 작업을 마친 뒤 업그레이드함.
  - 외부 작업 공간은 `a2t --vault-dir PATH upgrade --dry-run`으로 지정함.
  - 선택하거나 자동으로 찾은 작업 공간의 분류 규칙과 색인 버전, 미처리·보류 기록을 검사함.
  - 작업 공간을 찾지 못하면 대기열 검사를 생략함.
- 뷰어는 24시간마다 한 번 최신 버전을 조회하고 결과를 작업 공간 밖에 저장함.
  - 일지 내용은 전송하지 않음.
  - `a2t view --no-update-check` 또는 `AGENT2TOPIC_NO_UPDATE_CHECK=1`로 자동 조회를 끌 수 있음.
  - 기록·검색·훅은 자동 조회하지 않음.
  - 뷰어에서는 설치를 실행할 수 없음.

---

## 테스트 실행

```powershell
python -B -m unittest discover -s tests
```

## 라이선스

이 프로젝트는 [GNU General Public License v3.0 (GPL-3.0)](LICENSE)로 배포됩니다.
