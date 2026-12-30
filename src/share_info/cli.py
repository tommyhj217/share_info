"""share-info 명령."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

from . import __version__, backup, board, brief, bundle, checks, common, digest, guide, handover, hook, install, knowledge, lines as touched, mcp, recall, runner, team, today as my
from .events import agent_here
from .store import Project, Refused, registry
from .work import KINDS, Desk, task_id

AGENT_ENV = ("CLAUDECODE", "COPILOT_CLI", "PI_CODING_AGENT", "SHARE_INFO_TASK", "SHARE_INFO_PLAN")


def person(what: str) -> None:
    """사람만 하는 일. 에이전트의 셸에는 터미널이 없다. 실수를 막는 장치이고, 마음먹은 우회까지 막지는 못한다."""
    if any(os.environ.get(k) for k in AGENT_ENV) or not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise Refused(f"{what} 은(는) 사람이 터미널에서 직접 해야 합니다. 에이전트는 사용자에게 부탁하세요.")


def yes(q: str) -> bool:
    return input(f"{q} 계속하려면 '예' 를 적으세요: ").strip() in ("예", "yes")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="share-info", description="Claude Code·Copilot·pi 의 작업을 기록하고 이어받고, 어디까지 됐는지 근거로 관리합니다.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="명령")

    def add(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, description=text)
    a = add("init", "이 저장소에서 켜기 (훅과 MCP 설정)")
    a.add_argument("--team", action="store_true", help="커밋해서 함께 쓰는 설정 파일에 넣기")
    a.add_argument("--vscode", action="store_true", help="VS Code 의 MCP 설정(.vscode/mcp.json)도 넣기")
    a.add_argument("--pi", action="store_true", help="이 저장소에서 pi 도 켜기 (확장은 사용자 폴더에 하나)")
    a.add_argument("--no-mcp", action="store_true", help="회사 정책으로 MCP 를 못 쓸 때: 훅과 셸 명령만")
    a.add_argument("--separate", action="store_true", help="원격 주소가 같아도 이 폴더를 다른 프로젝트로")
    add("remove", "이 저장소에서 끄기 (기록은 남김)")
    a = add("pi", "이 컴퓨터의 pi 확장을 넣거나 새 판으로 바꾸기. PC 에서 pi 를 켜고 SSH 로 서버의 파일을 고친다면 --ssh")
    a.add_argument("--ssh", metavar="사용자@서버:/경로", help="이 폴더에서 여는 pi 는 그 서버의 share-info 에 기록하기")
    a.add_argument("--no-ssh", action="store_true", help="이 폴더에 적어 둔 서버 지우기")
    add("doctor", "설정이 제대로 됐는지 보기")
    add("projects", "이 컴퓨터에 등록한 프로젝트")
    add("today", "모든 프로젝트에서 내가 정할 것, 맡길 수 있는 것, 끝난 것")
    add("review", "[사람] 기다리는 것을 하나씩 보고 정하기 (나눈 일, 확인 명령, 지식 제안, 완료)")
    a = add("plan", "[사람] 큰 요구를 에이전트에게 작은 일로 나누게 하기. 승인은 review 에서")
    a.add_argument("what", help="요구. 글이 길면 @파일")
    a.add_argument("--with", dest="agent", choices=list(runner.AGENTS), required=True)
    a.add_argument("--minutes", type=int, default=30)
    a = add("changes", "누가 무엇을 바꿨는지")
    a.add_argument("-n", type=int, default=20)
    a = add("undo", "[사람] 바꾼 것 되돌리기. changes 의 맨 앞 번호를 적음")
    a.add_argument("key")
    a = add("backup", "[사람] 모든 기록을 파일 하나로")
    a.add_argument("-o", "--out", required=True)
    a = add("restore", "[사람] 백업에서 되살리기. 이미 있는 프로젝트는 그대로 둠")
    a.add_argument("file")
    a = add("status", "어디까지 됐는지")
    a.add_argument("task", nargs="?")
    a = add("start", "작업을 잡고 이어받기. T-n 이면 있는 작업, 글이면 새 작업")
    a.add_argument("what")
    a.add_argument("--goal", default="")
    a.add_argument("--done", action="append", default=[], metavar="기준", help="완료 기준 글 (여러 번)")
    a.add_argument("--check", action="append", default=[], metavar="이름=명령", help="확인 명령. 이미 있으면 이름만 (여러 번)")
    a.add_argument("--after", action="append", default=[], metavar="T-n")
    a.add_argument("--priority", type=int, choices=(1, 2, 3), default=2, help="1 먼저, 2 보통, 3 나중")
    a.add_argument("--area", action="append", default=[], metavar="폴더", help="고칠 범위. 벗어나면 사람이 확인 (여러 번)")
    a.add_argument("--take-over", action="store_true")
    a = add("criterion", "완료 기준 더하기")
    a.add_argument("task")
    a.add_argument("--done", action="append", default=[], metavar="기준")
    a.add_argument("--check", action="append", default=[], metavar="이름=명령")
    a = add("note", "작업에 적기")
    a.add_argument("task")
    for k, v in KINDS.items():
        if k != "done":
            a.add_argument(f"--{k}", action="append", default=[], metavar="글", help=v)
    a.add_argument("--file", action="append", default=[], help="관련 파일")
    a = add("verify", "허락된 확인을 돌려 완료인지 정하기")
    a.add_argument("task")
    a.add_argument("-m", "--summary", default="", help="바꾼 것과 확인하지 못한 것")
    a.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    a = add("history", "시간순 이력")
    a.add_argument("task", nargs="?")
    a.add_argument("-n", type=int, default=40)
    a = add("find", "지식·정한 것·실패한 시도 찾기")
    a.add_argument("words", nargs="+")
    a = add("why", "어떻게 정했었는지 이 컴퓨터의 채팅 이력에서 찾기. 낱말이나 팀 서버의 결정 번호(D-n)를 적음")
    a.add_argument("words", nargs="+")
    a.add_argument("-n", type=int, default=8, help="보여 줄 대목의 수")
    a.add_argument("--full", action="store_true", help="글을 줄이지 않고")
    a.add_argument("--all", action="store_true", help="정하는 말이 없어도 낱말이 나온 대목을 모두")
    a = add("propose", "지식 제안하기")
    a.add_argument("topic")
    a.add_argument("text")
    a.add_argument("--file", action="append", default=[])
    a = add("work", "[사람] 작업을 에이전트에게 맡기고 끝날 때까지 확인하며 이어서 하기")
    a.add_argument("task", nargs="?")
    a.add_argument("--all", action="store_true", help="승인된 일을 차례로. 앞 일의 변경이 커밋되지 않으면 멈춤")
    a.add_argument("--commit", action="store_true", help="확인을 통과하면 이 브랜치에 커밋 (올리거나 합치지는 않음)")
    a.add_argument("--limit", type=int, default=10, help="--all 에서 맡길 일의 수")
    a.add_argument("--with", dest="agent", choices=list(runner.AGENTS), required=True)
    a.add_argument("--rounds", type=int, default=3)
    a.add_argument("--minutes", type=int, default=30, help="한 번에 기다릴 시간")
    a.epilog = "-- 뒤에 적은 것은 그 도구에 그대로 넘깁니다. 예: share-info work T-1 --with claude -- --allowedTools 'Bash(npm test)'"
    a = add("approve", "[사람] 확인 명령을 허락하기 (이름이 없으면 목록)")
    a.add_argument("name", nargs="?")
    a = add("check", "[사람] 확인 명령을 직접 정하기")
    a.add_argument("name")
    a.add_argument("command")
    a.add_argument("--timeout", type=int, default=900)
    a = add("lines", "바뀐 파이썬 줄이 시험에서 돌았는지 보기. -- 뒤에 python 에 줄 시험 명령을 적음")
    a.add_argument("--base", default="", metavar="브랜치", help="견줄 곳. 적지 않으면 원격의 기본 브랜치")
    a.add_argument("--min", type=int, default=80, metavar="퍼센트", help="이보다 낮으면 실패로 끝남 (기본 80)")
    a.add_argument("--python", default="", metavar="경로", help="시험을 돌릴 파이썬. 적지 않으면 지금 켜 둔 환경의 python")
    a.epilog = "예: share-info lines -- -m pytest -q tests/test_app.py"
    a = add("guard", "[사람] 바뀌면 사람이 볼 파일을 더 정하기 (확인이 부르는 스크립트 등). 적지 않으면 목록")
    a.add_argument("path", nargs="*", help="저장소 안의 파일이나 폴더. 예: scripts/check.sh, tools/*")
    a.add_argument("--remove", action="store_true", help="적은 것을 목록에서 빼기")
    for n, t in (("done", "[사람] 직접 보고 완료로 정하기"), ("reopen", "[사람] 끝난 작업을 다시 열기"), ("drop", "[사람] 작업을 그만두기")):
        a = add(n, t)
        a.add_argument("task")
        if n == "done":
            a.add_argument("--note", default="")
    a = add("knowledge", "이 프로젝트의 지식 목록")
    a.add_argument("--all", action="store_true", help="틀림·물러남도")
    a = add("know", "[사람] 지식을 확정해서 적기. 파일 경로 하나면 그 문서를 읽게 함")
    a.add_argument("text")
    a.add_argument("--topic", default="")
    a.add_argument("--file", action="append", default=[])
    for n, t in (("confirm", "[사람] 지식 제안을 확정하기"), ("reject", "[사람] 지식이 틀렸다고 하기"), ("retire", "[사람] 지식을 물리기"), ("unshare", "[사람] 나누기를 거두기")):
        add(n, t).add_argument("id")
    a = add("share", "[사람] 확정한 지식을 다른 프로젝트와 나누기")
    a.add_argument("id")
    a.add_argument("--to", action="append", default=[], metavar="프로젝트")
    a.add_argument("--all", action="store_true", help="모든 프로젝트")
    a = add("handover", "인계 초안을 기록에서 만들어 보기. [사람] --share 는 보고 팀 서버에 올리기")
    a.add_argument("task")
    a.add_argument("--share", action="store_true", help="초안을 보고 팀 서버에 올리기 (사람만)")
    a = add("export", "[사람] 동료에게 건넬 파일 만들기")
    a.add_argument("task", nargs="+")
    a.add_argument("-o", "--out", required=True)
    a = add("import", "[사람] 동료의 파일 받기")
    a.add_argument("file")
    a.add_argument("--from", dest="who", required=True, help="누구에게 받았는지")
    a = add("connect", "[사람] 팀 서버에 연결하기. 토큰은 따로 물어봄")
    a.add_argument("url", help="https://서버이름")
    add("disconnect", "[사람] 팀 서버 연결 끊기. 토큰과 받아 둔 결정을 지움")
    a = add("team", "[사람] 이 프로젝트를 팀 서버에 켜고 끄기, 상태, 나갈 내용 미리 보기")
    a.add_argument("do", choices=("on", "off", "status", "preview", "send", "clear"), help="send T-번호: 켜기 전부터 있던 작업의 기록을 보고 보내기. clear: 아직 안 나간 기록을 버리기")
    a.add_argument("task", nargs="?", default="", help="send 에서 작업 번호")
    a.add_argument("--name", default="", help="서버에 보일 프로젝트 이름")
    a.add_argument("--join", action="store_true", help="이름이 같은 프로젝트가 서버에 있을 때, 같은 것이 맞음")
    a.add_argument("--no-auto", action="store_true", help="on 에서: 세션이 끝날 때 업무 요약을 저절로 보내지 않기")
    a.add_argument("--session", default="", help="preview 에서 볼 세션 번호의 일부")
    a = add("sync", "끝난 세션을 지금 보내고 팀의 결정을 새로 받기 (평소에는 저절로)")
    a.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    a = add("decisions", "팀 서버에서 받아 둔 이 프로젝트의 결정과 안 된 시도 찾기. D-n 이면 자세히")
    a.add_argument("words", nargs="*")
    a = add("digest", "긴 이력을 팀 서버의 Azure 모델로 요약 (선택)")
    a.add_argument("task")
    a = add("board", "모든 프로젝트를 한눈에 보는 화면 (이 컴퓨터에서만)")
    a.add_argument("--port", type=int, default=8790)
    a = add("mcp", "MCP 서버 (도구가 부름)")
    a.add_argument("--project")
    add("hook", "훅 (도구가 부름). serve 는 한 줄에 하나씩 받음").add_argument("event", nargs="?", default="")
    return p


def criteria(done: list[str], chk: list[str]) -> list[dict[str, str]]:
    out = [{"text": d} for d in done]
    for c in chk:
        name, sep, command = c.partition("=")
        out.append({"check": name.strip(), "command": command.strip()} if sep else {"check": name.strip()})
    return out


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra: list[str] = []
    if argv[:1] in (["work"], ["plan"], ["lines"]) and "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    a = parser().parse_args(argv)
    a.extra = extra
    if a.cmd == "hook":
        return hook.main(a.event)
    if a.cmd == "mcp":
        return mcp.serve(a.project)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run(a)
    except Refused as ex:
        print(ex, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def run(a: argparse.Namespace) -> int:
    if a.cmd == "projects":
        for d, i in registry():
            print(f"{i.get('name')}  (ID {d.name})  {i.get('root')}")
        return 0
    if a.cmd == "board":
        print(f"http://127.0.0.1:{a.port} 를 여세요. 멈추려면 Ctrl+C")
        board.serve(a.port)
        return 0
    if a.cmd == "lines":                                     # 등록하지 않은 저장소와 CI 에서도 쓴다
        ok, text = touched.check(Path.cwd(), a.extra, a.base, a.min, a.python)
        print(text)
        return 0 if ok else 1
    if a.cmd == "today":
        print(my.today())
        return 0
    if a.cmd in ("backup", "restore"):
        person(f"`share-info {a.cmd}`")
        print(backup.save(Path(a.out)) if a.cmd == "backup" else backup.load(Path(a.file)))
        return 0
    if a.cmd == "connect":
        person("`share-info connect`")
        print(team.connect(a.url, getpass.getpass("토큰 (화면에 보이지 않습니다): ").strip()))
        return 0
    if a.cmd == "disconnect":
        person("`share-info disconnect`")
        team.disconnect()
        print("연결을 끊었습니다. 토큰은 웹의 '도구 연결' 에서도 끊어 주세요.")
        return 0
    if a.cmd == "pi":
        print("\n".join([install.pi_install(), *install.pi_waiting()]))
        if a.ssh or a.no_ssh:
            print(install.pi_remote(Path.cwd().resolve(), "" if a.no_ssh else a.ssh))
        if a.ssh:
            ok, why = install.pi_check(a.ssh)
            print(("정상  " if ok else "확인  ") + why)
            return 0 if ok else 1
        return 0
    if a.cmd == "sync":
        return _sync(a.quiet)
    if a.cmd == "init":
        prj = Project.register(separate=a.separate)
        print(f"프로젝트 {prj.name} (ID {prj.id})")
        print("\n".join(f"- {x}" for x in install.init(prj, a.team, a.vscode, not a.no_mcp, a.pi)))
        print("\n다음: 이 저장소에서 쓰는 도구(Claude Code, Copilot, pi)를 새로 여세요. MCP 서버를 써도 되는지 물으면 확인하고 허락하세요.\n확인 명령을 정해 두면 완료를 코드로 확인합니다. 예: share-info check tests \"python -m pytest -q\"")
        return 0
    prj = Project.open()
    if not prj:
        raise Refused("등록하지 않은 저장소입니다. 이 저장소에서 `share-info init` 을 먼저 실행하세요.")
    desk, c = Desk(prj), a.cmd
    if c == "remove":
        print("\n".join(install.remove(prj)) or "뺄 설정이 없습니다.")
        print(f"기록은 남아 있습니다: {prj.folder}")
    elif c == "doctor":
        got = install.doctor(prj) + guide.look(prj.root)
        print("\n".join(("정상  " if ok else "확인  ") + t for ok, t in got))
        return 0 if all(ok for ok, _ in got[:1]) else 1
    elif c == "status":
        print(brief.full(desk, task_id(a.task)) if a.task else mcp.overview(prj))
    elif c == "start":
        is_id = a.what.strip().upper().startswith("T-") and a.what.strip()[2:].isdigit()
        human = sys.stdin.isatty() and not any(os.environ.get(k) for k in AGENT_ENV)
        if human and not is_id:                          # 사람이 만들면 할 일로만 두고, 사람이 적은 확인은 바로 허락된 것
            tid = desk.create(a.what, a.goal, criteria(a.done, a.check), by="person", after=[task_id(x) for x in a.after], priority=a.priority, area=a.area)
            print(f"작업 번호: T-{tid}\n{brief.line(Desk(prj).view(tid))}")
        else:
            holder = f"pi:{os.environ['PI_SESSION_ID']}" if agent_here(os.environ) == "pi" and os.environ.get("PI_SESSION_ID") else f"shell:{os.environ.get('CLAUDE_CODE_SESSION_ID') or os.getppid()}"
            tool = agent_here(os.environ) or "person"
            print(mcp.start(prj, holder, tool, a.what if is_id else "", "" if is_id else a.what, a.goal, criteria(a.done, a.check), a.after, a.take_over))
    elif c == "criterion":
        human = sys.stdin.isatty() and not any(os.environ.get(k) for k in AGENT_ENV)
        desk.add_criteria(task_id(a.task), criteria(a.done, a.check), "person" if human else "agent")
        print(mcp.verdict(prj, task_id(a.task)))
    elif c == "note":
        got = [(k, t) for k in KINDS if k != "done" for t in getattr(a, k)]
        if not got:
            raise Refused("적을 것이 없습니다. 예: --progress \"한 일\" --next \"남은 일\"")
        tool = agent_here(os.environ)
        for k, t in got:
            desk.note(task_id(a.task), k, t, tool=tool, files=a.file)
        team.go(prj)
        print(brief.line(Desk(prj).view(task_id(a.task)))[2:])
    elif c == "verify":
        tid = task_id(a.task)
        if a.summary and not desk.row(tid)["closed"]:
            desk.note(tid, "progress", a.summary, tool=agent_here(os.environ))
        if not a.quiet:
            desk.note(tid, "done", "") if not desk.row(tid)["closed"] else None
        desk.verify(tid)
        common.prove(prj, tid)
        team.go(prj)
        if not a.quiet:
            print(mcp.verdict(prj, tid))
            return 0 if Desk(prj).view(tid).state == "완료" else 1
    elif c == "history":
        print(brief.history(prj, task_id(a.task) if a.task else None, a.n))
    elif c == "changes":
        print(my.changes(prj, max(1, min(a.n, 200))))
    elif c == "find":
        print("\n".join(f"- {x}" for x in knowledge.find(prj, " ".join(a.words))) or "찾지 못했습니다.")
    elif c == "why":
        print(recall.why(prj, " ".join(a.words), 100 if a.all else max(1, min(a.n, 100)), a.full, a.all))
    elif c == "propose":
        r = knowledge.add(prj, a.text, by="agent", topic=a.topic, files=a.file)
        print(f"K-{r['id']} {knowledge.STATES[r['state']]}")
    elif c == "knowledge":
        rows = prj.all("SELECT * FROM knowledge " + ("" if a.all else "WHERE state IN ('confirmed','proposed') ") + "ORDER BY state, id")
        print("\n".join(f"{knowledge.STATES[r['state']]}  {knowledge.line(prj, r)}" + (f"  (K-{r['replaces']} 를 바꾸자는 제안)" if r["replaces"] and r["state"] == "proposed" else "") for r in rows) or "지식이 없습니다.")
        for r in knowledge.received(prj):
            print("나눠 받음  " + knowledge.line(prj, r, own=False))
    elif c == "decisions":
        print(team.decisions(prj, " ".join(a.words)))
    elif c == "team" and a.do in ("status", "preview"):
        print("\n".join(("정상  " if ok else "확인  ") + t for ok, t in team.status(prj)) if a.do == "status" else team.preview(prj, a.session))
    elif c == "handover" and not a.share:
        print(handover.text(handover.draft(prj, task_id(a.task))))
    elif c == "digest":
        lines, bad = digest.make(prj, task_id(a.task))
        print("[AI 요약] 근거 번호는 `share-info history` 의 줄 순서입니다. 상태 판단에는 쓰지 않습니다.")
        print("\n".join(f"- {x}" for x in lines) or "근거가 확인된 줄이 없습니다.")
        if bad:
            print(f"근거를 확인하지 못해 뺀 줄 {bad}개")
    elif c == "approve" and not a.name:
        for r in prj.all("SELECT * FROM checks ORDER BY state, name"):
            print(f"{ {'approved': '허락함', 'proposed': '기다림', 'rejected': '거절함'}[r['state']]}  {r['name']}: {r['command']}")
    elif c == "guard" and not a.path:
        print("\n".join(prj.config()["guard"]) or "더 정한 것이 없습니다. pytest.ini, Makefile 처럼 알려진 설정 파일과 확인 명령이 바로 부르는 파일은 정하지 않아도 봅니다.")
    else:
        person(f"`share-info {c}`")
        _person(prj, desk, a)
    return 0


def _sync(quiet: bool) -> int:
    """quiet 는 훅이 띄운 것. 막 끝난 도구가 마지막 답과 기록을 다 적을 틈을 준다. 실패는 파일에 남기고 다음에 다시 한다."""
    if not quiet:
        print(team.sync(all_now=True))
        return 0
    time.sleep(2)
    try:
        team.sync()
    except Refused:
        return 1                                             # 까닭은 team status 와 doctor 에 보인다
    except Exception as ex:
        hook.failed(ex)
        return 1
    return 0


def _person(prj: Project, desk: Desk, a: argparse.Namespace) -> None:
    c = a.cmd
    if c == "team":
        if a.do == "send":
            text, notes = common.outgoing(prj, task_id(a.task))
            print(text)
            if yes(f"\n위 글이 팀 서버의 프로젝트 '{team.on(prj)['name']}' 로 갑니다. 웹에서 공개한 것만(옛 서버면 바로) 구성원이 봅니다. 회사 기밀이나 다른 사람의 정보가 없는지 보셨나요?" + team.plain(prj)):      # type: ignore[index]
                print(common.send(prj, task_id(a.task), notes))
                team.go(prj)
            else:
                print("보내지 않았습니다.")
        elif a.do == "clear":
            print(common.waiting_text(prj) or "아직 안 나간 기록이 없습니다.")
            if prj.one("SELECT 1 FROM outbox") and yes("\n위 기록을 서버로 보내지 않고 버립니다. 이 컴퓨터의 작업 기록은 그대로 남습니다."):
                print(f"{common.clear(prj)}개를 버렸습니다.")
        else:
            print(team.turn_on(prj, a.name, a.join, not a.no_auto) if a.do == "on" else team.turn_off(prj))
    elif c == "approve":
        r = prj.one("SELECT * FROM checks WHERE name=?", a.name)
        if not r:
            raise Refused(f"확인 '{a.name}' 이 없습니다.")
        if yes(f"이 명령을 앞으로 묻지 않고 이 컴퓨터에서 돌립니다. 명령이 부르는 시험·빌드 코드는 에이전트가 고친 것일 수 있습니다.\n  {r['command']}\n"):
            checks.decide(prj, a.name, True)
            print("허락했습니다.")
    elif c == "check":
        checks.propose(prj, a.name, a.command, "person", a.timeout)
        print(f"확인 '{a.name}' 을 정했습니다.")
    elif c == "guard":
        here = os.path.relpath(Path.cwd(), prj.root)             # 하위 폴더에서 적어도 저장소 기준으로
        want = [checks.repo_path(os.path.normpath(os.path.join(here, x))) for x in a.path]
        have = prj.config()["guard"]
        for x in want:
            if a.remove and x not in have:
                print(f"목록에 없습니다: {x}")
            elif not a.remove and not any(checks.within(f, x) for f in desk.files or {}):
                print(f"주의: 지금 {x} 에 맞는 파일이 없습니다. 이름을 다시 봐 주세요. 앞으로 생기면 봅니다.")
        have = [x for x in have if x not in want] + ([] if a.remove else list(dict.fromkeys(want)))
        prj.configure(guard=have)
        prj.log("guard", {"paths": want, "remove": a.remove, "by": "person"})
        print("이 파일들이 작업 중에 바뀌면 통과해도 사람이 봅니다:\n" + "\n".join(have) if have else "더 정한 것이 없습니다.")
    elif c == "done":
        desk.person_done(task_id(a.task), a.note)
        print("완료로 정했습니다.")
    elif c == "reopen":
        desk.reopen(task_id(a.task))
        print("다시 열었습니다.")
    elif c == "drop":
        desk.drop(task_id(a.task))
        print("그만둔 작업으로 두었습니다. 기록은 남습니다.")
    elif c == "know":
        r = knowledge.add(prj, a.text, by="person", topic=a.topic, files=a.file)
        print(knowledge.line(prj, r))
    elif c in ("confirm", "reject", "retire"):
        knowledge.decide(prj, knowledge.know_id(a.id), {"confirm": "confirmed", "reject": "rejected", "retire": "retired"}[c])
        print("적었습니다.")
    elif c == "share":
        if not (a.to or a.all):
            raise Refused("--to 프로젝트 또는 --all 을 적어 주세요.")
        print("나눴습니다: " + ", ".join(knowledge.share(prj, knowledge.know_id(a.id), ["*"] if a.all else a.to)))
    elif c == "unshare":
        knowledge.unshare(prj, knowledge.know_id(a.id))
        print("거뒀습니다.")
    elif c == "handover":
        d = team.masked(prj, handover.draft(prj, task_id(a.task)))
        print(handover.text(d, shared=True))
        if yes("\n위 글이 그대로 팀 서버에 올라가 팀원 모두가 봅니다. 회사 기밀이나 다른 사람의 정보가 없는지, [에이전트] 줄이 맞는지 보셨나요?" + team.plain(prj)):
            print(team.hand_over(prj, d))
        else:
            print("올리지 않았습니다.")
    elif c == "export":
        import json
        b = bundle.compose(prj, [task_id(t) for t in a.task])
        print(bundle.preview(b))
        if yes("\n위 내용이 파일에 들어갑니다. 회사 기밀이나 다른 사람의 정보가 없는지 보셨나요?"):
            Path(a.out).write_text(json.dumps(b, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"{a.out} 을 만들었습니다. 보내는 것은 직접 하세요.")
    elif c == "import":
        print(bundle.take(prj, Path(a.file), a.who))
    elif c == "review":
        print(my.review(prj, input))
    elif c == "undo":
        print(my.undo(prj, a.key))
    elif c == "plan":
        text = Path(a.what[1:]).read_text(encoding="utf-8") if a.what.startswith("@") and Path(a.what[1:]).is_file() else a.what
        print(runner.plan(prj, text, a.agent, a.minutes, a.extra))
    elif c == "work":
        if bool(a.task) == a.all:
            raise Refused("작업 번호 하나를 적거나 --all 을 적어 주세요.")
        print(runner.queue(prj, a.agent, a.rounds, a.minutes, a.extra, a.commit, a.limit) if a.all
              else runner.run(prj, task_id(a.task), a.agent, a.rounds, a.minutes, a.extra, a.commit))
