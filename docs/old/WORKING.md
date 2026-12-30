> 옛 판(`src/`, `team-server/`)의 문서입니다. 2026-12-30 에 새 판(`tool/`, `server/`)으로 바꿨습니다. 새 판은 [README](../../README.md) 를 보세요.

# 비용을 아끼며 여러 프로젝트 챙기기

VS Code 를 주로 쓰고 Copilot, Claude Code, pi 를 함께 쓰는 한 사람을 위한 순서입니다. 요금과 VS Code 설정은 2026-12-30 에 공식 문서로 확인했고, 실제 VS Code 에서 돌려 보지는 못했습니다. 마지막의 [직접 확인하기](#직접-확인하기) 로 보세요.

## 처음 한 번

**1. 프로젝트마다** 그 저장소에서 `share-info init --vscode` (pi 도 쓰면 `--pi` 를 더함) 뒤에 `share-info doctor`. `안내 글` 줄이 `확인` 이면 Copilot 이 같은 안내를 두 번 싣고 있다는 뜻이고, 고치는 법이 함께 나옵니다.

**2. VS Code 사용자 설정** (`Preferences: Open User Settings (JSON)`)

```json
"sessions.list.inboxEnabled": true
```

`Chat: Open Agents window` 에서 Inbox 를 켜면 여러 프로젝트의 Copilot·Claude Code 세션 가운데 나를 기다리는 것이 위에 모입니다. pi 세션은 나오지 않습니다.

`"sessions.list.needsYou.enabled": true` 는 켜지 않았습니다. 글로 물어보고 끝난 세션까지 찾아 주지만, **세션 제목과 마지막 글을 Copilot 모델로 보냅니다.** 회사 정책을 확인한 뒤 직접 켜세요.

**3. VS Code 사용자 작업** (`Tasks: Open User Tasks`). `Tasks: Run Task` 에서 고르면 PC 와 서버의 할 일을 한 번에 봅니다. 서버 주소가 들어가므로 저장소에 커밋하지 마세요. 서버에서 `share-info init --pi` 를 한 번 했어야 이 경로가 생깁니다.

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "오늘 볼 것",
      "type": "shell",
      "command": "share-info today; ssh 사용자@서버 .share-info/bin/share-info today",
      "problemMatcher": []
    }
  ]
}
```

**4. Copilot 코드 리뷰를 쓰면** 저장소의 리뷰 등급 기본값을 Lite 로 두고, 보안이나 큰 변경에만 Balanced 를 고릅니다. 한 번에 평균 $0.25 와 $1.50 입니다 ([문서](https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/code-review)).

## 일을 맡길 때

Copilot 은 요청 횟수가 아니라 토큰으로 값을 매기고, 1크레딧은 $0.01 입니다. 앞에 보낸 글이 그대로면 캐시로 5~10% 만 내므로, 아래 순서가 비용과 품질에 함께 좋습니다.

1. **새 일은 새 대화로.** 대화 중에는 모델과 도구를 바꾸지 않습니다. 바꾸면 캐시가 깨져 앞의 글을 제값에 다시 냅니다.
2. **계획은 강한 모델로, 고치기는 싼 모델로.** 계획을 받아 확인한 뒤 새 대화에서 싼 모델에게 줍니다.
3. **끝나는 조건을 시험 이름으로** 적습니다. 두 번 고쳐도 안 되면 멈추게 합니다.

| 일 | 모델 | 1백만 토큰 값 (입력/출력) |
|---|---|---|
| 계획, 어려운 판단, 원인 찾기 | GPT-6.2 Sol | $2 / $10 |
| 정해진 계획대로 고치기, 시험 쓰기 | GPT-6.1 Terra | $1 / $5 |
| 요약, 이름 바꾸기, 글 다듬기 | GPT-6 Luna | $0.10 / $0.50 |
| 고르기 어려울 때 | Fusion Standard | 고른 모델의 값 |

싼 모델이 여러 번 틀리면 오히려 비쌉니다. 같은 일을 두 번 다시 시켰으면 Sol 로 새 대화를 엽니다. 값은 [공식 표](https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing)에서 확인하세요.

맡기는 글은 이렇게 씁니다.

```text
목표:
고칠 곳: (파일 1~3개)
하지 말 것: 시험을 지우거나 약하게 바꾸기, 범위 밖 수정
끝나는 조건: pytest -q tests/... 통과
두 번 고쳐도 안 되면 멈추고 이유를 적기
```

사람이 보지 않는 동안 맡길 때는 모델과 크레딧 상한을 함께 줍니다. 상한은 답 하나마다 다시 세고 30 이상이어야 하며, 쓰던 답은 끝내므로 조금 넘을 수 있습니다.

```bash
share-info work T-3 --with copilot -- --model gpt-6.1-terra --max-ai-credits 200
```

Copilot CLI 를 직접 쓰면 대화 안에서 `/limits set max-ai-credits 200` 입니다. VS Code 문서에서는 이런 상한을 찾지 못했습니다.

## 바뀐 줄 확인

```bash
share-info lines -- -m pytest -q                       # 바뀐 파이썬 줄 가운데 시험에서 돈 줄. 80% 밑이면 실패
share-info lines -- -m pytest -q tests/test_app.py     # 고친 곳의 시험만 먼저
share-info check changed "share-info lines -- -m pytest -q"    # 작업의 완료 기준으로 쓰기. 사람이 터미널에서 정함
```

그 프로젝트의 파이썬에 `coverage` 가 있어야 합니다. 줄이 돌았다는 것이지 맞다는 뜻은 아닙니다. `git commit --no-verify` 는 커밋 훅을 건너뛰고, VS Code Agents 창의 Commit 과 Create PR 단추가 그렇게 커밋하므로 이 확인을 커밋 훅에만 두지 마세요.

## 프로젝트 한 줄

팀 서버의 할 일에 진행 중인 프로젝트마다 하나씩 둡니다. '오늘' 화면에는 프로젝트 이름이 나오지 않으므로 제목 앞에 적고, 7일 안의 일만 나오므로 기한은 늘 이번 주로 둡니다.

```text
제목: [프로젝트] 다음 걸음: …
기한: 이번 주 금요일
상태: 하는 중. 누군가를 기다리면 '막힘' 으로 바꾸고 누구의 무엇인지 적기
본문: 목표 / 지금(좋음·주의·위험) / 마지막 결정
```

**매일 10분**

1. Agents 창의 Inbox 에서 허락이나 답을 기다리는 세션부터 풉니다.
2. `오늘 볼 것` 작업을 돌려 PC 와 서버에서 정할 것을 정합니다.
3. 진행 중인 프로젝트마다 오늘 할 걸음을 하나만 고릅니다.
4. 끝날 때 움직인 프로젝트의 한 줄을 고칩니다.

**매주 30분**

1. 한 줄을 모두 읽고 지금 상태, 다음 걸음, 기한을 고칩니다.
2. 동시에 하는 프로젝트는 3~4개만 남기고 나머지는 '쉬는 중' 으로 적습니다. 이 숫자는 여러 사람의 경험담이고 측정된 값은 아닙니다.
3. 일주일 동안 바뀐 결정을 훑고, 막힌 지 일주일 된 일은 다시 묻거나 접습니다.
4. VS Code 채팅에서 `/chronicle:cost-tips` 로 크레딧을 많이 쓴 대화를 봅니다.

2주쯤 써 보고 모자라면 그때 화면을 더 만듭니다.

## 직접 확인하기

값이 다르게 나오면 그 줄의 결과를 적어 두세요. 화면을 옮길 때는 회사 내용이 들어 있지 않은지 먼저 봅니다.

| 번호 | 볼 것 | 하는 법 | 잘 되면 |
|---|---|---|---|
| W-1 | 안내가 한 번만 실리나 (모든 도구 공통) | 저장소에서 `share-info doctor` | `정상  안내 글: … 한 번씩, 요청마다 약 N토큰` |
| W-2 | Copilot CLI 가 읽는 안내 | 저장소에서 `copilot instruction list` | `AGENTS.md` 는 있고 `CLAUDE.md` 는 없음. `.claude/rules/agents.md` 는 한 줄짜리라 괜찮음 |
| W-3 | VS Code 에 정말 한 번만 가나 | 사용자 설정에 `"chat.agentHost.agentDebugLog.enabled": true` 를 켜고, 새 대화에 "안녕" 만 보낸 뒤 `Developer: Open Agent Debug Logs` 에서 모델 요청의 시스템 글을 열기 | `AGENTS.md` 의 첫 제목을 찾으면 한 번만 나옴. 끝나면 설정을 끄기 |
| W-4 | 얼마나 줄었나 | 같은 저장소에서 새 대화에 "안녕" 만 보내고 채팅 칸의 문맥 표시에 마우스를 올려 토큰과 크레딧을 적기. 안내를 고치기 전 커밋과 뒤 커밋에서 한 번씩, 같은 모델로 | 고친 뒤가 뚜렷이 작음. 저장소마다 줄어드는 양은 다름 |
| W-5 | Claude Code 가 안내를 읽나 | 저장소에서 `claude` 를 열고 `/memory` | `AGENTS.md` 나 `.claude/rules/agents.md` 가 보임. 둘 다 없으면 `claude --version` 을 확인 |
| W-6 | 바뀐 줄 확인이 정말 막나 | 연습 가지에서 함수 하나를 시험 없이 더하고 `share-info lines -- -m pytest -q` | 그 줄 번호가 나오고 실패로 끝남. 시험을 더하면 통과 |
| W-7 | 상한이 걸리나 | Copilot CLI 에서 `/limits set max-ai-credits 30` 뒤 작은 일 하나, 끝에 `/usage` | 쓴 크레딧이 나오고, 상한에 닿으면 멈추고 물어봄 |
| W-8 | 한 달 뒤 | VS Code 상태 줄의 Copilot 표시, 또는 GitHub 의 AI 사용량 화면 | 이번 달 쓴 비율을 지난달과 견줌. 한 일이 다르니 참고만 |
