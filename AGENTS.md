# 이 저장소에서 일하는 에이전트에게

Claude Code, GitHub Copilot, pi 가 세션을 열 때 이 파일을 저절로 읽습니다. 사람과 에이전트가 함께 정한 것과, 고치고 확인하는 순서를 적었습니다.
짧게 두려고 이유는 문서에 있고 여기서는 가리키기만 합니다. 아래 결정을 바꾸는 일이면 고치기 전에 그 문서를 읽고 사람에게 묻습니다.

## 무엇이 어디에

| 곳 | 하는 일 | 문서 |
|---|---|---|
| `src/share_info/` | PC 에 까는 도구. 훅으로 작업을 기록하고, 이력·지식·결정을 다음 세션에 이어 주고, 완료를 확인 결과로 판정. 파이썬 3.10 이상, 다른 패키지 없음 | [README](README.md) · [설계와 이유](docs/DESIGN.md) · [확인할 것](docs/CHECKLIST.md) |
| `team-server/` | 팀이 함께 쓰는 서버. 지식·인계·할 일·결정 이력. 파이썬 3.13, SQLite 파일 하나 | [README](team-server/README.md) · [설계와 이유](team-server/docs/DESIGN.md) · [확인하지 못한 것](team-server/docs/UNCONFIRMED.md) |

파일마다 맡은 일은 `docs/DESIGN.md` 의 '코드 지도' 와 각 파일의 첫 줄에 있습니다. `src/share_info/mask.py` 와 `team-server/team_knowledge/mask.py` 는 같은 파일이라 함께 고칩니다.

## 시험

```bash
python -m pip install -e ".[dev]" && python -m pytest -q                          # PC 쪽
cd team-server && uv sync --frozen && uv run --frozen pytest -q -n 4              # 서버 쪽
TEAM_SERVER=1 SHARE_INFO_REAL=1 python -m pytest -q tests/test_two_people.py tests/test_real_tools.py   # 둘을 이어서. claude, copilot, uv 가 있어야 함
SHARE_INFO_REAL=1 python -m pytest -q tests/test_pi.py                            # 실제 pi 와 가짜 SSH. pi 1.12 가 있어야 함
```

모두 가짜 모델과 FAKE 자료로 돕니다. 그래서 **시험이 통과해도 실제 모델이 잘 고르는지는 모릅니다.** 그것은 아래의 `samples` 로 봅니다.

## 지켜야 할 결정

이유는 `docs/DESIGN.md` 의 '팀 서버로 보내기', 'pi 와 SSH 원격' 과 `team-server/docs/DESIGN.md` 의 '정한 것과 이유' 에 있습니다.

**대화와 비밀**
- 세션 요약은 PC 가 아니라 서버를 거쳐 Azure OpenAI 가 합니다. 다른 AI 는 쓰지 않고, 키는 서버의 `.env` 에만 둡니다.
- 서버는 대화를 저장하지 않습니다. 저장 파일, 로그, 오류 글, 임시 파일, 백업 어디에도 남기지 않습니다.
- 사용자가 한 말의 원래 문장은 PC 에만 둡니다. 서버에는 정리한 글과 '말한 것' 같은 표시만 갑니다.
- 비밀값과 개인정보는 보내기 전과 저장하기 전에 가립니다.
- AI 를 부르는 곳은 `team-server/team_knowledge/azure.py` 하나이고, 부를 때마다 토큰을 장부에 적고 하루 한도를 봅니다. 새로 부르는 곳을 만들어도 이 길을 지납니다.
- HTTP 는 혼자 시험할 때만 받습니다. 둘 이상이면 HTTPS 여야 합니다.
- PC 의 세션 이력은 90일 뒤에 지웁니다. 작업, 메모, 확인 결과, 지식은 남깁니다.

**기록하는 곳 (pi 와 SSH)**
- 세 도구는 같은 저장 파일과 같은 규칙을 씁니다. pi 확장(`pi_extension.ts`)은 넘기기만 하고, 정하는 것은 모두 `hook.py` 에 둡니다.
- 기록은 코드가 있는 컴퓨터에 하나만 둡니다. PC 의 pi 가 SSH 로 서버의 파일을 고치면 서버의 기록을 씁니다. 서버를 짐작하지 않고, 어긋나면 기록을 멈추고 알립니다.
- 사람이 직접 친 글만 사용자의 말입니다. 다른 프로그램, 확장, 에이전트가 넣은 글은 그렇게 표시하고 확정에 쓰지 않습니다.

**결정과 이유**
- 사용자가 친 글에서 글자 그대로 찾은 것만 '말한 것' 입니다. "응" 만 했으면 '동의함' 이고 이유는 'AI 추정' 입니다. 이유가 없으면 '이유 미확인' 으로 두고 지어내지 않습니다.
- 말한 이유는 따로 결정으로 만들지 않고 그 결정의 이유에 넣습니다. 무엇과 왜는 말한 낱말 그대로 씁니다.
- 나중에 이유를 말하거나 결정을 바꾸면 새로 만들지 않고 본인의 기존 결정에 저절로 넣습니다. 전 내용은 이력으로 남깁니다.
- 본인의 말로 확인된 것만 넣습니다. AI 의 추측으로 덮어쓰지 않고, 어느 결정인지 가려지지 않으면 사람이 고르게 둡니다.
- 서로 다른 기록 가운데 저절로 묶는 것은 똑같은 것뿐입니다. 비슷한 것과 팀원의 것은 후보로만 보여 줍니다.

