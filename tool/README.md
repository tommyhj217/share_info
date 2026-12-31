# PC 도구

코드가 있는 컴퓨터마다 까는 작은 프로그램입니다. 화면은 없고, 에이전트가 일할 때 불려서 기록하고 서버로 보냅니다.
파이썬 3.10 이상과 깃만 있으면 됩니다. 다른 패키지를 깔지 않습니다. 차례대로 따라 하는 글은 [쓰는 법](src/share_info/GUIDE.md) 입니다.

## 켜기

에이전트에게 맡기려면 [설정 스킬](../skills/share-info-setup/SKILL.md)을 줍니다. 직접 하려면:

```bash
python -m pip install ./share_info/tool
share-info connect http://서버이름:8080      # 처음 한 번. 토큰은 웹의 '도구 연결' 에서 만들어 붙여 넣음
cd 내-프로젝트
share-info init                              # 저장소마다 한 번
```

그다음 그 저장소에서 쓰는 도구를 **새로 엽니다**. 폴더를 믿는지, MCP 서버를 써도 되는지 물으면 확인하고 허락하세요. 한 번 일한 뒤 `share-info status` 로 기록되는지 봅니다.

윈도우에서 파이썬이 띄어쓰기 있는 폴더에 있으면 `init` 이 어떻게 하면 되는지 알려 줍니다.

## init 이 하는 일

| 파일 | 하는 일 | 읽는 도구 |
|---|---|---|
| `.claude/settings.local.json` | 훅. 저절로 기록하고 이어 줌 | Claude Code, Copilot CLI, VS Code 채팅의 Copilot 방식 |
| `.github/hooks/share-info.json` | 같은 훅 | VS Code 채팅의 Local 방식 |
| `.mcp.json` | MCP 도구 (직접 적기와 찾기) | Claude Code, Copilot CLI, VS Code 채팅 |
| `.vscode/mcp.json` | 같은 MCP 도구 | `.mcp.json` 을 모르는 옛 VS Code |
| `.github/instructions/share-info.instructions.md`, `.github/skills/share-info/SKILL.md` | 훅이 꺼진 곳에서 에이전트가 MCP 로 직접 적게 함 | VS Code 채팅, Copilot CLI |
| `~/.pi/agent/extensions/share-info.ts` | 위의 둘을 pi 확장 하나로 | pi (깔려 있을 때) |

이 파일들은 이 컴퓨터에서만 커밋 대상에서 빠집니다. 이미 있던 설정은 그대로 두고 우리 것만 더하며, `share-info remove` 는 우리 것만 뺍니다.

## VS Code 오른쪽 채팅에서 쓰기

1. 저장소에서 `share-info init` 을 실행합니다. 전에 켜 둔 저장소도 **한 번 더** 실행합니다.
2. VS Code 에서 그 저장소의 **맨 위 폴더**를 열고, 물으면 **신뢰합니다**를 고릅니다.
3. `Ctrl+Shift+P` > `Developer: Reload Window` 로 창을 다시 읽고, 오른쪽 채팅에서 **새 대화**를 엽니다.
4. 모드는 **Agent** 로 둡니다. 입력 칸 아래의 방식은 `Copilot` 을 권합니다. `Local` 도 됩니다. (VS Code 문서는 Local 을 없앨 예정이라고 합니다)
5. 한 번 일한 뒤 `share-info status` 의 '마지막 기록' 에 `copilot-vscode` 가 보이면 됩니다.

`/hooks` 에 보이는데 기록이 안 되면 [VS Code 채팅에서 훅이 안 돌 때](docs/VSCODE_CHAT.md) 를 보세요. 회사 정책이 훅을 껐으면 `init` 이 넣은 지침과 스킬로 에이전트가 직접 적습니다. 빠뜨리면 `/share-info 이번 일을 정리해 줘` 라고 칩니다.

**요점이 쌓이는 데는 MCP 도구가 없어도 됩니다.** 훅이 답 끝의 표지를 읽습니다. 도구는 전에 정한 것을 찾을 때 씁니다. 채팅에서 도구가 안 불리면:

| 보이는 것 | 할 일 |
|---|---|
| 에이전트가 그런 도구가 없다고 함 | "도구 찾기로 record_find 를 찾아서 불러 줘" 라고 합니다. Copilot 방식은 MCP 도구를 처음부터 보여 주지 않고 찾아야 나옵니다 |
| `Chat: Open Customizations` > MCP Servers 에 `share-info` 가 꺼져 있음 | 켭니다. 같은 이름이 둘이고 하나만 켜져 있으면 정상입니다 |
| 거기에 오류가 보임 | Show Output 의 글을 봅니다 |
| 회사 정책으로 막혔다고 나옴 | 관리자에게 'MCP servers in Copilot' 정책을 물어봅니다. 그동안에는 에이전트에게 "터미널에서 `share-info find 낱말` 로 찾아 줘" 라고 하면 됩니다 |

