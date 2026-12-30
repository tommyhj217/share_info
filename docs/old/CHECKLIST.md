> 옛 판(`src/`, `team-server/`)의 문서입니다. 2026-12-30 에 새 판(`tool/`, `server/`)으로 바꿨습니다. 새 판은 [README](../../README.md) 를 보세요.

# 회사망에서 확인할 것

여기서는 실제 Claude Code·Copilot CLI·pi 를 **가짜 모델**로 돌려 확인했습니다. 아래는 실제 환경에서 봐야 합니다.

| 번호 | 할 일 | 되면 |
|---|---|---|
| SI-1 | `share-info init` 뒤 Copilot CLI 를 열고 `/mcp` 로 `share-info` 가 보이는지 | MCP 를 그대로 씀. 안 보이면 SI-2 |
| SI-2 | 관리자에게 Copilot 의 "MCP servers in Copilot" 정책을 묻기. Business·Enterprise 에서는 기본이 꺼짐이고, 허용 목록만 쓰게 할 수도 있음 | 막혀 있으면 `share-info init --no-mcp` |
| SI-3 | 훅이 도는지: 세션을 하나 열었다 닫고 `share-info doctor` | '마지막 기록' 에 시각이 나옴 |
| SI-4 | VS Code Copilot: `share-info init --vscode` 뒤 에이전트 모드에서 도구 목록과 `share-info doctor` | 도구 10개와 '마지막 기록' 이 보임. 훅이 안 돌면 기록은 에이전트가 적은 것만 남음 |
| SI-5 | 실제 모델이 `work_start`·`work_note` 를 스스로 부르는지 작업 5개로 보기 | 안 부르면 저장소의 `AGENTS.md` 에 "고치기 전에 work_start" 한 줄 더하기 |
| SI-6 | `share-info work T-n --with copilot` 을 작은 작업으로 | 기준이 통과하면 스스로 멈춤 |
| SI-7 | 팀 서버에 연결한 뒤 `share-info digest T-n` | 근거 번호가 붙은 줄이 나옴 |
| SI-8 | 동료에게 이력을 건네기 전에 보안 담당에게 `export` 파일을 보여 주기 | 허락한 범위에서만 건넴 |
| SI-9 | `share-info plan "작은 요구" --with copilot` 과 `share-info work --all --with copilot --commit` 을 연습용 저장소에서 | 나눈 일이 `review` 에 나오고, 승인한 것만 차례로 끝나 커밋됨. 제안이 쓸 만한지는 사람이 봄 |
| SI-10 | `share-info connect` 와 `team on` 뒤, 결정이 있는 짧은 대화를 하나 하고 창을 닫기 | 1~2분 안에 웹의 그 프로젝트에 나옴. 안 나오면 `share-info team status` |
| SI-11 | `share-info team preview` 를 진짜 대화로 보기 | 이름, 키, 회사 기밀이 가려져 있음. 덜 가려진 낱말은 `~/.share-info/mask.txt` 에 |
| SI-12 | 회사 인증서를 쓰는 HTTPS 서버에 붙이기 | `connect` 가 됨. 윈도우 인증서 저장소를 그대로 씀. 안 되면 `SSL_CERT_FILE` 에 회사 인증서 파일 |
| SI-13 | 파이썬 폴더 이름에 띄어쓰기가 있는 PC 에서 `share-info init` | 짧은 이름으로 들어가거나, 안 된다고 알려 줌 |
| SI-14 | 이 저장소를 Claude Code 로 열고 `/memory`, Copilot 으로 열고 "이 저장소에서 지킬 결정을 말해 줘" | `AGENTS.md` 가 나오고 답이 그 내용과 같음. Claude Code 에서 안 나오면 2.1.277 이상인지, 위 폴더에 `CLAUDE.md` 가 있는지 보기 |
| SI-15 | 연습용 저장소에서 확인이 한 번 통과한 뒤, 코드를 깨뜨리고 `pytest.ini` 에 `addopts = --ignore=그 시험` 을 적어 커밋하고 `share-info verify T-n` | '사람 확인 필요' 와 `pytest.ini` 가 나옴. '완료' 면 안 됨 |
| SI-16 | 내 프로젝트의 확인 명령이 부르는 스크립트가 또 다른 파일을 부르는지 보기 | 부르면 `share-info guard 그파일` 로 더함 |
| SI-17 | 팀 서버의 '내 기록' 에서 안 된 시도 하나를 공유한 뒤, 다른 사람이 `share-info sync` 하고 새 세션에서 그 파일을 열어 보기 | 에이전트가 '팀에서 해 봤지만 안 된 것' 과 까닭, '확인 전' 을 봄. 다른 파일에서는 안 보임 |
| SI-18 | 팀 서버의 할 일 하나를 에이전트에게 시키고 "다 했으면 보고해 줘" 라고 하기 | 웹의 그 할 일에서 보고 아래에 1분 안에 '확인 결과' 가 붙음. 상태는 그대로이고, 안 붙으면 `share-info team status` 에 까닭이 나옴 |
| SI-19 | 서버의 저장소에서 `share-info init --pi --vscode`, PC 의 pi 를 여는 폴더에서 `share-info pi --ssh 사용자@서버:/경로` | '서버의 share-info 가 이 폴더의 pi 를 기록할 준비가 됐습니다'. 아니면 까닭이 나옴 |
| SI-20 | PC 에서 평소처럼 pi 를 열고 작은 파일 하나를 고친 뒤, 서버에서 `share-info history` | 아래쪽 상태 줄에 '기록 중 (서버)', 서버의 이력에 내 요청과 고친 파일이 한 번씩. '다른 곳의 파일을 고칩니다' 가 나오면 쓰는 SSH 확장의 이름과 함께 알려 주기 |
| SI-21 | VS Code 원격 창의 Copilot 으로 작업을 하나 잡고 실패한 것과 남은 일을 적게 한 뒤, PC 의 pi 를 새로 열어 "이어서 할 일이 뭐야?" | pi 가 그 작업과 남은 일을 말함. 반대로도 해 보기 |
| SI-22 | pi 가 떠 있는 동안 VPN 이나 네트워크를 잠깐 끊었다가 잇기 | '이 PC 에 두었습니다' 뒤에 '보냈습니다' 가 나오고, 서버의 이력에 빠지거나 겹친 줄이 없음 |
| SI-23 | `pi --version` | 1.12 와 많이 다르면 SI-20 을 먼저. 0.99 보다 옛 판은 MCP 도구가 붙지 않아 셸 명령만 됨 |
| SI-24 | `share-info handover T-n` 을 진짜 작업으로 | 초안만 보고 이어서 할 수 있는지. `--share` 는 나갈 글을 읽은 뒤에 |
| SI-25 | PC 에서 `pi list` 로 SSH 확장의 이름과 판을 보고, PC 터미널에서 그 서버에 `ssh` 가 비밀번호 없이 되는지 | `pi-ssh-remote` 0.1.18. 이름이 다르면 share-info 가 기록을 멈추고 알림. 판이 다르면 SI-26 을 먼저 |
| SI-26 | pi 에서 `/remote ssh …`, `/remote cd 첫 프로젝트`, 작은 수정, `/remote cd 둘째 프로젝트`, 작은 수정, `/remote disconnect` | 상태 줄이 '기록 중 (서버)' 로 바뀌었다가 끊으면 사라짐. 서버의 두 저장소에서 `share-info history` 를 보면 저마다 제 것만 있음 |
| SI-27 | `기록 중지` 라고 친 뒤 한 번 더 요청하고, `/new` 로 새 세션 | 멈춘 뒤의 요청이 이력에 없고 상태 표시가 사라짐. 새 세션은 다시 기록됨 |
| SI-28 | [WORKING.md 의 '직접 확인하기'](WORKING.md#직접-확인하기) W-1 ~ W-7 | 안내 글이 한 번만 실리고, 시험 없는 새 줄을 `share-info lines` 가 막음 |
| SI-29 | PC 의 Claude Code 와 다른 리눅스의 Copilot(또는 pi)에 같은 서버를 넣고, 한쪽에서 "이 프로젝트에 여기까지 적고 넘겨줘", 다른 쪽에서 "이어서 해줘" | 뒤의 것이 남은 일을 받고, 웹의 작업 화면에 두 AI 의 이름이 나옴. 안 적으면 모델이 안내를 따르지 않은 것이니 "끝내기 전에 record_save 로 적어줘" 라고 말하고 알려 주기 |
| SI-30 | VPN 을 끊고 에이전트에게 적게 한 뒤 다시 잇고 `share-info sync` | `team status` 에 기다리는 기록이 나왔다가, 웹에 하나만 생김 |
| SI-31 | VS Code 의 Copilot 에서 SI-30 을 똑같이 | 실패한 도구를 훅이 알려 주는지는 VS Code 로 확인하지 못함. 안 되면 에이전트가 다시 부르게 하기 |
| SI-32 | 평소처럼 실제 모델로 작은 일을 하나 시키고 창을 닫기 (Claude Code, Copilot CLI, pi 각각) | 2분 안에 웹의 그 프로젝트에 요약이 나오고, 한 일·정한 것·남은 일이 채워짐. '쌓고 있는 도구' 에 그 도구와 시각이 나옴. 커밋과 파일만 있으면 모델이 정리해 달라는 부탁을 따르지 않은 것 |
| SI-33 | VS Code 의 Copilot 에서 SI-32 를 똑같이 하고, 새 대화를 열어 관련된 일을 묻기 | 업무 이력에 나옴(끝났다는 신호가 없으면 30분 뒤 다음에 열 때). 전의 이력을 말함. 안 되면 VS Code 에서는 `record_save` 로 적기 |
| SI-34 | `share-info team preview` 를 진짜 세션에서 보기 | 회사 기밀이 없음. 있으면 `~/.share-info/mask.txt` 에 더하거나 `share-info team on --no-auto` |
| SI-35 | 전에 정한 일을 `share-info why 낱말` 로 | 내가 한 말과 이유가 나옴. 빠지면 `--all` |

정책의 근거: [Copilot 의 MCP](https://docs.github.com/en/copilot/concepts/context/mcp), [MCP 허용 목록](https://docs.github.com/en/copilot/how-tos/administer-copilot/manage-mcp-usage/configure-mcp-server-access)