**지식**
- 대화에서 말한 사실, 규칙, 쓰는 법은 표시가 없어도 모읍니다. AI 만 말한 것, 한 번의 지시, 지금만의 상태, 묻거나 짐작한 말은 모으지 않습니다.
- 모은 지식은 나만 봅니다. 팀에는 본인이 웹에서 올릴 때만 제안으로 갑니다.

**사람이 하는 일**
- 모인 기록은 처음에 본인만 봅니다. 자동 공유한 결정은 바로 보이되 '확인 전' 이고, 확정은 사람이 웹에서만 합니다.
- 해 봤지만 안 된 것도 본인이 공유한 것만 팀원에게 갑니다. 같은 파일을 여는 때에만, 근거와 '확인 전' 표시를 붙여 알리고 막지는 않습니다.
- 할 일은 에이전트가 제안과 보고만 합니다. '다 했다' 는 보고에는 PC 가 본 확인 결과를 붙이되, 모두 통과해도 상태는 사람이 바꿉니다. 맡긴 일은 그 사람이 받기를 눌러야 그 사람의 일입니다. 인계를 가져가면 이어진 할 일의 담당자도 함께 바뀝니다. 빠른 메모는 쓴 사람만 봅니다.
- 인계는 기록에서 옮긴 초안까지만 도구가 만들고, 올리는 것은 사람이 터미널에서 나갈 글을 보고 정합니다.
- 승인, 확정, 공유, 상태 바꾸기를 MCP 도구로 만들지 않습니다.

**완료**
- 완료는 허락된 확인이 지금 커밋에서 통과했거나 사람이 확인했을 때뿐입니다. 있던 시험이나 확인 방법을 정하는 파일이 바뀌었으면 통과해도 사람이 봅니다.

**이 저장소**
- 공개 저장소입니다. 실제 작업 이력, 회사·사람·제품을 짐작할 말, 키를 코드, 문서, 시험 자료, 커밋 글에 넣지 않습니다. 지어낸 자료에는 FAKE 라고 적습니다.
- AtriMem 은 생각만 참고합니다. 그 코드와 패키지를 가져오지 않습니다. 새 패키지는 꼭 필요할 때만, 사람에게 먼저 묻고 더합니다.
- main 에 합치는 것은 사람이 정합니다.

## 새 판으로 올리고 실제 모델로 보기

```bash
# 서버: share_info/team-server 에서. 저장 형식이 바뀌었으면 before-… 백업을 먼저 만들고 스스로 옮김
git pull && docker compose up -d --build
docker compose exec -T team-knowledge python -m team_knowledge samples            # FAKE 대화를 실제 모델에 보내 기대와 견줌. 저장하지 않음
docker compose exec -T team-knowledge python -m team_knowledge samples 바꾸기      # 이름에 그 낱말이 든 것만

# PC: share_info 폴더가 있는 곳에서
git -C share_info pull && python -m pip install ./share_info
```

서버를 올리거나 다시 켜는 일은 사람이 시켰을 때만 합니다.

## samples 에서 '다름' 이 나오면

1. 그 줄과 아래의 '나온 것' 을 `team-server/team_knowledge/samples.json` 의 같은 이름과 견줍니다. 같은 이름만 몇 번 더 돌려 늘 그런지, 가끔 그런지 봅니다.
2. `cd team-server && uv run --frozen pytest -q tests/test_samples.py` 를 돌립니다. 통과하면 모델이 바르게 답했을 때 코드는 맞게 처리한다는 뜻이니 프롬프트부터 봅니다.
3. 고칠 곳은 `team-server/team_knowledge/` 에 있습니다.
   - 결정, 이유, 지식을 잘못 뽑음: `summarize.py` 의 `PROMPT`
   - 모델의 답은 맞는데 표시가 내려가거나 버려짐: `summarize.py` 의 `Check`
   - 맞는 결정에 못 붙거나 이력이 다름: `summarize.py` 의 `place`, `decisions.py` 의 `collect`
4. 한 번에 한 가지만 고칩니다. 말만 바꾼 비슷한 FAKE 대화를 `samples.json` 에 더하고, 그 답을 흉내 낸 시험을 `tests/test_summarize.py`, `test_changes.py`, `test_facts.py` 가운데 맞는 곳에 더합니다.
5. **샘플의 기대값을 나온 결과에 맞춰 바꾸지 않습니다.** 기대값은 위의 결정에서 나온 것입니다. 기대값이 틀렸다고 보이면 사람에게 묻습니다.
6. 시험을 모두 돌린 뒤 `samples` 를 처음부터 다시 돌려, 맞던 것이 틀려지지 않았는지 봅니다.

실제 대화로 문제를 찾았으면 그 대화를 옮기지 말고, 같은 모양의 FAKE 대화를 새로 지어 씁니다.

## 이 파일을 고칠 때

- 결정이 바뀌면 이 파일과 해당 `DESIGN.md` 를 같은 PR 에서 고칩니다. 이유는 사람이 실제로 말했거나 확인한 것만 적고, 모르면 '이유 미확인' 이라고 적습니다.
- `CLAUDE.md` 나 `.github/copilot-instructions.md` 를 따로 만들지 않습니다. 까닭은 `docs/DESIGN.md` 의 '에이전트가 읽는 안내' 에 있습니다.
