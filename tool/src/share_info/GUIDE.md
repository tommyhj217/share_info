# share-info 쓰는 법

에이전트와 한 일의 요점이 쌓여 프로젝트별 위키가 됩니다. 대화 원문과 코드는 이 컴퓨터 밖으로 나가지 않습니다.
터미널에서 `share-info guide` 를 치면 이 글이 언제든 나옵니다.

## 에이전트에게 맡기기

켜고 싶은 프로젝트를 열고 Copilot, Claude Code, pi 가운데 쓰는 것에 이 한 줄을 줍니다. 아래 1번과 2번을 대신 해 줍니다.

    https://raw.githubusercontent.com/tommyhj217/share_info/main/skills/share-info-setup/SKILL.md 를 읽고 그대로 이 프로젝트에 share-info 를 설정해 줘.

직접 하려면 1번부터 따라 합니다.

## 1. 처음 한 번

파이썬 3.10 이상과 깃이 있어야 합니다.

    git clone https://github.com/tommyhj217/share_info.git
    python -m pip install ./share_info/tool

위키 서버가 있으면 이어 줍니다. 토큰은 웹의 '도구 연결' 에서 만듭니다. 없으면 건너뛰어도 되고, 그때는 이 컴퓨터에만 쌓입니다.

    share-info connect http://서버이름:8080

`share-info` 를 찾을 수 없다고 나오면 `python -m share_info` 로 바꿔 칩니다. 예: `python -m share_info init`

## 2. 프로젝트마다 한 번

    cd 내-프로젝트
    share-info init

시험만 해 보려면 `share-info init --local` 로 합니다. 서버로 보내지 않습니다.
훅, MCP, VS Code 채팅용 지침과 스킬이 한꺼번에 들어갑니다. 넣은 파일은 커밋 대상에서 빠지므로 동료에게 가지 않습니다.

## 3. VS Code 채팅에서

1. 프로젝트의 맨 위 폴더를 열고, 물으면 신뢰한다고 고릅니다.
2. `Ctrl+Shift+P` > `Developer: Reload Window` 를 하고 **새 대화**를 엽니다. 모드는 `Agent` 로 둡니다.
3. MCP 서버 `share-info` 를 써도 되는지 물으면 확인하고 허락합니다.
4. 평소처럼 일합니다.

| 회사 설정 | 어떻게 쌓이나 |
|---|---|
| 훅이 되는 곳 | 저절로 쌓입니다 |
| 훅이 꺼진 곳 (`chat.useHooks` 가 정책으로 `false`) | 에이전트가 일을 끝내며 도구로 적습니다. **빠뜨리면 남지 않습니다** |

훅이 꺼진 곳에서는 답 끝에 `요점 N개를 남겼습니다` 가 보이는지 보세요. 안 보이면 이렇게 칩니다.

    /share-info 이번 일을 정리해 줘

터미널의 `copilot`, Claude Code, pi 는 훅이나 확장이 되면 저절로 쌓입니다.

## 4. 잘 되는지 보기 (5분)

1. 채팅에 칩니다: `FAKE 시험입니다. 단위는 mm 로 정했고 이유는 도면이 mm 라서입니다. 이것을 요점으로 남겨 줘.`
2. 터미널에서 `share-info find 단위` 를 칩니다. 방금 것이 나오면 됩니다.
3. **새 대화**를 열어 `단위를 전에 어떻게 정했지?` 라고 묻습니다. mm 와 이유를 답하면 됩니다.
4. 다음 며칠은 부탁하지 않고 일해 보고, 에이전트가 스스로 남기는지 봅니다.

## 5. 평소에

| 하고 싶은 것 | 방법 |
|---|---|
| 전에 정한 것 묻기 | 채팅에서 "저장 방식을 전에 어떻게 정했지?" |
| 요점에서 찾기 | `share-info find 낱말` |
| 채팅 원문에서 찾기 (이 컴퓨터에서만) | `share-info why 낱말` |
| 잘 기록되는지 | `share-info status` |
| 서버로 나가는 글 보기 | `share-info preview` |
| 이 프로젝트를 서버로 안 보내기 / 다시 보내기 | `share-info off` / `share-info on` |
| 이 프로젝트에서 끄기 | `share-info remove` |

- 동료에게는 웹에서 공개한 것만 보입니다. 처음에는 모두 나만 봅니다.
- 위키가 틀렸으면 웹에서 그 문장에 붙은 요점을 고칩니다.
- `기록 중지` 라고 치면 그 대화는 남지 않습니다. **훅이 꺼진 곳에서는** 에이전트에게 하는 부탁일 뿐이라, 남기면 안 되는 대화에서는 MCP 서버 `share-info` 를 끄세요.
- 서버 주소가 HTTP 인 동안에는 혼자, 시험용 내용으로만 씁니다.

## 6. 새 판 받기

    cd share_info
    git pull
    python -m pip install --upgrade ./tool
    cd 내-프로젝트
    share-info init

`init` 은 다시 해도 됩니다. 지침과 스킬을 직접 고쳤다면 그 파일은 그대로 둡니다. 새것을 받으려면 지우고 다시 합니다.

## 7. 안 될 때

| 보이는 것 | 할 일 |
|---|---|
| 에이전트가 그런 도구가 없다고 함 | "도구 찾기로 record_save 를 찾아서 불러 줘" |
| `/share-info` 가 목록에 없음 | `share-info init` 을 다시 하고 창을 다시 읽음. 프로젝트의 맨 위 폴더를 열었는지 봄 |
| MCP 서버가 꺼져 있음 | `Chat: Open Customizations` > MCP Servers 에서 켬. 같은 이름이 둘이고 하나만 켜진 것은 정상 |
| `status` 에 '확인' 이 나옴 | 그 줄에 적힌 대로 함 |
| 훅이 왜 안 도는지 모름 | 받은 폴더에서 `python tool/hookcheck.py why 프로젝트폴더`. 자세한 것은 `tool/docs/VSCODE_CHAT.md` |

이 저장소는 공개입니다. 진단 결과나 회사 일을 이슈나 커밋에 올리지 마세요.