## 저절로 되는 일

1. **대화를 열 때**: 위키의 개요, 정한 것, 안 된 것, 남은 일, 팀 지식을 에이전트에게 줍니다. 무엇을 어떻게 남길지도 알려 줍니다.
2. **일하는 동안**: 고친 파일, 커밋, 확인 명령의 결과를 적습니다. 전에 안 된 것이 있는 파일을 열면 그때 알려 줍니다.
3. **끝낼 때**: 답 끝의 표지가 붙은 줄(`한 일:` `정한 것:` `이유:` `안 된 것:` `사실:` `남은 일:` `막힘:`)을 요점으로 모읍니다. 파일을 여럿 고쳤거나 커밋했거나 무엇을 정했는데 표지가 없으면, 에이전트에게 **한 번만** 정리해 달라고 합니다.
4. **뒤에서**: 요점을 서버로 보냅니다. 서버가 꺼져 있으면 두었다가 다시 보냅니다.

회사 정책으로 훅이 막힌 곳에서는 에이전트가 MCP 도구 `record_save` 로 직접 적습니다. 이때는 **에이전트가 빠뜨리면 남지 않습니다.**

## 내가 할 수 있는 것

에이전트와 말하면서:

- `결정: 단위 = mm, 이유: 도면이 mm` 나 `지식: 시험은 pytest 로` 라고 치면 그대로 **내가 말한 것**으로 남습니다.
- `기록 중지` 라고 치면 그 대화는 더 적지도 보내지도 않습니다. 이미 간 것은 웹에서 지웁니다.
- "저장 방식을 전에 어떻게 정했었지?" 라고 물으면 에이전트가 위키(`record_find`)와 이 컴퓨터의 채팅 원문(`chat_find`)에서 찾습니다.

터미널에서:

| 명령 | 하는 일 |
|---|---|
| `share-info guide` | 쓰는 법 보기 |
| `share-info status` | 잘 기록되고 보내지는지 |
| `share-info preview` | 서버로 나가는 글을 그대로 보기 |
| `share-info why 저장 방식` | 어떻게 정했었는지 이 컴퓨터의 채팅 원문에서 찾기 |
| `share-info find 저장 방식` | 요점에서 찾기 |
| `share-info sync` | 지금 보내고 새로 받기 (평소에는 저절로) |
| `share-info off` / `on` | 이 프로젝트를 서버로 보내지 않기 / 다시 보내기 |
| `share-info remove` | 이 저장소에서 끄기. 기록은 남김 |

`init --local` 은 서버 없이 이 컴퓨터에만, `init --no-mcp` 는 훅만 켭니다.

## 나가는 것과 안 나가는 것

- 나감: 요점, 커밋의 번호와 제목, 고친 파일의 저장소 기준 경로, 확인 명령의 이름과 결과, 시각, 도구 이름, 프로젝트 이름, 저장소 주소의 지문.
- 안 나감: 내가 친 글과 에이전트의 답 원문, 돌린 명령과 그 출력, 파일 내용, 저장소 밖 경로. 다만 `결정:` `지식:` 뒤에 친 글은 요점이라 나갑니다.
- 비밀값과 개인정보는 적기 전과 보내기 전에 가립니다. 모양으로 찾을 수 없는 낱말(고객 이름 따위)은 `~/.share-info/mask.txt` 에 한 줄씩 적으면 함께 가립니다.
- 이 컴퓨터의 자세한 기록은 `~/.share-info` 에 90일 동안 있습니다.

## pi 와 SSH

PC 에서 pi 를 켜고 SSH 로 서버의 코드를 고친다면, 기록은 **코드가 있는 서버**에 남깁니다. 서버의 그 저장소에서 `share-info init --pi` 를 하고, PC 에서 `share-info pi --ssh 사용자@서버:/경로` 로 이어 줍니다. pi-ssh-remote 확장을 쓰면 그 확장이 붙은 곳을 저절로 따라갑니다. 어디인지 분명하지 않으면 기록을 멈추고 알립니다.

## 시험

```bash
python -m pip install -e "./tool[dev]" && cd tool && python -m ruff check . && python -m pytest -q
SHARE_INFO_SERVER=1 SHARE_INFO_REAL=1 python -m pytest -q      # 진짜 서버와 진짜 claude, copilot, pi 까지. uv 와 세 도구가 있어야 함
```

모델은 늘 가짜입니다. **시험이 통과해도 실제 모델이 요점을 잘 적는지는 모릅니다.** 설계와 이유는 [docs/DESIGN.md](docs/DESIGN.md) 에 있습니다.
