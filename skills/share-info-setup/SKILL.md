---
name: share-info-setup
description: share-info 를 이 컴퓨터와 프로젝트에 설치하고 켠다. GitHub Copilot(VS Code 채팅, CLI), Claude Code, pi 에서 한 일의 요점이 프로젝트 위키로 쌓이게 한다. 사용자가 'share-info 설정해 줘', '설치해 줘', '업데이트해 줘', '기록이 안 돼', '빼 줘' 라고 할 때 쓴다.
---

# share-info 설정하기

당신(코딩 에이전트)이 명령을 돌려 설정합니다. 사용자에게는 **사람만 할 수 있는 것**만 부탁합니다.

## 지킬 것

- **토큰, 비밀번호, 키를 채팅에 쓰라고 하지 않습니다.** 토큰은 사용자가 자기 터미널에서 직접 넣습니다. 사용자가 채팅에 적었으면 쓰지 말고, 웹의 '도구 연결' 에서 끊고 새로 만들라고 합니다.
- `share-info connect` 와 `share-info on` 은 사람만 합니다. 에이전트가 부르면 거절됩니다. 환경 변수를 바꾸는 따위로 피하지 않습니다.
- 회사 정책(훅, MCP, 네트워크)에 막히면 돌아가지 않고 무엇이 막혔는지 알립니다. 인증서 확인을 끄지 않습니다.
- 훅과 MCP 설정 파일을 손으로 고치지 않습니다. `init` 이 넣습니다. 커밋도 하지 않습니다.
- 명령이 실패하면 나온 글을 보여 주고 멈춥니다. 되지 않은 것을 됐다고 하지 않습니다.

## 1. 확인

1. **어느 프로젝트에 켤지** 정합니다. 사용자가 말하지 않았으면 지금 열린 폴더입니다. 그 폴더가 `share_info` 저장소 자신이면 어느 프로젝트에 켤지 묻습니다.
2. 그 폴더에서 `git rev-parse --show-toplevel` 을 돌립니다. 깃 저장소가 아니면 `git init` 을 해도 되는지 묻습니다.
3. 파이썬 3.10 이상을 찾습니다. 윈도우는 `py -3 --version`, 그다음 `python --version`. 그 밖은 `python3 --version`. 없으면 설치해 달라고 하고 멈춥니다.
4. 사용자에게 **한 가지만** 묻습니다: "함께 쓰는 위키 서버의 주소가 있나요? 없으면 이 컴퓨터에만 기록합니다." 이미 말했으면 묻지 않습니다.

## 2. 설치

프로젝트의 가상 환경에 섞이지 않게 홈 폴더에 따로 둡니다. 이미 있으면 새 판으로 바뀝니다. 1번에서 찾은 파이썬을 씁니다.

맥, 리눅스:

```bash
python3 -m venv ~/share-info-env
~/share-info-env/bin/python -m pip install --upgrade --force-reinstall "git+https://github.com/tommyhj217/share_info.git#subdirectory=tool"
```

윈도우 (PowerShell). `py` 가 없으면 `python` 으로 합니다:

```powershell
py -3 -m venv "$HOME\share-info-env"
& "$HOME\share-info-env\Scripts\python.exe" -m pip install --upgrade --force-reinstall "git+https://github.com/tommyhj217/share_info.git#subdirectory=tool"
```

- 이 저장소를 이미 받아 두었고 GitHub 에 닿지 않으면, 주소 자리에 받은 폴더의 `tool` 을 적습니다.
- 데비안이나 우분투에서 `ensurepip` 이 없다고 나오면 `python3-venv` 를 설치해 달라고 합니다.

아래에서 `share-info` 는 방금 설치한 것의 전체 경로입니다: `~/share-info-env/bin/share-info`, 윈도우는 `& "$HOME\share-info-env\Scripts\share-info.exe"`. **사용자에게 명령을 알려 줄 때도 전체 경로로** 적습니다.

## 3. 프로젝트에 켜기

프로젝트의 맨 위 폴더에서 돌립니다.

