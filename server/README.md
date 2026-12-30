# 위키 서버

늘 켜진 컴퓨터 한 대에 Docker 로 둡니다. PC 도구가 보낸 요점을 모으고, 사내 Azure 로 프로젝트별 위키를 씁니다.

## 켜기

```bash
git clone https://github.com/tommyhj217/share_info.git
cd share_info/server
cp .env.example .env          # TK_BASE_URL 과 Azure 칸을 채움. 키는 여기에만 두고 채팅이나 커밋에 넣지 않음
docker compose up -d --build
docker compose exec -T server python -m history_server add 내이름      # 나온 링크를 열어 비밀번호를 정함 (24시간)
docker compose exec -T server python -m history_server wiki            # Azure 설정이 맞는지 지어낸 요점으로 한 번 불러 봄
```

웹에 로그인해 **도구 연결**에서 토큰을 만들고, [PC 도구](../tool/README.md)를 켭니다. Azure 칸을 비워 두면 위키 글 대신 요점 목록이 보이고 나머지는 모두 됩니다.

회사망에서 이미지를 만들 때 `CERTIFICATE_VERIFY_FAILED` 가 나오면, 회사 인증서(PEM)를 `server/certs/company-ca.pem` 에 두고 다시 만듭니다. 밖으로 나갈 때 프록시를 써야 하면 `docker compose build --build-arg HTTPS_PROXY=http://프록시:포트` 로 만듭니다.

## 화면

| 메뉴 | 보이는 것 |
|---|---|
| 프로젝트 | 내 프로젝트마다 새로 온 것, 남은 일 |
| 프로젝트 하나 | **위키**(개요, 정한 것, 안 되는 것, 규칙과 사실, 남은 일), 날짜별 이력, 요점 모두 |
| 팀 지식 | 누구든 '팀 전체에 공개' 한 요점 |
| 찾기 | 볼 수 있는 모든 프로젝트에서 |
| 도구 연결 | PC 도구의 토큰 |

- 위키 문장 끝의 번호를 누르면 근거가 된 요점이 나옵니다. **틀렸으면 그 요점을 고치거나 '틀림' 을 누르세요.** 틀린 문장은 바로 사라지고 위키가 다시 써집니다.
- 요점이나 세션 전체를 '프로젝트에 공개' 나 '팀 전체에 공개' 로 고르고, 언제든 거둘 수 있습니다. 프로젝트 설정에서 '저절로 공개' 를 켜면 그 뒤의 것은 그 프로젝트의 구성원에게 저절로 보입니다. 팀 전체로는 저절로 가지 않습니다.
- 동료가 보는 위키는 공개한 요점만으로 따로 써집니다.

## 둘이 쓰기 전에 HTTPS 로

HTTP 로는 토큰과 요점이 암호화되지 않은 채 사내망을 지나갑니다. 그래서 사람이 둘 이상이면 HTTPS 가 될 때까지 서버가 이력을 주고받지 않습니다. PC 에 두었다가 바뀌면 저절로 이어서 보냅니다.

1. 회사에서 받은 인증서와 키를 `server/certs/` 에 둡니다. 폴더의 주인은 10001 이어야 합니다 (`sudo chown -R 10001 certs`).
2. `.env` 에 `TK_TLS_CERT=/certs/파일.crt`, `TK_TLS_KEY=/certs/파일.key` 를 적고 `TK_BASE_URL` 을 `https://` 로 바꿉니다.
3. `docker compose up -d` 뒤 PC 마다 `share-info connect https://…` 를 다시 합니다. 보낸 것과 켜 둔 프로젝트는 그대로입니다.

## 사람과 백업

아래는 모두 `docker compose exec -T server python -m history_server` 뒤에 붙입니다.

| 명령 | 하는 일 |
|---|---|
| `add 이름` / `invite 이름` | 사람 넣기 / 비밀번호를 잊었을 때 링크 다시 만들기 |
| `disable 이름` / `enable 이름` | 토큰과 로그인을 바로 막기 / 다시 켜기 |
| `backups` | 하루 한 번 저절로 만든 백업 목록 (7일치) |
| `trail` (`--days 90`) | 누가 언제 무엇을 했는지. 요점 `I-3`, 세션 `S-2`, 프로젝트 `P-1` 처럼 번호만 나오고 글은 나오지 않음 |
| `usage` | Azure 토큰을 얼마나 썼는지 |
| `scrub` | 가리지 못하고 저장된 값을 백업까지 모두 지우기 |

되돌리기: 서버를 멈추고 백업을 제자리에 넣은 뒤 다시 켭니다. 지금 파일은 옆 폴더에 남겨 둡니다.

```bash
docker compose cp server:/data/backups/auto-날짜.sqlite ./b.sqlite && docker compose stop
docker compose run --rm -T --entrypoint sh server -c 'set -e; umask 077; cat > /data/in; test -s /data/in; d=/data/old-$(date +%Y%m%d-%H%M%S); mkdir $d; mv /data/history.sqlite* $d; mv /data/in /data/history.sqlite' < b.sqlite
docker compose up -d --wait
```

새 판으로: `git pull && docker compose up -d --build`. 옛 `team-server` 의 자료는 이어받지 않습니다(시험용이라 새로 시작하기로 사람이 정함).

## 시험

```bash
cd server && uv sync --frozen && uv run --frozen pytest -q -n 4
```

Azure 는 가짜입니다. **실제 모델이 위키를 잘 쓰는지는 `wiki` 명령과 실제 화면으로 봐야 합니다.** 설계와 이유는 [docs/DESIGN.md](docs/DESIGN.md) 에 있습니다.
