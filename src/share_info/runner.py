"""이어서 하기: 작업 하나를 에이전트에게 맡기고, 끝날 때마다 직접 확인해서 모자라면 다시 시킨다.

사람이 터미널에서 시작한다. 완료, 사람이 볼 차례, 막힘, 아무 변화 없음, 같은 실패 되풀이, 정한 횟수에서 멈춘다.
권한은 넓히지 않는다. 더 주려면 사람이 `--` 뒤에 그 도구의 옵션을 적는다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Callable

from .install import SERVER
from .mcp import verdict
from .redact import clip
from .store import Project, Refused
from .work import Desk

AGENTS = {
    "claude": ["claude", "-p", "{prompt}", "--permission-mode", "acceptEdits", "--allowedTools", f"mcp__{SERVER}"],
    "copilot": ["copilot", "-p", "{prompt}", "--allow-tool", "write", "--allow-tool", SERVER],
    # pi 는 허락을 묻지 않는다. 다른 두 도구처럼 셸을 빼고, 고치기와 우리 MCP 만 준다
    "pi": ["pi", "-p", "{prompt}", "--tools", "read,edit,write,grep,find,ls,mcp__share_info__*"],
}
# 나누기만 시킬 때: 읽고 제안하는 것까지만
_PLAN = ("work_plan", "work_status", "knowledge_find")
PLANNERS = {
    "claude": ["claude", "-p", "{prompt}", "--allowedTools", " ".join(["Read", "Grep", "Glob", *(f"mcp__{SERVER}__{t}" for t in _PLAN)]), "--disallowedTools", "Edit Write NotebookEdit Bash"],
    "copilot": ["copilot", "-p", "{prompt}", *(x for t in _PLAN for x in ("--allow-tool", f"{SERVER}({t})")), "--deny-tool", "write", "--deny-tool", "shell"],
    "pi": ["pi", "-p", "{prompt}", "--tools", ",".join(["read", "grep", "find", "ls", *(f"mcp__share_info__{t}" for t in _PLAN)])],
}
TOOL = {"claude": "claude-code", "copilot": "copilot-cli", "pi": "pi"}
_GO_ON = ("사람 확인 필요", "막힘", "허락 필요")            # 사람 차례로 넘기고 다음 일을 해도 되는 것


def _exe(agent: str) -> str:
    exe = os.environ.get(f"SHARE_INFO_{agent.upper()}") or shutil.which(agent)
    if not exe:
        raise Refused(f"{agent} 명령을 찾지 못했습니다.")
    return exe


def _on(prj: Project, agent: str) -> None:
    if agent == "pi" and not prj.info.get("pi"):
        raise Refused("이 저장소에서 pi 를 켜지 않아 작업 이력을 받지 못합니다. `share-info init --pi` 를 먼저 실행하세요.")


def dirty(prj: Project) -> bool:
    d = Desk(prj)
    return not d.code or d.code != d.committed


def plan(prj: Project, text: str, agent: str, minutes: int = 30, extra: list[str] | None = None) -> str:
    """요구를 에이전트에게 읽히고 작은 일로 나눠 제안하게 한다. 코드는 고치지 않게 하고, 승인은 사람이 한다."""
    text = clip(text, 6000)
    if not text:
        raise Refused("나눌 요구가 비어 있습니다.")
    _on(prj, agent)
    exe, before = _exe(agent), Desk(prj).code
    last = prj.one("SELECT COALESCE(max(id), 0) FROM tasks")[0]                                 # type: ignore[index]
    prompt = "대화에 받은 '나눌 요구' 를 읽고, 이 저장소의 코드를 살펴본 뒤 작은 일로 나눠 share-info 의 work_plan 으로 제안하세요. 코드는 고치지 마세요. 모르는 것은 목표에 '확인 필요' 라고 적으세요."
    try:                                                     # 요구는 명령 인자가 아니라 훅이 넣는다. 윈도우에서 글자가 명령으로 읽히지 않게
        r = subprocess.run([exe, *(a.replace("{prompt}", prompt) for a in PLANNERS[agent][1:]), *(extra or [])], cwd=prj.root, stdin=subprocess.DEVNULL,
                           timeout=minutes * 60, env={**os.environ, "SHARE_INFO_PLAN": text})
        ended = f" ({agent} 종료 코드 {r.returncode})" if r.returncode else ""
    except subprocess.TimeoutExpired:
        ended = f" ({minutes}분이 지나 멈춤)"
    made = [Desk(prj).view(x["id"]) for x in prj.all("SELECT id FROM tasks WHERE id>? AND draft=1 ORDER BY id", last)]
    out = [f"제안한 일 {len(made)}개{ended}"] + [f"- {v.key} {v.title}" for v in made]
    if Desk(prj).code != before:
        out.append("주의: 나누기만 시켰는데 코드가 바뀌었습니다. git status 로 확인하세요.")
    return "\n".join(out + (["`share-info review` 로 하나씩 보고 승인하세요."] if made else ["다시 시키거나 요구를 더 자세히 적어 주세요."]))


def queue(prj: Project, agent: str, rounds: int = 3, minutes: int = 30, extra: list[str] | None = None, commit: bool = False, limit: int = 10, say: Callable[[str], None] = print) -> str:
    """승인된 일을 차례로 맡긴다. 앞 일의 변경이 남아 있으면 섞이지 않게 멈춘다."""
    if dirty(prj):
        raise Refused("커밋하지 않은 변경이 있습니다. 에이전트가 고친 것과 섞이지 않게 먼저 커밋하거나 치워 주세요.")
    tried: dict[int, str] = {}
    why = f"정한 {limit}개를 다 했습니다"
    while len(tried) < limit:
        nxt = next((v for v in Desk(prj).ready(Desk(prj).views()) if v.id not in tried), None)
        if not nxt:
            why = "맡길 수 있는 일이 더 없습니다"
            break
        say(f"\n=== {nxt.key} {nxt.title}")
        say(run(prj, nxt.id, agent, rounds, minutes, extra, commit, say))
        tried[nxt.id] = v = Desk(prj).view(nxt.id).state
        if dirty(prj):
            why = f"T-{nxt.id} 의 변경이 커밋되지 않고 남았습니다. 보고 커밋하거나 치운 뒤 다시 시작하세요"
            break
        if v != "완료" and v not in _GO_ON:
            why = f"T-{nxt.id} 가 끝나지 않았습니다 ({v})"
            break
    return "\n".join(["", f"멈췄습니다: {why}.", *(f"- T-{t}: {s}" for t, s in tried.items()), "내가 정할 것은 `share-info today` 로 보세요."])


def _commit(prj: Project, tid: int, title: str) -> str:
    """확인을 통과한 변경만, 사람이 --commit 을 켠 때만. 올리기(push)와 합치기는 하지 않는다."""
    if prj.git("add", "-A", ".", timeout=60) is None or prj.git("commit", "-m", f"T-{tid} {title}", timeout=300) is None:
        return "커밋하지 못했습니다. git status 로 이유를 보세요."
    prj.log("commit", {"commit": prj.head()}, task=tid)
    return f"커밋했습니다: {prj.head()} (브랜치 {prj.branch() or '없음'})"


def run(prj: Project, tid: int, agent: str, rounds: int = 3, minutes: int = 30, extra: list[str] | None = None, commit: bool = False, say: Callable[[str], None] = print) -> str:
    _on(prj, agent)
    exe = _exe(agent)
    if commit and dirty(prj):
        raise Refused("커밋하지 않은 변경이 있습니다. --commit 은 에이전트가 고친 것만 담도록 깨끗한 상태에서만 씁니다.")
    desk = Desk(prj)
    if not desk.prj.one("SELECT 1 FROM criteria WHERE task=? AND chk IS NOT NULL", tid):
        raise Refused(f"T-{tid} 에 확인 명령이 있는 완료 기준이 없습니다. 언제 멈출지 알 수 없어 시작하지 않습니다. `share-info criterion T-{tid} …` 로 먼저 정하세요.")
    desk.claim(tid, f"work:{os.getpid()}:{time.time_ns()}", TOOL[agent])
    last_fail, prompt = "", f"share-info 의 작업 T-{tid} 를 이어서 하세요. 대화에 이미 받은 작업 이력을 먼저 읽고, 남은 일을 하세요."
    for i in range(1, rounds + 1):
        code = Desk(prj).code
        say(f"[{i}/{rounds}] {agent} 에게 T-{tid} 를 맡깁니다…")
        args = [exe, *(a.replace("{prompt}", prompt) for a in AGENTS[agent][1:]), *(extra or [])]
        try:
            r = subprocess.run(args, cwd=prj.root, stdin=subprocess.DEVNULL, timeout=minutes * 60, env={**os.environ, "SHARE_INFO_TASK": f"T-{tid}"})
            ended = f"{agent} 가 종료 코드 {r.returncode} 로 끝남" if r.returncode else ""
        except subprocess.TimeoutExpired:
            ended = f"{minutes}분이 지나 멈춤"
        if desk.row(tid)["blocked"]:
            return f"멈췄습니다: 에이전트가 막혔다고 적었습니다.\n{verdict(prj, tid)}"
        changed = Desk(prj).code != code
        if not desk.row(tid)["closed"]:
            Desk(prj).note(tid, "done", "맡긴 실행이 끝나 확인함", tool=TOOL[agent])
            Desk(prj).verify(tid)
        v, text = Desk(prj).view(tid), verdict(prj, tid)
        say(text)
        if v.state == "커밋 전" and commit and not v.cautions:
            say(_commit(prj, tid, v.title))
            v = Desk(prj).view(tid)
        if v.state in ("완료", "사람 확인 필요", "허락 필요", "커밋 전"):
            return f"멈췄습니다: {v.state}."
        if ended and not changed:
            return f"멈췄습니다: {ended}, 바뀐 코드 없음."
        if not changed:
            return "멈췄습니다: 이번에 바뀐 코드가 없습니다."
        fail = "\n".join(x["tail"][-400:] for x in prj.all("SELECT * FROM runs WHERE result<>'pass' AND id IN (SELECT max(id) FROM runs GROUP BY chk)"))
        if fail and fail == last_fail:
            return "멈췄습니다: 고쳤지만 똑같은 실패가 되풀이됩니다. 사람이 봐 주세요."
        last_fail = fail
        # 한 줄로만 쓴다. 윈도우의 .cmd 는 줄이 바뀌면 뒤를 버린다. 실패한 출력은 이력과 함께 들어간다
        prompt = f"share-info 의 작업 T-{tid} 를 이어서 하세요. 방금 확인이 실패했습니다. 대화에 받은 작업 이력의 마지막 출력을 보고, 시험이나 시험 설정을 고치거나 지우지 말고 코드를 고치세요."
    return f"멈췄습니다: 정한 {rounds}번을 다 했습니다."
