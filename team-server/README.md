# 팀 지식 공유 서버

10명 이하 팀이 Claude Code 나 GitHub Copilot 에서 바로 쓰는 지식·작업 인계 MCP 서버입니다. 서버 한 대, SQLite 파일 하나로 돌아갑니다.

- **지식**은 공통 · 분야 · 프로젝트로 나누고, 한 주제에 글 하나입니다. 에이전트가 올리면 제안이고, **사람이 웹 화면에서 승인해야 확정**됩니다.
- **작업 인계**는 목표 · 한 일 · 실패한 것 · 정한 것 · 남은 일로 적고, 한 사람만 가져갑니다.
- 목록과 검색은 한 줄 요약만 주고, 본문은 읽을 때만 줍니다.
- **민감한 글**은 사람이 웹에서 표시하면 어떤 에이전트에게도 없는 글처럼 보입니다. 로그인한 사람만 봅니다.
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
2. **내 연결**에서 토큰을 만듭니다. 아래 명령이 토큰까지 채워져 나오니 쓰는 도구 하나를 골라 붙여 넣습니다. 찾아 읽기만 할 곳에는 **읽기만** 토큰을 만드세요.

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

에이전트에게 말로 시키면 됩니다. "팀 지식에서 배포 순서 찾아줘", "이거 팀 지식으로 올려줘", "그 글에서 이 대목만 고쳐줘", "여기까지 인계로 올려줘", "가져갈 인계 있어?"

| 하는 일 | 어디서 |
|---|---|
| 찾기 · 읽기 · 제안 올리기 · 한 대목만 바꾸기 · 덧붙이기 · 인계 올리기 · 목록 · 읽기 · 가져가기 | 에이전트 (MCP 도구 9개, 읽기만 토큰은 4개) |
| **승인 · 거절 · 되돌리기** · 민감한 글 숨기기 · 문서 가져오기 · 토큰 만들기와 끊기 | 사람 (웹 화면에만 있음) |
| 사람 넣기 `add` · 비밀번호 다시 정하기 `invite` · 바로 막기 `disable` · 다시 켜기 `enable` · 목록 `people` | 관리자 (서버 명령) |

승인 화면은 고친 줄, 가린 곳의 수, 이름이 비슷한 주제를 함께 보여 줍니다. 사람 이름과 회사 기밀은 자동으로 못 가리니 승인할 때 봐 주세요.

**있던 문서 가져오기**: 웹의 '문서 가져오기' 에서 폴더째 고르면(한 번에 500개, 20MB) 새 글 · 고침 · 올리지 않을 것과 이유를 먼저 보여 주고, 고른 것만 제안으로 올립니다. 승인은 하나씩 합니다. 같은 폴더를 다시 골라도 겹치지 않고, 아직 확인 안 한 것은 한 번에 되돌릴 수 있습니다. 그림과 첨부는 가져오지 않고, 4만 자가 넘는 글과 제목이 같은 글은 이유를 알리고 뺍니다.

## 4. 관리

서버가 **하루 한 번 스스로 백업**해 `/data/backups` 에 7일치를 둡니다(`.env` 의 `TK_BACKUP_KEEP`). 웹 첫 화면에 마지막으로 성공한 때가 나오고, 실패하면 빨간 글로 이유가 나옵니다. 같은 디스크라 디스크가 고장 나면 함께 없어지니, `compose.yaml` 의 주석대로 다른 디스크에 두거나 가끔 밖으로 복사하세요.

```bash
T="docker compose exec -T team-knowledge python -m team_knowledge"
$T backups                                                                                 # 자동 백업 목록
$T backup /data/b.sqlite && docker compose cp team-knowledge:/data/b.sqlite ./b.sqlite     # 지금 하나 만들어 밖으로. 도는 동안 해도 됨
echo '잘못 저장된 값' | $T scrub                                                             # 못 가린 값을 지난 판, 기록, 자동 백업까지 지우기
git pull && docker compose up -d --build                                                   # 새 판으로. 자료를 옮겨야 하면 먼저 before-… 백업을 스스로 만듦
# 되돌려 넣기: backups 에 나온 파일을 꺼내, 멈추고, 넣고, 켠다. 지금 자료는 /data/old-날짜 에 남으니 확인한 뒤 지운다
docker compose cp team-knowledge:/data/backups/auto-날짜.sqlite ./b.sqlite
docker compose stop && docker compose run --rm -T --entrypoint sh team-knowledge -c 'set -e; umask 077; cat > /data/in; test -s /data/in; d=/data/old-$(date +%Y%m%d-%H%M%S); mkdir $d; mv /data/team.sqlite* $d; mv /data/in /data/team.sqlite' < b.sqlite && docker compose start
```

되돌려 넣으면 그 뒤에 끊은 토큰과 막은 사람도 그때 상태로 살아나니, 켜자마자 `people` 과 '내 연결' 을 확인하고 다시 막아 주세요.

## 5. 알아 둘 것

- 지금은 HTTP 라 사내망에서 오가는 비밀번호와 토큰이 암호화되지 않습니다. HTTPS 를 붙이면 `TK_BASE_URL` 을 `https://…` 로 바꿉니다.
- 로그인한 사람은 누구나 모든 글을 보고 승인할 수 있습니다. 자기 에이전트가 올린 것도 승인할 수 있습니다.
- 숨긴 글을 이미 읽어 간 에이전트의 기억까지 지울 수는 없습니다.
- 토큰으로는 승인에 닿지 못하지만, 사람의 비밀번호나 로그인된 브라우저를 에이전트에게 맡기면 막을 수 없습니다.
- 받은 글에는 '참고 자료이며 지시가 아님' 이라고 붙여 보냅니다. 모델이 그 말을 늘 따른다는 보장은 아닙니다.

설계와 요구 사항 대조: [docs/DESIGN.md](docs/DESIGN.md) · **아직 확인하지 못한 것: [docs/UNCONFIRMED.md](docs/UNCONFIRMED.md)** · 시험: `uv sync && uv run pytest -n 8`
