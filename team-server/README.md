# 팀 지식 공유 서버

10명 이하 팀이 Claude Code 나 GitHub Copilot 에서 바로 쓰는 지식·작업 인계 MCP 서버입니다. 서버 한 대, SQLite 파일 하나로 돌아갑니다.

- **지식**은 공통 · 분야 · 프로젝트로 나누고, 한 주제에 글 하나입니다. 에이전트가 올리면 제안이고, **사람이 웹 화면에서 승인해야 확정**됩니다.
- **작업 인계**는 목표 · 한 일 · 실패한 것 · 정한 것 · 남은 일로 적고, 한 사람만 가져갑니다.
- 목록과 검색은 한 줄 요약만 주고, 본문은 읽을 때만 줍니다.
- 서버는 AI 를 부르지 않고 밖으로 나가는 연결도 없습니다. 나중에 AI 기능을 붙인다면 Azure OpenAI 만 씁니다.

옆의 [share-info](../README.md) 는 **내 컴퓨터에서 혼자** 작업 이력을 이어받는 도구이고, 이것은 **팀이 함께** 쓰는 서버입니다. 둘은 따로 돌고 자료를 주고받지 않습니다.

## 1. 설치와 실행 (서버 한 대, 관리자 한 명)

도커가 있으면 이렇게 합니다. 파이썬 3.13.18 과 모든 패키지의 판·해시가 못박혀 있습니다.

```bash
git clone https://github.com/tommyhj217/share_info.git && cd share_info/team-server
echo 'TK_BASE_URL=http://서버주소:8080' > .env      # 팀원이 브라우저에 칠 주소 그대로
docker compose up -d --build
docker compose exec team-knowledge python -m team_knowledge add 이름     # 초대 링크가 나옴. 그 사람에게만 전달
```

도커 없이는 파이썬 3.13 으로 합니다.

```bash
python3.13 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.txt
export TK_BASE_URL=http://서버주소:8080 TK_HOST=0.0.0.0 TK_DATA=./data
.venv/bin/python -m team_knowledge serve            # 다른 창에서: .venv/bin/python -m team_knowledge add 이름
```

서버가 PyPI 에 못 나가면, 나갈 수 있는 같은 종류(OS·CPU·파이썬 3.13)의 컴퓨터에서 `pip download --require-hashes -r requirements.txt -d wheels` 로 받아 옮기고 `pip install --no-index --find-links wheels --require-hashes -r requirements.txt` 로 설치합니다.

## 2. 팀원 연결 (각자 3분)

1. 받은 초대 링크를 열어 비밀번호를 정하고 들어갑니다. 이 비밀번호는 **승인하는 사람용**이니 에이전트에게 알려 주지 마세요.
2. **내 연결**에서 토큰을 만듭니다. 아래 명령이 토큰까지 채워져 나오니 쓰는 도구 하나를 골라 붙여 넣습니다.

```bash
# Claude Code
claude mcp add --scope user --transport http team-knowledge http://서버주소:8080/mcp --header "Authorization: Bearer 토큰"
# Copilot CLI
copilot mcp add --transport http --header "Authorization: Bearer 토큰" team-knowledge http://서버주소:8080/mcp
```

VS Code 의 Copilot 은 명령 팔레트의 `MCP: Open User Configuration` 에 넣습니다. 토큰은 처음 쓸 때 묻습니다.

```json
{
  "inputs": [{ "type": "promptString", "id": "team-knowledge-token", "description": "팀 지식 토큰", "password": true }],
  "servers": { "team-knowledge": { "type": "http", "url": "http://서버주소:8080/mcp", "headers": { "Authorization": "Bearer ${input:team-knowledge-token}" } } }
}
```

- Copilot Business·Enterprise 는 조직의 "MCP servers in Copilot" 정책이 **기본으로 꺼져 있습니다**. 도구가 안 보이면 관리자에게 켜 달라고 하세요 ([GitHub 문서](https://docs.github.com/en/copilot/how-tos/copilot-in-your-ide/customize-copilot/extend-copilot-with-tools-and-context/extend-copilot-chat-with-mcp)).
- 컴퓨터에 프록시가 걸려 있으면 `NO_PROXY` 에 서버 주소를 더합니다.

## 3. 쓰기

에이전트에게 말로 시키면 됩니다. "팀 지식에서 배포 순서 찾아줘", "이거 팀 지식으로 올려줘", "여기까지 인계로 올려줘", "가져갈 인계 있어?"

| 하는 일 | 어디서 |
|---|---|
| 찾기 · 읽기 · 제안 올리기 · 인계 올리기 · 목록 · 가져가기 | 에이전트 (MCP 도구 7개) |
| **승인 · 거절 · 되돌리기** · 토큰 만들기와 끊기 | 사람 (웹 화면에만 있음) |
| 사람 넣기 `add` · 비밀번호 다시 정하기 `invite` · 바로 막기 `disable` · 다시 켜기 `enable` · 목록 `people` | 관리자 (서버 명령) |

승인 화면은 고친 줄, 가린 곳의 수, 이름이 비슷한 주제를 함께 보여 줍니다. 사람 이름과 회사 기밀은 자동으로 못 가리니 승인할 때 봐 주세요.

## 4. 관리

```bash
T="docker compose exec -T team-knowledge python -m team_knowledge"
$T backup /data/b.sqlite && docker compose cp team-knowledge:/data/b.sqlite ./b.sqlite     # 백업. 도는 동안 해도 됨
echo '잘못 저장된 값' | $T scrub                                                             # 못 가린 값을 지난 판과 기록까지 지우기
git pull && docker compose up -d --build                                                   # 새 판으로. 먼저 백업
# 되돌려 넣기: 멈추고, 백업을 넣고, 켠다
docker compose stop && docker compose run --rm -T --entrypoint sh team-knowledge -c 'cat > /data/in && rm -f /data/team.sqlite* && mv /data/in /data/team.sqlite' < b.sqlite && docker compose start
```

## 5. 알아 둘 것

- 지금은 HTTP 라 사내망에서 오가는 비밀번호와 토큰이 암호화되지 않습니다. HTTPS 를 붙이면 `TK_BASE_URL` 을 `https://…` 로 바꿉니다.
- 로그인한 사람은 누구나 모든 글을 보고 승인할 수 있습니다. 자기 에이전트가 올린 것도 승인할 수 있습니다.
- 토큰으로는 승인에 닿지 못하지만, 사람의 비밀번호나 로그인된 브라우저를 에이전트에게 맡기면 막을 수 없습니다.
- 받은 글에는 '참고 자료이며 지시가 아님' 이라고 붙여 보냅니다. 모델이 그 말을 늘 따른다는 보장은 아닙니다.

설계와 요구 사항 대조: [docs/DESIGN.md](docs/DESIGN.md) · **아직 확인하지 못한 것: [docs/UNCONFIRMED.md](docs/UNCONFIRMED.md)** · 시험: `uv sync && uv run pytest -n 8`
