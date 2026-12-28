# share-info

Claude Code 와 GitHub Copilot 이 한 작업을 기록해 두고, 다른 에이전트가 그 이력과 지정한 지식을 이어받게 하는 도구입니다.
슈퍼바이저가 작업마다 어디까지 됐는지를 **에이전트의 말이 아니라 확인 결과로** 정합니다.

- 파이썬 3.10 이상과 깃만 있으면 됩니다. 다른 패키지를 쓰지 않습니다.
- 기록·이어받기·완료 판정은 AI 를 부르지 않습니다. 긴 이력 요약(`digest`) 하나만 Azure OpenAI 를 쓰고, 안 써도 됩니다.
- 이력은 이 컴퓨터의 `~/.share-info/` 에만 남습니다. **이 저장소에는 도구 코드만 있고, 작업 이력은 올리지 않습니다.**

팀이 함께 쓰는 지식·작업 인계 서버는 [team-server](team-server/README.md) 에 따로 있습니다. 아래는 내 컴퓨터에서 혼자 쓰는 도구입니다.

## 시작하기

```bash
git clone https://github.com/tommyhj217/share_info.git
python -m pip install ./share_info

cd 내-프로젝트
share-info init                                   # 훅(기록)과 MCP(꺼내 쓰기)를 켬
share-info check tests "python -m pytest -q"      # 완료를 확인할 명령을 사람이 정함
share-info know docs/rules.md                     # 에이전트가 늘 읽을 문서 지정
share-info doctor                                 # 설정 확인
```

그다음 그 저장소에서 Claude Code 나 Copilot 을 새로 엽니다. MCP 서버를 써도 되는지 물으면 확인하고 허락하세요.
VS Code 의 Copilot 은 `share-info init --vscode` 로 켭니다. 회사 정책으로 MCP 가 막혀 있으면 `--no-mcp` 로 켜면 훅과 셸 명령만으로 돌아갑니다.

## 어떻게 이어지나

1. 세션을 열면 지정한 지식, 남은 작업, 이어서 할 만한 것이 대화에 자동으로 들어갑니다.
2. 에이전트가 `work_start` 로 작업을 잡습니다. 앞 세션이 해 보고 안 된 것, 정한 것, 남은 일, 확인 결과를 받습니다.
3. 요청, 고친 파일 이름, 돌린 명령과 결과는 훅이 저절로 기록합니다. 전에 실패한 시도가 있는 파일을 고치면 그때 알려 줍니다.
4. 끝났다고 하면 바꾼 것을 적고 `work_verify` 를 부릅니다. `work_verify` 가 사람이 허락한 명령을 직접 돌려 상태를 정합니다.
5. 다른 도구가 같은 작업을 이어받습니다. 한 작업은 한 번에 한 세션만 잡습니다.

## 나를 대신해서 정리하고 하기

정하는 것은 사람이고, 나누기·하기·확인·정리는 도구와 에이전트가 합니다.

```bash
share-info plan "입력 검사를 더 엄격하게" --with claude   # 1. 에이전트가 코드를 읽고 작은 일로 나눠 제안 (코드는 못 고침)
share-info review                                      # 2. 하나씩 보고 예 / 아니오 / 나중에
share-info work --all --with claude --commit           # 3. 승인한 일을 차례로. 확인을 통과한 것만 이 브랜치에 커밋
share-info today                                       # 4. 모든 프로젝트에서 내가 정할 것만
share-info changes                                     #    누가 무엇을 바꿨는지. share-info undo N-12 로 되돌림
```

- `work --all` 은 확인 명령이 허락된 일만 맡깁니다. 막히거나 사람이 봐야 하는 일은 넘기고 다음 일을 합니다. 실패했거나 커밋하지 않은 변경이 남으면 섞이지 않게 멈춥니다.
- `--commit` 을 켜지 않으면 커밋하지 않습니다. 켜도 올리거나(push) 합치지(merge) 않고, 있던 시험을 고쳤거나 정한 범위를 벗어났으면 커밋하지 않습니다.
- 사람이 시작한 때만 돌고, 저절로 시작하지 않습니다.

