"""share-info 명령. 사람은 connect 와 init 만 알면 되고, 나머지는 저절로 돈다."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from pathlib import Path

from . import __version__, hook, install, link, mcp, recall
from .store import Project, Refused

AGENT_ENV = ("CLAUDECODE", "COPILOT_CLI", "PI_CODING_AGENT")


def human() -> bool:
    return not any(os.environ.get(k) for k in AGENT_ENV) and sys.stdin.isatty() and sys.stdout.isatty()


def person(what: str) -> None:
    """사람만 하는 일. 에이전트의 셸에는 터미널이 없다. 실수를 막는 장치이고, 마음먹은 우회까지 막지는 못한다."""
    if not human():
        raise Refused(f"{what} 은(는) 사람이 터미널에서 직접 해야 합니다. 에이전트는 사용자에게 부탁하세요.")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="share-info", description="Claude Code·Copilot·pi 와 한 일을 저절로 모아 프로젝트별 위키로 잇습니다.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="명령")

    def add(name: str, text: str) -> argparse.ArgumentParser:
        return sub.add_parser(name, help=text, description=text)
    add("connect", "[처음 한 번] 위키 서버에 연결하기. 토큰은 따로 물어봄").add_argument("url", help="http://서버이름:8080")
    add("guide", "쓰는 법 보기")
    a = add("init", "[저장소마다 한 번] 이 저장소에서 켜기: Claude Code, Copilot, pi 와 서버로 보내기")
    a.add_argument("--name", default="", help="서버에 보일 프로젝트 이름")
    a.add_argument("--local", action="store_true", help="서버로 보내지 않고 이 컴퓨터에만 기록")
    a.add_argument("--no-mcp", action="store_true", help="회사 정책으로 MCP 를 못 쓸 때: 훅만")
    a.add_argument("--separate", action="store_true", help="원격 주소가 같아도 이 폴더를 다른 프로젝트로")
    a.add_argument("--pi", action="store_true", help="pi 가 PATH 에 없어도 pi 를 켜기")
    a.add_argument("--vscode", action="store_true", help=argparse.SUPPRESS)      # 늘 함께 넣는다. pi 확장의 안내가 이 이름을 쓴다
    add("status", "이 저장소에서 잘 기록되고 보내지고 있는지 보기")
    add("doctor", argparse.SUPPRESS)
    add("preview", "서버로 나가는 내용을 그대로 보기")
    add("sync", "지금 보내고 새로 받기 (평소에는 저절로)").add_argument("--quiet", type=int, default=0, help=argparse.SUPPRESS)
    add("find", "남긴 요점에서 찾기").add_argument("words", nargs="+")
    a = add("why", "어떻게 정했었는지 이 컴퓨터의 채팅 원문에서 찾기")
    a.add_argument("words", nargs="+")
    a.add_argument("--all", action="store_true", help="정한 대목이 아닌 것까지 모두")
    a.add_argument("--full", action="store_true", help="줄이지 않고")
    add("on", "이 프로젝트를 서버로 보내기").add_argument("--name", default="", help="서버에 보일 프로젝트 이름")
    add("off", "이 프로젝트를 서버로 보내지 않기 (이 컴퓨터에는 기록함)")
    add("remove", "이 저장소에서 끄기 (기록은 남김)")
    add("disconnect", "서버 연결 끊기. 토큰과 받아 둔 것을 지움")
    a = add("pi", "이 컴퓨터의 pi 확장을 넣거나 새 판으로 바꾸기. PC 에서 pi 를 켜고 SSH 로 서버의 파일을 고친다면 --ssh")
    a.add_argument("--ssh", default="", metavar="사용자@서버:/경로", help="이 폴더에서 여는 pi 는 그 서버의 기록을 쓰게 하기")
    a.add_argument("--no-ssh", action="store_true", help="적어 둔 서버를 지우기")
    add("mcp", "MCP 서버 (도구가 부름)").add_argument("--project")
    add("hook", "훅 (도구가 부름)").add_argument("event", nargs="?", default="")
    return p


def main(argv: list[str] | None = None) -> int:
    a = parser().parse_args(argv)
    if a.cmd == "hook":
        return hook.main(a.event)
    if a.cmd == "mcp":
        return mcp.serve(a.project)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    try:
        return run(a)
    except (Refused, link.Later) as ex:
        print(ex, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def run(a: argparse.Namespace) -> int:
    c = a.cmd
    if c == "guide":
        print(Path(__file__).with_name("GUIDE.md").read_text(encoding="utf-8"))
        return 0
    if c == "connect":
        person("`share-info connect`")
        print(link.connect(a.url, getpass.getpass("토큰 (화면에 보이지 않습니다): ").strip()))
        return 0
    if c == "disconnect":
        person("`share-info disconnect`")
        link.disconnect()
        print("연결을 끊었습니다. 토큰은 웹의 '도구 연결' 에서도 끊어 주세요.")
        return 0
    if c == "pi":
        print("\n".join([install.pi_install(), *install.pi_waiting()]))
        if a.ssh or a.no_ssh:
            print(install.pi_remote(Path.cwd().resolve(), "" if a.no_ssh else a.ssh))
        if a.ssh:
            ok, why = install.pi_check(a.ssh)
            print(("정상  " if ok else "확인  ") + why)
            return 0 if ok else 1
        return 0
    if c == "sync":
        return _sync(a.quiet)
    if c == "init":
        return _init(a)
    prj = Project.open()
    if not prj:
        raise Refused("켜지 않은 저장소입니다. 이 저장소에서 `share-info init` 을 먼저 실행하세요.")
    if c == "remove":
        print("\n".join(install.remove(prj)) or "뺄 설정이 없습니다.")
        print(f"기록은 남아 있습니다: {prj.folder}")
    elif c in ("status", "doctor"):
        got = install.doctor(prj)
        print("\n".join(("정상  " if ok else "확인  ") + t for ok, t in got))
        return 0 if got[0][0] else 1
    elif c == "preview":
        print(link.preview(prj))
    elif c == "find":
        print(recall.found(prj, " ".join(a.words)))
    elif c == "why":
        print(recall.why(prj, " ".join(a.words), 100 if a.all else 8, a.full, a.all))
    else:
        person(f"`share-info {c}`")
        print(link.turn_on(prj, a.name) if c == "on" else link.turn_off(prj))
    return 0


def _init(a: argparse.Namespace) -> int:
    prj = Project.register(separate=a.separate)
    print(f"프로젝트 {prj.name}")
    print("\n".join(f"- {x}" for x in install.init(prj, not a.no_mcp, a.pi)))
    if a.local:
        print("\n" + link.turn_off(prj) if link.on(prj) else "\n이 컴퓨터에만 기록합니다.")
    elif not link.server():
        print("\n서버에 연결하지 않아 이 컴퓨터에만 기록합니다. 위키로 모으려면 `share-info connect 서버주소` 를 한 뒤 `share-info init` 을 다시 실행하세요.")
    elif human():
        print("\n" + link.turn_on(prj, a.name))
    elif not link.on(prj):
        print("\n서버로 보내는 것은 사람이 켭니다. 터미널에서 `share-info on` 을 직접 실행하세요.")
    print("\n다음: 이 저장소에서 쓰는 도구(VS Code, Claude Code, Copilot, pi)를 새로 여세요. 폴더를 믿는지, MCP 서버를 써도 되는지 물으면 확인하고 허락하세요. 한 번 일한 뒤 `share-info status` 로 기록되는지 볼 수 있습니다.\nVS Code 의 채팅은 창을 다시 읽고(Developer: Reload Window) 새 대화를 여세요.\n쓰는 법: `share-info guide`")
    return 0


def _sync(quiet: int) -> int:
    """quiet 는 훅이 띄운 것. 막 끝난 도구가 마지막 답과 기록을 다 적을 틈을 준다. 실패는 파일에 남기고 다음에 다시 한다."""
    if not quiet:
        print(link.sync(all_now=True))
        return 0
    time.sleep(min(quiet, 300))
    try:
        link.sync()
    except Refused:
        return 1                                             # 까닭은 status 에 보인다
    except Exception as ex:
        hook.failed(ex)
        return 1
    return 0
