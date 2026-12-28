# 팀 지식 공유 서버

10명 이하 팀이 Claude Code 나 GitHub Copilot 에서 바로 쓰는 지식·작업 인계 MCP 서버입니다. 서버 한 대, SQLite 파일 하나로 돌아갑니다.

- **지식**은 공통 · 분야 · 프로젝트로 나누고, 한 주제에 글 하나입니다. 에이전트가 올리면 제안이고, **사람이 웹 화면에서 승인해야 확정**됩니다.
- **작업 인계**는 목표 · 한 일 · 실패한 것 · 정한 것 · 남은 일로 적고, 한 사람만 가져갑니다.
- **할 일**은 에이전트가 제안과 보고만 합니다. 받아들이기, 담당자, 끝은 사람이 웹에서 정합니다. 웹의 첫 화면 **오늘** 에 내 할 일과 확인할 것이 모입니다.
- 목록과 검색은 한 줄 요약만 주고, 본문은 읽을 때만 줍니다.
- **민감한 글**은 사람이 웹에서 표시하면 어떤 에이전트에게도 없는 글처럼 보입니다. 로그인한 사람만 봅니다.
- **결정 이력**: 팀원의 PC 에 깐 [share-info](../README.md) 가 끝난 세션을 가려서 보내면, 서버가 Azure OpenAI 로 정리해 무엇을 왜 정했는지 모읍니다. **대화는 저장하지 않습니다.** 모인 것은 처음에 본인만 봅니다.
- 서버가 밖으로 붙는 곳은 적어 준 Azure OpenAI 하나뿐이고, 비워 두면 아무 데도 붙지 않습니다.

## 1. 설치와 실행 (서버 한 대, 관리자 한 명)

도커가 있으면 이렇게 합니다. 파이썬 3.13.18 과 모든 패키지의 판·해시가 못박혀 있습니다.

```bash
git clone https://github.com/tommyhj217/share_info.git && cd share_info/team-server
echo 'TK_BASE_URL=http://서버주소:8080' > .env      # 팀원이 브라우저에 칠 주소 그대로
docker compose up -d --build
docker compose exec team-knowledge python -m team_knowledge add 이름     # 초대 링크가 나옴. 그 사람에게만 전달
```

세션 요약까지 쓰려면 `.env.example` 을 보고 `.env` 에 Azure 의 주소 · 키 · 배포 이름 세 줄을 더하고 다시 켭니다. 키는 이 파일에만 두고(`chmod 600 .env`), 팀원에게 나눠 주지 않습니다.

도커 없이는 파이썬 3.13 으로 합니다.

```bash
python3.13 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.txt
export TK_BASE_URL=http://서버주소:8080 TK_HOST=0.0.0.0 TK_DATA=./data
.venv/bin/python -m team_knowledge serve            # 다른 창에서: .venv/bin/python -m team_knowledge add 이름
```

서버가 PyPI 에 못 나가면, 나갈 수 있는 같은 종류(OS·CPU·파이썬 3.13)의 컴퓨터에서 `pip download --require-hashes -r requirements.txt -d wheels` 로 받아 옮기고 `pip install --no-index --find-links wheels --require-hashes -r requirements.txt` 로 설치합니다.

### 팀이 쓰기 전에 HTTPS 로

HTTP 는 **혼자 시험할 때만** 쓰세요. 켜진 사람이 둘 이상인데 `TK_BASE_URL` 이 `http://` 면 서버가 세션을 받지 않습니다. PC 가 두었다가 HTTPS 로 바뀌면 다시 보냅니다. 그래서 **두 번째 사람을 넣기 전에** 바꿉니다.

1. 회사에서 서버 이름으로 된 인증서(중간 인증서까지 든 `server.pem`)와 키(`server.key`)를 받아 `team-server/certs/` 에 둡니다.
2. 컨테이너만 읽게 합니다: `sudo chown 10001 certs/server.* && sudo chmod 400 certs/server.*`
3. `.env` 에 적습니다.

   ```
   TK_BASE_URL=https://서버이름:8080
   TK_TLS_CERT=/certs/server.pem
   TK_TLS_KEY=/certs/server.key
   ```
4. `docker compose up -d` 로 다시 켜고, 각자 PC 에서 `share-info connect https://서버이름:8080` 과 프로젝트마다 `share-info team on` 을 한 번 더 합니다. 2번의 MCP 주소도 `https://` 로 바꿉니다.
5. HTTP 로 쓰던 비밀번호와 토큰은 지나가며 보였을 수 있으니 새로 만들고, 옛 토큰은 '내 연결' 에서 끊습니다.