```bash
share-info init
```

- pi 로 쓰는데 나온 글에 pi 가 없으면 `share-info init --pi` 로 다시 합니다.
- 서버로 보내지 않겠다고 했으면 `share-info init --local` 로 합니다.
- 파이썬 경로의 띄어쓰기 때문에 멈추면 가상 환경을 `C:\share-info-env` 에 만들어 2번부터 다시 합니다.
- '커밋된 파일이라 고치지 않음' 이 나오면 그 줄을 사용자에게 보여 주고 어떻게 할지 묻습니다.

그다음 `share-info status` 를 돌립니다. '아직 기록된 세션이 없음' 은 지금 정상입니다. 다른 '확인' 줄은 거기 적힌 대로 합니다.

## 4. 사용자에게 부탁할 것

자기에게 맞는 것만 골라, 전체 경로와 폴더를 채워 **한 번에** 알려 줍니다.

**서버를 쓸 때만:** 터미널을 직접 열어 프로젝트 폴더에서 차례로 칩니다. 토큰은 웹의 '도구 연결' 에서 만들고, 물을 때 붙여 넣습니다(화면에 보이지 않음).

```bash
share-info connect 서버주소
share-info on
```

**도구를 새로 열기.** 지금 이 대화는 기록되지 않습니다.

| 쓰는 도구 | 할 일 |
|---|---|
| VS Code 채팅 | 프로젝트의 맨 위 폴더를 열고 신뢰함 → `Developer: Reload Window` → **새 대화**, 모드는 `Agent` → MCP 서버 `share-info` 를 허락 |
| Copilot CLI | 끝내고 프로젝트에서 `copilot` 을 다시 엶 → 폴더를 신뢰함 |
| Claude Code | 끝내고 프로젝트에서 `claude` 를 다시 엶 → MCP 서버 `share-info` 를 허락 |
| pi | 끝내고 프로젝트에서 `pi` 를 다시 엶 |

pi 를 PC 에서 켜고 SSH 로 서버의 코드를 고친다면 설정은 **코드가 있는 서버에서** 합니다. PC 에서는 `share-info pi --ssh 사용자@서버:/경로` 로 이어 줍니다.

**되는지 보기.** 새 대화에 이렇게 칩니다.

```
FAKE 시험입니다. 단위는 mm 로 정했고 이유는 도면이 mm 라서입니다. 이것을 요점으로 남겨 줘.
```

그 뒤 터미널에서 `share-info find 단위` 를 쳐서 나오면 된 것입니다.

끝으로 알려 줍니다: 무엇을 설치하고 어떤 파일을 넣었는지(`init` 이 낸 글), 서버로 보내는지 이 컴퓨터에만 두는지, 쓰는 법은 `share-info guide` 로 본다는 것.

## 기록이 안 된다고 할 때

1. 프로젝트에서 `share-info status` 를 돌리고 '확인' 줄대로 합니다.
2. VS Code 채팅에서만 안 되면 사용자에게 `Developer: Policy Diagnostics` 에서 `chat.useHooks` 가 `false` 로 정해져 있는지 봐 달라고 합니다. 그렇다면 정상적으로 막힌 것입니다. `init` 이 넣은 지침대로 에이전트가 `record_save` 로 적고, 빠뜨리면 사용자가 `/share-info 이번 일을 정리해 줘` 라고 칩니다.
3. 자세한 것은 https://github.com/tommyhj217/share_info/blob/main/tool/docs/VSCODE_CHAT.md 를 읽습니다. 그 저장소는 공개이니 진단 결과를 올리지 않습니다.

## 새 판으로, 빼기

- 새 판: 2번과 3번을 다시 합니다. 서버 연결과 기록은 그대로입니다.
- 이 프로젝트에서 빼기: `share-info remove`. 쌓인 기록은 남습니다. 기록이나 가상 환경까지 지우는 것은 사용자가 분명히 말했을 때만, 무엇이 지워지는지 먼저 알리고 합니다.
