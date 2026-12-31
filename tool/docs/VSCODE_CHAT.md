# VS Code 채팅에서 훅이 안 돌 때

회사 PC 의 GitHub Copilot 이 이 저장소를 받아 원인을 찾고 고칠 때 읽는 글입니다. 사람이 읽어도 됩니다.

## 지금 상태

- 회사 PC: VS Code 오른쪽 채팅에서 `/hooks` 에 우리 훅이 **보이지만 동작하지 않음**. 같은 PC 의 터미널에서 `copilot` 을 켜면 **됨**. (사용자가 확인)
- 시험 환경(로그인과 회사 정책이 없는 리눅스의 VS Code 1.151.1, 가짜 모델): 채팅의 두 방식 모두 됨.
- **회사에서 안 되는 까닭은 아직 모릅니다.** 윈도우의 VS Code 에서는 돌려 본 적이 없습니다.

`/hooks` 에 보이는 것은 파일을 찾았다는 뜻일 뿐, 불렸다는 뜻이 아닙니다.

## Copilot 에게 시킬 말

이 저장소를 VS Code 로 열고 채팅에 붙여 넣습니다. 채팅이 터미널을 못 쓰면 터미널의 `copilot` 에 붙여 넣어도 됩니다.

```
tool/docs/VSCODE_CHAT.md 를 읽고 그대로 따라 해 줘.
VS Code 채팅에서 훅이 왜 안 도는지 '1. 확인하기' 부터 차례로 좁혀 줘. 화면에서 봐야 하는 것은 나에게 물어봐.
짐작으로 고치지 말고, 까닭이 확인되면 고치기 전에 무엇을 바꿀지 먼저 말해 줘.
```

## 1. 확인하기

1. 이 저장소 **밖의**, 띄어쓰기와 한글이 없는 폴더에 `tool/hookcheck.py` 를 복사하고 그곳에서 `python hookcheck.py` 를 실행합니다.
2. **사람이** 생긴 `share-info-check` 폴더를 VS Code 의 새 창으로 열고 신뢰합니다. 채팅을 새로 열어 모드를 `Agent` 로 두고, 1번의 화면에 나온 글을 보냅니다. **이 폴더에서는 터미널의 `copilot` 을 켜지 않습니다.**
3. 같은 터미널에서 둘 다 실행합니다.

   ```bash
   python hookcheck.py show
   python hookcheck.py why
   ```

4. 실제로 쓰는 저장소도 봅니다: `python hookcheck.py why 저장소폴더`. 훅 파일이 옛 판이면 `share-info init` 을 다시 해야 합니다.
5. **사람이** VS Code 화면에서 볼 것:

   | 어디서 | 볼 것 |
   |---|---|
   | 도움말 > 정보 | VS Code 버전 |
   | 채팅 입력 칸 아래 | `Copilot`, `Local`, `Cloud` 가운데 무엇인가. Agent 모드인가 |
   | 왼쪽 아래 | '제한 모드' 인가. `SSH:` `WSL:` `Dev Container` 가 보이는가 |
   | `/hooks` 나 `Chat: Open Customizations` > Hooks | 우리 훅 옆에 `Won't run` 이 있는가, 그 까닭 |
   | 설정에서 `chat.useHooks` | 꺼져 있는가, '조직에서 관리' 인가 |
   | `Developer: Policy Diagnostics` | `ChatHooks`, `ChatAllowManagedHooksOnly`, `ChatStrictPluginOnlyCustomization` 의 값 |
   | Local 이면: 출력 창의 `GitHub Copilot Chat Hooks` | `Executing` 줄이 있는가, `Error` 가 있는가 |

## 2. 결과로 좁히기

