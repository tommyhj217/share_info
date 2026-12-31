# 설정을 에이전트에게 맡기기

[`share-info-setup/SKILL.md`](share-info-setup/SKILL.md) 하나로 GitHub Copilot, Claude Code, pi 가 모두 설정합니다. 동료에게는 이 파일이나 아래 한 줄만 건네면 됩니다.

## 가장 쉬운 길

켜고 싶은 프로젝트를 열고 에이전트에게 줍니다. VS Code 채팅이면 모드를 `Agent` 로 둡니다.

```
https://raw.githubusercontent.com/tommyhj217/share_info/main/skills/share-info-setup/SKILL.md 를 읽고 그대로 이 프로젝트에 share-info 를 설정해 줘.
```

주소를 못 읽으면 파일을 받아 대화에 붙이고 "이대로 설정해 줘" 라고 합니다.

## 스킬로 넣어 두기

여러 프로젝트에 켤 때 편합니다. `share-info-setup` 폴더를 통째로 아래 자리에 복사하고 도구를 새로 엽니다.

| 도구 | 자리 (`~` 는 홈 폴더) | 부르기 |
|---|---|---|
| GitHub Copilot | `~/.copilot/skills/` | `/share-info-setup` |
| Claude Code | `~/.claude/skills/` | `/share-info-setup` |
| pi | `~/.pi/agent/skills/` | `/skill:share-info-setup` |

## 사람이 할 일

에이전트가 설치하고 켠 뒤 알려 줍니다: 서버를 쓰면 터미널에서 토큰을 넣는 것, 그리고 도구를 새로 여는 것. **토큰은 채팅에 적지 마세요.**

켠 다음에는 프로젝트마다 `share-info` 스킬이 저절로 들어갑니다. 그것은 요점을 남기고 찾는 스킬이고, 이것은 설치하는 스킬입니다.
