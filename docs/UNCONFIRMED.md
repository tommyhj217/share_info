# 실제 환경에서 아직 확인하지 못한 것

자동 시험은 실제 Claude Code, Copilot CLI, pi 를 **가짜 모델**과 가짜 Azure 로 돌립니다. 아래는 사람이 실제 환경에서 봐야 압니다.

| 번호 | 볼 것 | 어떻게 | 안 되면 |
|---|---|---|---|
| 1 | 훅이 정책으로 꺼진 회사 VS Code 채팅에서, 실제 모델이 지침과 스킬(`tool/chat/`)대로 `record_save` 를 빠뜨리지 않고 부르는지. 훅이 꺼진 까닭(정책 `chat.useHooks=false`)과 MCP 가 되는 것은 사용자가 확인함 | [안 돌 때](../tool/docs/VSCODE_CHAT.md) 의 3번대로 넣고 며칠 일한 뒤 `share-info preview` | 빠뜨린 대화에서는 `/share-info` 를 침. 자주 빠뜨리면 지침의 말을 고침 |
| 2 | 실제 모델이 답 끝에 표지를 잘 적는지, 쓸데없는 것을 적지 않는지 | 하루 써 보고 웹의 '요점 모두' 를 훑음 | `tool/src/share_info/brief.py` 의 안내를 고침 |
| 3 | 사내 Azure 가 불리고 위키가 읽을 만한지 | 서버에서 `… history_server wiki` | 주소, 배포 이름, `AZURE_OPENAI_API_VERSION` 을 봄. 글이 나쁘면 `server/history_server/wiki.py` 의 `PROMPT` |
| 4 | 사내 서버에서 Docker 로 켜지는지, PC 에서 닿는지 | [서버 README](../server/README.md) | 회사가 이미지나 패키지 내려받기를 막는지 봄 |
| 5 | 윈도우에서 훅과 뒤에서 보내기가 도는지 | `share-info init` 뒤 한 번 일하고 `share-info status` | 나온 글을 알려 줌 |
| 6 | 실제 pi-ssh-remote 확장과 실제 SSH 서버 | PC 의 pi 로 서버의 파일을 하나 고치고 서버에서 `share-info status` | `share-info pi --ssh …` 로 적어 줌 |
| 7 | Copilot 의 기업 정책이 채팅의 MCP 를 막는지 | `Chat: Open Customizations` > MCP Servers 에 `share-info` 가 켜져 있는지, 막혔다는 글이 있는지 | 관리자에게 물음. 그동안 훅으로 기록하고 터미널의 `share-info find` 로 찾음 |
| 8 | 실제 모델이 채팅에서 미뤄진 도구를 스스로 찾아 쓰는지 | "전에 단위를 어떻게 정했지?" 라고 물어봄 | `tool/src/share_info/brief.py` 의 안내를 고침 |
