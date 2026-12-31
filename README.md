# share-info

코딩 에이전트에 붙여 두면, 한 일이 저절로 쌓여 **프로젝트별 위키**가 되고, 고른 것만 동료와 나누는 도구입니다.
VS Code 의 GitHub Copilot, Copilot CLI, Claude Code, pi 를 지원합니다.

```
내 PC 의 에이전트 ──요점만──▶ 사내 서버 ──요점만──▶ 사내 Azure
        ▲                        │                     │
        └── 다음 세션이 이어받음 ──┴── 웹에서 보는 위키 ◀──┘
```

- **따로 정리하지 않습니다.** 일하던 에이전트가 답 끝에 요점(한 일, 정한 것과 이유, 안 된 것, 사실, 남은 일)을 적고, 도구가 그것을 모읍니다.
- **대화 원문, 명령의 출력, 파일 본문은 내 PC 밖으로 나가지 않습니다.** 서버와 Azure 로는 가린 요점만 갑니다.
- **처음에는 나만 봅니다.** 웹에서 '이 프로젝트만' 이나 '팀 전체' 로 공개한 것만 동료가 봅니다.
- 위키가 틀리면 그 문장에 붙은 요점을 고칩니다. 그러면 위키가 다시 써집니다.

## 두 부분

| 어디에 | 무엇 | 설치 |
|---|---|---|
| 늘 켜진 사내 서버 한 대 | 위키 웹과 저장소 (`server/`) | Docker. [순서](server/README.md) |
| 코드가 있는 PC 마다 | 에이전트에 붙는 작은 프로그램 (`tool/`). 이것이 'PC 도구' 입니다 | 명령 세 줄. [순서](tool/README.md) |

### PC 설정은 에이전트에게 맡기기

켜고 싶은 프로젝트를 열고, 쓰는 에이전트(Copilot, Claude Code, pi)에게 이 한 줄을 줍니다.

```
https://raw.githubusercontent.com/tommyhj217/share_info/main/skills/share-info-setup/SKILL.md 를 읽고 그대로 이 프로젝트에 share-info 를 설정해 줘.
```

에이전트가 인터넷 주소를 못 읽으면 [이 파일](skills/share-info-setup/SKILL.md)을 받아 대화에 붙이고 "이대로 설정해 줘" 라고 합니다. 스킬로 넣어 두고 쓰는 법은 [skills](skills/README.md) 에 있습니다. 토큰을 넣는 일만 사람이 합니다.

### 직접 하기

```bash
git clone https://github.com/tommyhj217/share_info.git
python -m pip install ./share_info/tool
share-info connect http://서버이름:8080      # 처음 한 번. 토큰은 웹의 '도구 연결' 에서
cd 내-프로젝트 && share-info init            # 저장소마다 한 번
```

차례대로 따라 하는 글: **[쓰는 법](tool/src/share_info/GUIDE.md)** (터미널에서는 `share-info guide`)

## 먼저 확인할 것

VS Code 의 Copilot 이 회사 설정에서 훅을 돌리게 해 주는지는 직접 봐야 압니다. 꺼져 있어도 에이전트가 MCP 로 적어 쓸 수 있습니다. **설치하기 전에** 파일 하나로 5분이면 볼 수 있습니다: [훅 확인하기](tool/docs/HOOKCHECK.md)

HTTP 로 쓰는 동안에는 혼자, 시험용 내용으로만 쓰세요. 두 번째 사람을 넣으면 HTTPS 로 바꿀 때까지 서버가 이력을 주고받지 않습니다.

## 더 볼 것

- [기획: 무엇을 왜 이렇게 정했나](docs/PLAN.md)
- 설계와 이유: [PC 도구](tool/docs/DESIGN.md) · [서버](server/docs/DESIGN.md)
- [실제 환경에서 아직 확인하지 못한 것](docs/UNCONFIRMED.md)
- 옛 판(`src/`, `tests/`, `team-server/`)은 더 고치지 않습니다. 문서는 [docs/old](docs/old/README.md) 에 있습니다. 저장소 맨 위에서 설치하면 옛 판이 깔리니 `./share_info/tool` 로 설치하세요.
