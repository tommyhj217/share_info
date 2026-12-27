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
from .store import Project, Refused
from .work import Desk

AGENTS = {
    "claude": ["claude", "-p", "{prompt}", "--permission-mode", "acceptEdits", "--allowedTools", f"mcp__{SERVER}"],
    "copilot": ["copilot", "-p", "{prompt}", "--allow-tool", "write", "--allow-tool", SERVER],
}


def run(prj: Project, tid: int, agent: str, rounds: int = 3, minutes: int = 30, extra: list[str] | None = None, say: Callable[[str], None] = print) -> str:
    exe = os.environ.get(f"SHARE_INFO_{agent.upper()}") or shutil.which(agent)
    if not exe:
        raise Refused(f"{agent} 명령을 찾지 못했습니다.")
    desk = Desk(prj)
    if not desk.prj.one("SELECT 1 FROM criteria WHERE task=? AND chk IS NOT NULL", tid):
        raise Refused(f"T-{tid} 에 확인 명령이 있는 완료 기준이 없습니다. 언제 멈출지 알 수 없어 시작하지 않습니다. `share-info criterion T-{tid} …` 로 먼저 정하세요.")
    desk.claim(tid, f"work:{os.getpid()}:{time.time_ns()}", {"claude": "claude-code", "copilot": "copilot-cli"}[agent])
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
            Desk(prj).note(tid, "done", "", tool=agent)
            Desk(prj).verify(tid)
        v, text = Desk(prj).view(tid), verdict(prj, tid)
        say(text)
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
        prompt = f"share-info 의 작업 T-{tid} 를 이어서 하세요. 방금 확인이 실패했습니다. 대화에 받은 작업 이력의 마지막 출력을 보고, 시험을 고치거나 지우지 말고 코드를 고치세요."
    return f"멈췄습니다: 정한 {rounds}번을 다 했습니다."