| 본 것 | 까닭 | 할 일 |
|---|---|---|
| `show` 에 '훅은 불렸는데 파이썬 명령이 돌지 않았습니다' | VS Code 는 훅을 불렀고 우리 명령이 실패 | `why` 의 3, 4, 5번 오류를 봄. 파이썬 경로, 백신이나 실행 제한, PowerShell. 명령을 만드는 곳은 `install.py` 의 `command` |
| `why` 에 '훅을 건너뛴 것입니다' | 신뢰, `chat.useHooks`, 회사 정책 가운데 하나 | 위 표의 `Won't run`, 설정, Policy Diagnostics 로 가름. 정책이면 **코드로 고칠 수 없음**. 3번으로 |
| `why` 에 '터미널의 CLI 것뿐입니다' 나 '남긴 기록이 없습니다' | 채팅이 이 폴더로 돌지 않음 | VS Code 에서 저장소의 맨 위 폴더 하나만 엶. 원격 창이면 그 원격에서 `share-info init`. `Cloud` 는 이 PC 의 훅을 쓰지 않음 |
| Local 이고 `.claude` 의 훅만 있음 | Local 은 `Enable` 을 눌러야 `.claude` 의 훅을 부름 | 새 판을 설치하고 `share-info init` 을 다시 실행. `.github/hooks/share-info.json` 이 생겨야 함 |
| 확인 폴더에서는 되고 실제 저장소에서만 안 됨 | 훅 파일이 옛 판이거나, 설치한 파이썬이 바뀌었거나, 옛 대화임 | `share-info init` 다시, 창 다시 읽기(`Developer: Reload Window`), **새 대화** |
| 훅이 불렸고 실패도 없음 | 훅은 됨. 요점이 안 생기는 것 | `share-info status`, `share-info preview`. 답 끝에 `한 일:` 같은 표지가 있어야 요점이 됨 |
| 윈도우 + Local 이고 `Output` 의 한글이 깨짐 | 옛 PowerShell 이 글자를 바꿈 | 훅의 답은 영문자만 쓰게 고쳐 둠. 입력도 깨지는지 보고 알려 줌 |

`why` 는 기록이 남은 자리만 봅니다. GitHub 에서 내려오는 회사 정책과 폴더 신뢰는 보지 못합니다. 5번의 '추정' 은 1.151 에서 본 모양으로 가른 것이라 다른 버전에서는 틀릴 수 있으니 시각도 함께 봅니다.

## 3. 회사 정책으로 막혔으면

돌아가는 길을 만들지 말고 관리자에게 묻습니다. 물어볼 말:

> VS Code 의 Copilot 채팅에서 저장소의 훅(`chat.useHooks`, 정책 `ChatHooks`, `ChatAllowManagedHooksOnly`, `ChatStrictPluginOnlyCustomization`)을 쓸 수 있나요? 터미널의 Copilot CLI 에서는 됩니다.

그동안에는 채팅에서 MCP 도구가 되면 일을 마칠 때 "record_save 로 요점을 남겨 줘" 라고 합니다. 저절로는 쌓이지 않습니다. 훅과 MCP 가 둘 다 막혔으면 채팅의 일은 남지 않습니다.

## 4. 코드에서 볼 곳

| 파일 | 하는 일 |
|---|---|
| `tool/src/share_info/install.py` | 훅과 MCP 설정을 넣음. `command`(명령), `init`, `LOCAL_HOOKS`, `doctor` |
| `tool/src/share_info/hook.py` | 훅이 부르는 곳. `main` → `_elsewhere_too`(두 번 적지 않게) → `run` |
| `tool/src/share_info/events.py` | 입력의 모양. `tool_of`, `is_local` 이 CLI, 채팅, Local 을 가름 |
| `tool/hookcheck.py` | 혼자 도는 확인 파일. `why`, `copilot_trace`, `local_trace` |
| `tool/docs/DESIGN.md` | 두 방식이 어떻게 다른지, 무엇을 실제로 보았는지 |

방식마다 읽는 곳:

| | 훅 파일 | 훅을 부르는 셸 | 흔적 |
|---|---|---|---|
| Copilot | `.claude/settings.local.json` | 실행부가 부름 (리눅스는 bash) | `~/.copilot/session-state/*/events.jsonl`, `~/.copilot/logs` |
| Local | `.github/hooks/share-info.json` (`hook local`) | 윈도우는 `powershell.exe -Command`, 그 밖은 sh | 출력 창의 `GitHub Copilot Chat Hooks` |

훅을 꺼도 `events.jsonl` 에는 `hook.start` 가 남습니다. 그것을 불린 증거로 치지 마세요. 실패한 `hook.end` 와 우리 훅이 적은 것만 증거입니다.

## 5. 고칠 때

- [AGENTS.md](../../AGENTS.md) 의 결정을 지킵니다. 특히 `기록 중지`, 가리기, 두 번 적지 않기.
- 시험: `python -m pip install -e "./tool[dev]" && cd tool && python -m ruff check . && python -m pytest -q`
- 고친 뒤에는 시험만이 아니라 1번을 **채팅에서** 다시 해 봅니다.
- **공개 저장소입니다.** `show` 와 `why` 의 결과, 회사 정책, 경로, 화면을 커밋이나 이슈에 올리지 않습니다. 코드와, 회사를 짐작할 수 없게 쓴 까닭만 올립니다.

## 알려 주면 좋은 것

VS Code 버전, 채팅 방식(`Copilot` / `Local`), `Won't run` 의 까닭, `why` 의 '좁혀 본 까닭'. 이름과 경로는 빼고 적으면 됩니다.