## 작업 상태

| 상태 | 뜻 |
|---|---|
| 할 일 · 진행 중 · 멈춤 | 아직 마쳤다고 하지 않음. 30분 넘게 움직임이 없으면 멈춤 |
| 확인 필요 | 마쳤다고 하지만 확인을 안 돌렸거나, 통과한 뒤 코드가 바뀌었거나, 결과를 모름 |
| 기준 실패 | 확인 명령이 실패함 |
| 커밋 전 | 통과했지만 커밋하지 않은 변경이 있음 |
| 승인 전 | 에이전트가 나눠 제안한 일. 사람이 승인해야 시작할 수 있음 |
| 허락 필요 | 에이전트가 제안한 확인 명령을 사람이 아직 허락하지 않음 |
| 사람 확인 필요 | 기준이 없거나, 사람이 봐야 하는 기준이거나, 작업 중에 있던 시험을 고치거나 지웠거나, 정한 범위 밖을 고침 |
| 완료 | 지금 코드에서 모두 통과하고 커밋됐거나, 사람이 `share-info done` 을 실행함 |

시험이 하나도 돌지 않았거나, 시간이 넘었거나, 확인하는 동안 코드가 바뀌면 통과가 아니라 **모름**입니다.

## 프로젝트별 지식

- 프로젝트마다 저장 파일이 따로입니다. 에이전트가 다른 프로젝트를 고르는 방법은 없습니다.
- **확정은 사람만** 합니다. 대화에 `지식: …` 이나 `결정: 주제 = …` 로 적거나 `share-info know` 를 씁니다. 에이전트가 적은 것은 제안이고 `share-info confirm K-3` 전까지 사실로 주지 않습니다.
- 근거 파일이 바뀌면 지우지 않고 `다시 확인` 표시를 붙입니다.
- 다른 프로젝트에는 `share-info share K-3 --to 프로젝트` 로 나눈 것만 보입니다.
- 대화에 `기록 중지` 라고 적으면 그 세션은 더 남기지 않습니다.

## 사람이 쓰는 명령

```bash
share-info board                      # 모든 프로젝트를 한 화면에 (http://127.0.0.1:8790)
share-info status                     # 이 프로젝트의 작업
share-info start "입력 검사 추가" --check tests --done "음수도 막는다"
share-info work T-3 --with copilot    # 맡기고, 확인하고, 모자라면 다시 시킴 (기본 3번까지)
share-info approve                    # 허락을 기다리는 확인 명령
share-info knowledge                  # 지식과 제안
share-info export T-3 -o t3.share.json   # 동료에게 건넬 파일. 미리보기를 보고 만듦
share-info backup -o 기록.zip            # 모든 기록을 파일 하나로. 새 컴퓨터에서 share-info restore 기록.zip
```

`work` 는 완료, 사람이 볼 차례, 막힘, 바뀐 것 없음, 같은 실패 되풀이에서 멈춥니다. 권한은 넓히지 않습니다. 명령 실행 권한이 더 필요하면 `--` 뒤에 그 도구의 옵션을 적습니다.

## 알아 둘 한계

- 훅과 셸 명령의 사람 확인은 실수를 막는 장치입니다. 같은 컴퓨터에서 마음먹고 저장 파일을 고치는 프로그램까지 막지는 못합니다.
- 허락한 확인 명령은 에이전트가 고친 시험 코드를 실행합니다.
- 비밀값은 모양으로 찾아 가립니다. 전부 잡지는 못합니다.
- 완료는 '정한 기준이 통과했다' 는 뜻입니다. 기준이 허술하면 완료도 허술합니다.

설계와 비교한 도구: [docs/DESIGN.md](docs/DESIGN.md) · 회사망에서 확인할 것: [docs/CHECKLIST.md](docs/CHECKLIST.md)

## 시험

```bash
python -m pip install -e ".[dev]" && python -m pytest -q
SHARE_INFO_REAL=1 python -m pytest -q tests/test_real_tools.py    # 실제 Claude Code 와 Copilot CLI + 가짜 모델
```