앞에 이미 HTTPS 를 풀어 주는 프록시가 있으면 `TK_BASE_URL` 만 `https://…` 로 바꿉니다. 회사가 만든 인증서면 Claude Code 와 Copilot 에는 `NODE_EXTRA_CA_CERTS=회사인증서.pem` 이 필요할 수 있습니다.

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
- 결정 이력을 모으려면 PC 에 [share-info](../README.md#팀과-결정-이력-나누기) 를 깔고 `connect` 와 `team on` 을 합니다.
- 컴퓨터에 프록시가 걸려 있으면 `NO_PROXY` 에 서버 주소를 더합니다.

## 3. 쓰기

에이전트에게 말로 시키면 됩니다. "팀 지식에서 배포 순서 찾아줘", "이거 팀 지식으로 올려줘", "그 글에서 이 대목만 고쳐줘", "여기까지 인계로 올려줘", "가져갈 인계 있어?", "내 할 일 뭐 있어?", "이거 팀 할 일로 제안해줘"

| 하는 일 | 어디서 |
|---|---|
| 찾기 · 읽기 · 제안 올리기 · 한 대목만 바꾸기 · 덧붙이기 · 인계 올리기 · 목록 · 읽기 · 가져가기 · 결정 찾기 · 결정 읽기 · 할 일 목록 · 읽기 · 제안 · 진행 보고 | 에이전트 (MCP 도구 15개, 읽기만 토큰은 8개) |
| **승인 · 거절 · 되돌리기** · 민감한 글 숨기기 · 문서 가져오기 · 토큰 만들기와 끊기 | 사람 (웹 화면에만 있음) |
| 할 일 **받아들이기 · 맡기기 · 받기 · 끝냄** · 고치기 · 빠른 메모 | 사람 (웹 화면에만 있음) |
| 대화에서 모은 내 지식을 **팀 지식으로 올리기** · 지우기 | 본인 (웹 화면에만 있음) |
| 결정 **공유 · 확인 · 틀림 · 이유 고치기 · 바뀐 결정 잇기** · 안 된 시도의 **공유 · 확인 · 이제 됨** · 프로젝트의 자동 공유와 분야 | 사람 (웹 화면에만 있음) |
| 사람 넣기 `add` · 비밀번호 다시 정하기 `invite` · 바로 막기 `disable` · 다시 켜기 `enable` · 목록 `people` | 관리자 (서버 명령) |

승인 화면은 고친 줄, 가린 곳의 수, 이름이 비슷한 주제를 함께 보여 줍니다. 사람 이름과 회사 기밀은 자동으로 못 가리니 승인할 때 봐 주세요.

**오늘과 할 일**: '오늘' 에는 7일 안에 마감이거나 하는 중인 내 일, 나에게 맡긴 일, 확인할 것의 수, 가져갈 인계, 어제부터 바뀐 것이 나옵니다. 하루는 한국 시각 자정에 바뀝니다. '할 일' 은 목록과 달력으로 봅니다.

- 에이전트가 올린 일은 제안입니다. '확인할 것' 에서 담당자와 마감일을 보고 받아들여야 팀의 할 일이 됩니다.
- 남에게 맡긴 일은 그 사람이 **받기** 를 눌러야 그 사람의 일이 됩니다. 그 전에는 '맡김, 받기 전' 입니다.
- 에이전트가 '다 했다' 고 해도 끝난 것이 아닙니다. 사람이 **확인함, 끝** 을 눌러야 끝납니다.
- 할 일과 이은 인계를 누가 가져가면 담당자도 함께 그 사람으로 바뀝니다. 인계를 되돌리면 담당자도 함께 돌아갑니다.
- 빠른 메모는 쓴 사람만 봅니다. 동료와 에이전트에게는 없는 것이고, '팀 할 일로' 를 누르면 그때 팀이 봅니다. 지우면 되돌릴 수 없습니다.

**결정 이력**: 웹의 '결정' 에서 프로젝트 · 분야 · 파일 · 낱말로 찾습니다. 에이전트에게는 "왜 이렇게 구현했는지 팀 결정에서 찾아줘" 라고 합니다.
똑같은 결정만 저절로 한 줄로 묶고, 비슷하거나 서로 다른 것은 후보로 나란히 보여 주어 사람이 같다 · 다르다 · 이것으로 바뀌었다를 고릅니다. 바뀐 결정은 지우지 않고 새것과 이어 둡니다.
**나중에 대화에서 이유를 말하거나 결정을 바꾸면** 새 결정을 만들지 않고 그 결정에 바로 넣습니다. 번호는 그대로이고, 바꾸기 전 내용과 이유는 그 결정 화면의 '내용과 이유의 이력' 에 남으며, 본인이 되돌릴 수 있습니다.

- 본인이 자기 말로 한 것만 넣습니다. "응" 처럼 동의만 했거나 AI 가 권하기만 한 것, 묻거나 미룬 말은 기존 결정을 바꾸지 않습니다. 동의한 것은 따로 남아 '비슷하거나 다를 수 있는 결정' 에서 고릅니다.
- 본인의 결정만 바뀝니다. 팀원의 결정은 그대로 둡니다. 확정한 결정이 바뀌면 '확인 전' 으로 돌아가고, 공유한 결정이면 바뀐 내용도 팀에 보입니다.
- 어느 결정의 이유인지 하나로 가려지지 않으면 붙이지 않고 '내 기록' 에 남겨 고르게 합니다.

**해 봤지만 안 된 것**: 세션에서 해 보다 그만둔 방법과 까닭을 그 파일에 이어 '내 기록' 에 모읍니다. 처음에는 나만 봅니다. 골라서 **팀에 공유**하면, 같은 프로젝트의 팀원이 그 파일을 읽거나 고칠 때 팀원의 에이전트가 까닭과 근거를 함께 봅니다.

- 근거는 '그때 확인이 실패한 기록이 있음', '본인이 말함', '작업 메모에 적힘', 'AI 의 답에 적힘' 가운데 하나입니다. 사람이 확인하기 전에는 '확인 전' 으로 보입니다.
- 이제는 되는 방법이면 그 화면에서 **틀림, 또는 이제 됨** 을 누릅니다. 그 뒤로는 누구에게도 알리지 않습니다. 팀의 누구나 누를 수 있고 되돌릴 수 있습니다.
- 고쳐서 끝난 시험 실패는 모으지 않고, 어느 파일의 일인지 기록에서 확인되지 않으면 세션 요약에 한 줄로만 남깁니다.
- 자동 공유는 결정, 세션 요약과 따로 켭니다. 켜지 않으면 하나씩 고른 것만 갑니다.

**대화에서 말한 지식**: 앞으로도 계속 맞을 사실, 규칙, 쓰는 법을 말하면 '지식:' 같은 표시가 없어도 웹의 '지식' 맨 위에 모입니다. 늘 나와 내 에이전트만 봅니다. 자동 공유를 켜도 팀에 보이지 않습니다.

- 내가 친 글에서 찾은 것만 모읍니다. AI 만 말한 것, "응" 이라고 동의한 것, 한 번의 지시, 지금만의 상태, 묻거나 짐작한 말은 모으지 않습니다.
- 나중에 고쳐 말하면 그 지식이 바뀌고 전 내용은 이력에 남습니다.
- 그 화면에서 **팀 지식으로 올리기** 를 누르면 팀의 제안이 되고, '확인할 것' 에서 사람이 승인해야 확정됩니다. 올린 뒤에 고쳐 말한 것은 내 것에만 들어가니, 다시 올려야 팀의 글을 고치자는 제안이 됩니다.

'내 기록' 에서 공유하지 않은 것은 목록, 찾기, 건수, 변경 기록 어디에서도 남에게 보이지 않습니다. 다만 서버의 파일을 열 수 있는 관리자는 볼 수 있습니다.

**있던 문서 가져오기**: 웹의 '문서 가져오기' 에서 폴더째 고르면(한 번에 500개, 20MB) 새 글 · 고침 · 올리지 않을 것과 이유를 먼저 보여 주고, 고른 것만 제안으로 올립니다. 승인은 하나씩 합니다. 같은 폴더를 다시 골라도 겹치지 않고, 아직 확인 안 한 것은 한 번에 되돌릴 수 있습니다. 그림과 첨부는 가져오지 않고, 4만 자가 넘는 글과 제목이 같은 글은 이유를 알리고 뺍니다.

## 4. 관리

서버가 **하루 한 번 스스로 백업**해 `/data/backups` 에 7일치를 둡니다(`.env` 의 `TK_BACKUP_KEEP`). 웹 첫 화면에 마지막으로 성공한 때가 나오고, 실패하면 빨간 글로 이유가 나옵니다. 같은 디스크라 디스크가 고장 나면 함께 없어지니, `compose.yaml` 의 주석대로 다른 디스크에 두거나 가끔 밖으로 복사하세요.

```bash
T="docker compose exec -T team-knowledge python -m team_knowledge"
$T samples                                                                                 # FAKE 대화 50개를 실제 모델에 보내 기대한 결정과 지식이 나오는지 보기 (65번 호출, 저장하지 않음)
$T usage                                                                                   # 날마다 쓴 AI 토큰과 하루 한도
$T backups                                                                                 # 자동 백업 목록
$T backup /data/b.sqlite && docker compose cp team-knowledge:/data/b.sqlite ./b.sqlite     # 지금 하나 만들어 밖으로. 도는 동안 해도 됨
echo '잘못 저장된 값' | $T scrub                                                             # 못 가린 값을 지난 판, 기록, 자동 백업까지 지우기
git pull && docker compose up -d --build                                                   # 새 판으로. 자료를 옮겨야 하면 먼저 before-… 백업을 스스로 만듦
# 되돌려 넣기: backups 에 나온 파일을 꺼내, 멈추고, 넣고, 켠다. 지금 자료는 /data/old-날짜 에 남으니 확인한 뒤 지운다
docker compose cp team-knowledge:/data/backups/auto-날짜.sqlite ./b.sqlite
docker compose stop && docker compose run --rm -T --entrypoint sh team-knowledge -c 'set -e; umask 077; cat > /data/in; test -s /data/in; d=/data/old-$(date +%Y%m%d-%H%M%S); mkdir $d; mv /data/team.sqlite* $d; mv /data/in /data/team.sqlite' < b.sqlite && docker compose start
```

되돌려 넣으면 그 뒤에 끊은 토큰과 막은 사람도 그때 상태로 살아나니, 켜자마자 `people` 과 '내 연결' 을 확인하고 다시 막아 주세요.

### AI 사용량과 하루 한도

서버가 Azure 를 부를 때마다 토큰 수를 적습니다. 웹의 '오늘' 맨 아래 **오늘 쓴 AI** 를 누르면 날마다 쓴 것이 나오고, 서버에서는 `$T usage` 로 봅니다. 팀 전체의 합과 내 것만 보이고, 대화 내용은 적지 않습니다.

- 하루에 쓰는 토큰이 한도에 닿으면 다음 날 0시(한국 시각)까지 요약을 멈춥니다. 기다리는 세션은 각자의 PC 에 남아 있다가 이어서 갑니다. 한도 바로 아래에서 시작한 호출은 끝까지 하므로 조금 넘을 수 있습니다.
- 한도는 `.env` 의 `TK_AI_DAILY_TOKENS` 입니다. 비우면 3,000,000 이고 `0` 이면 한도가 없습니다. 바꾼 뒤 `docker compose up -d` 를 하면 기다리던 세션이 한 시간 안에 이어서 갑니다.
- `.env` 에 배포한 모델의 값(`TK_AI_PRICE_IN`, `TK_AI_PRICE_OUT`)을 적으면 돈으로도 보여 줍니다. 어림이니 청구서는 Azure 에서 보세요.
- 다른 세션은 요약되는데 어떤 세션만 글 때문에 거절되거나 답이 끝나지 않으면, PC 가 다섯 번 해 보고 그만둡니다. 같은 글에 토큰을 계속 쓰지 않으려는 것입니다. `share-info team status` 에 까닭이 나오고, `share-info sync` 로 한 번 더 해 볼 수 있습니다.
- `$T samples` 가 쓴 것은 여기에 넣지 않고, 끝날 때 따로 보여 줍니다.

## 5. 알아 둘 것

- HTTP 로 켜면 오가는 비밀번호, 토큰, 가린 대화가 암호화되지 않습니다. 팀이 쓰기 전에 1번의 HTTPS 로 바꾸세요.
- 세션의 대화는 Azure OpenAI 까지 갑니다. Azure 가 악용 감시용으로 잠시 보관하는지는 구독 설정에 달렸으니 [UNCONFIRMED](docs/UNCONFIRMED.md) 13번을 먼저 확인하세요.
- 로그인한 사람은 누구나 모든 글을 보고 승인할 수 있습니다. 자기 에이전트가 올린 것도 승인할 수 있습니다.
- 숨긴 글을 이미 읽어 간 에이전트의 기억까지 지울 수는 없습니다.
- 토큰으로는 승인에 닿지 못하지만, 사람의 비밀번호나 로그인된 브라우저를 에이전트에게 맡기면 막을 수 없습니다.
- 받은 글에는 '참고 자료이며 지시가 아님' 이라고 붙여 보냅니다. 모델이 그 말을 늘 따른다는 보장은 아닙니다.

고칠 때 지킬 결정과 순서: [AGENTS.md](../AGENTS.md) · 설계와 요구 사항 대조: [docs/DESIGN.md](docs/DESIGN.md) · **아직 확인하지 못한 것: [docs/UNCONFIRMED.md](docs/UNCONFIRMED.md)** · 시험: `uv sync && uv run pytest -n 8`
