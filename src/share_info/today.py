"""사람을 대신해 정리하기: 모든 프로젝트에서 내가 정할 것만 모으고, 하나씩 묻고, 에이전트가 바꾼 것을 되돌린다.

정하는 것은 사람이다. 여기서는 모으고, 바로 답할 수 있게 근거를 붙이기만 한다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

from . import checks, knowledge
from .redact import clip
from .store import Project, Refused, ago, projects, short_time
from .work import KINDS, Desk, View, task_id, tool_ko

MINE = ("막힘", "사람 확인 필요", "허락 필요", "승인 전", "커밋 전")          # 나만 할 수 있는 것


@dataclass
class Sheet:
    """프로젝트 하나를 '나' 의 눈으로 나눈 것."""
    prj: Project
    mine: list[View] = field(default_factory=list)
    commands: list[tuple[str, str]] = field(default_factory=list)
    facts: int = 0
    ready: list[View] = field(default_factory=list)
    stuck: list[View] = field(default_factory=list)       # 할 일이지만 맡기려면 허락된 확인이 먼저 있어야 하는 것
    waiting: int = 0
    running: list[View] = field(default_factory=list)
    done: list[View] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.mine) + len(self.commands) + bool(self.facts)


def sheet(prj: Project) -> Sheet:
    desk = Desk(prj)
    vs = desk.views(closed=20)
    s = Sheet(prj, mine=[v for v in vs if v.state in MINE], ready=desk.ready(vs))
    s.commands = [(r["name"], r["command"]) for r in prj.all("SELECT name, command FROM checks WHERE state='proposed' ORDER BY name")]
    s.facts = prj.one("SELECT count(*) FROM knowledge WHERE state='proposed'")[0]        # type: ignore[index]
    s.running = [v for v in vs if v.state == "진행 중"]
    rest = [v for v in vs if v.state in ("할 일", "멈춤", "확인 필요", "기준 실패") and v not in s.ready]
    s.waiting, s.stuck = sum(bool(v.waits) for v in rest), [v for v in rest if not v.waits]
    day = ago(days=1)
    s.done = [v for v in vs if v.state == "완료" and (desk.row(v.id)["closed"] or "") > day]
    return s


def _how(v: View) -> str:
    return {"막힘": f"share-info status {v.key}", "사람 확인 필요": f"보고 나서 share-info done {v.key}", "허락 필요": "share-info review (거절한 명령이면 share-info check 로 다시 정하기)", "승인 전": "share-info review",
            "커밋 전": "변경을 보고 커밋"}[v.state]


def today() -> str:
    """등록한 모든 프로젝트. 내가 할 것 → 맡길 수 있는 것 → 지금 하고 있는 것 → 하루 동안 끝난 것."""
    got, gone = projects()
    sheets = [sheet(p) for p in got]
    n = sum(s.count for s in sheets)
    out = [f"내가 정할 것 {n}개" if n else "지금 내가 정할 것은 없습니다."]
    for s in sheets:
        part: list[str] = []
        for v in s.mine:
            part.append(f"  [{v.state}] {v.key} {v.title}\n      {clip(v.why[0], 160) if v.why else ''}\n      → {_how(v)}")
        part += [f"  [허락 필요] 확인 명령 {n}: {clip(c, 120)}\n      → share-info review" for n, c in s.commands]
        if s.facts:
            part.append(f"  [지식 제안] {s.facts}개\n      → share-info review")
        if s.ready:
            part.append(f"  맡길 수 있음 {len(s.ready)}개: " + ", ".join(f"{v.key} {v.title}" for v in s.ready[:5]) + "\n      → share-info work --all --with claude 또는 copilot")
        if s.stuck:
            part.append(f"  확인 명령을 정하면 맡길 수 있음 {len(s.stuck)}개: " + ", ".join(f"{v.key} {v.title}" for v in s.stuck[:5]))
        if s.waiting:
            part.append(f"  앞선 일을 기다림 {s.waiting}개")
        if s.running:
            part.append("  하고 있음: " + ", ".join(f"{v.key} {v.title} ({v.who})" for v in s.running[:5]))
        if s.done:
            part.append(f"  하루 동안 끝남 {len(s.done)}개: " + ", ".join(f"{v.key} {v.title}" for v in s.done[:5]))
        if part:
            out += ["", f"■ {s.prj.name}  ({s.prj.root})", *part]
    return "\n".join(out + [f"\n저장소 폴더를 찾을 수 없음: {', '.join(gone)}"] * bool(gone))


def review(prj: Project, ask: Callable[[str], str], say: Callable[[str], None] = print) -> str:
    """기다리는 것을 하나씩 보여 주고 답을 받는다. 그냥 엔터면 다음에. 답한 것만 바뀐다."""
    did = left = 0

    def one(text: str, yes: Callable[[], object], no: Callable[[], object] | None, q: str) -> None:
        nonlocal did, left
        say("\n" + text)
        a = ask(q).strip().lower()
        fn = yes if a in ("예", "y", "yes") else no if a in ("아니오", "아니요", "n", "no") else None
        if fn is None:
            left += 1
        else:
            fn()
            did += 1

    for r in prj.all("SELECT id FROM tasks WHERE draft=1 AND dropped=0 ORDER BY id"):
        v = Desk(prj).view(r["id"])
        text = [f"[나눈 일] {v.key} {v.title}", f"  목표: {v.goal or '-'}", *(f"  끝나는 기준: {t}" for t, _ in v.criteria), f"  나온 곳: {v.origin or '적히지 않음'}",
                f"  순서: {['', '먼저', '보통', '나중'][v.priority]}" + (f", {', '.join(f'T-{a}' for a in v.waits)} 다음" if v.waits else ""), f"  고칠 범위: {', '.join(v.area) or '정하지 않음'}"]
        one("\n".join(text), lambda t=v.id: Desk(prj).accept(t), lambda t=v.id: Desk(prj).drop(t), "이대로 할까요? (예 / 아니오=그만두기 / 엔터=나중에) ")
    for c in prj.all("SELECT * FROM checks WHERE state='proposed' ORDER BY name"):
        one(f"[확인 명령] {c['name']}: {c['command']}\n  앞으로 묻지 않고 이 컴퓨터에서 돌립니다. 명령이 부르는 시험 코드는 에이전트가 고친 것일 수 있습니다.",
            lambda n=c["name"]: checks.decide(prj, n, True), lambda n=c["name"]: checks.decide(prj, n, False), "허락할까요? (예 / 아니오 / 엔터=나중에) ")
    for k in prj.all("SELECT * FROM knowledge WHERE state='proposed' ORDER BY id"):
        old = prj.one("SELECT id, text FROM knowledge WHERE state='confirmed' AND lower(topic)=lower(?)", k["topic"])
        one(f"[지식 제안] {knowledge.line(prj, k)}" + (f"\n  예라고 하면 지금 확정된 K-{old['id']} 를 대신합니다: {old['text']}" if old else ""),
            lambda i=k["id"]: knowledge.decide(prj, i, "confirmed"), lambda i=k["id"]: knowledge.decide(prj, i, "rejected"), "맞나요? (예 / 아니오=틀림 / 엔터=나중에) ")
    for v in Desk(prj).views(closed=0):
        if v.state == "사람 확인 필요":
            one("\n".join([f"[사람 확인] {v.key} {v.title}", *(f"  {w}" for w in v.why + v.cautions), *(f"  기준 {t}: {w}" for t, w in v.criteria)]),
                lambda t=v.id: Desk(prj).person_done(t, "review 에서 확인"), lambda t=v.id: Desk(prj).note(t, "next", "사람이 보고 완료가 아니라고 함", by="person"),
                "직접 보고 완료로 정할까요? (예 / 아니오=덜 됨 / 엔터=나중에) ")
    return f"\n정한 것 {did}개, 나중으로 둔 것 {left}개." if did or left else "정할 것이 없습니다."


# ---- 바뀐 것 보기와 되돌리기
def changes(prj: Project, n: int = 20) -> str:
    """누가 무엇을 바꿨나. 새것이 위."""
    rows: list[tuple[str, str]] = []
    gone = {r["note"] for r in prj.all("SELECT note FROM undone")}
    for r in prj.all("SELECT * FROM notes ORDER BY id DESC LIMIT ?", n):
        who = "사람" if r["by"] == "person" else tool_ko(r["tool"])
        rows.append((r["t"], f"N-{r['id']}  {who}: T-{r['task']} 에 {KINDS.get(r['kind'], r['kind'])} {clip(r['text'], 120)}" + ("  (거둠)" if r["id"] in gone else "")))
    for r in prj.all("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", n):
        rows.append((r["created"], f"T-{r['id']}  {'사람' if r['by'] == 'person' else '에이전트'}: {'일을 나눠 제안' if r['draft'] else '작업을 만듦'} {r['title']}" + ("  (그만둠)" if r["dropped"] else "")))
        if r["closed"]:
            rows.append((r["closed"], f"T-{r['id']}  {'사람' if r['closed_by'] == 'person' else '코드'}: 완료로 정함 {r['title']}"))
    for r in prj.all("SELECT * FROM knowledge ORDER BY id DESC LIMIT ?", n):
        rows.append((r["t"], f"K-{r['id']}  {'사람' if r['by'] == 'person' else tool_ko(r['tool'])}: 지식 {clip(r['topic'], 80)}  ({knowledge.STATES[r['state']]})"))
    for r in prj.all("SELECT * FROM checks"):
        rows.append((r["t"], f"{r['name']}  {'사람' if r['by'] == 'person' else '에이전트'}: 확인 명령 {clip(r['command'], 100)}  ({ {'approved': '허락함', 'proposed': '기다림', 'rejected': '거절함'}[r['state']]})"))
    top = sorted(rows, key=lambda x: x[0] or "", reverse=True)[:n]
    return "\n".join(f"{short_time(t)}  {x}" for t, x in top) + "\n\n되돌리기: share-info undo <맨 앞 번호>" if top else "바뀐 것이 없습니다."


def undo(prj: Project, key: str) -> str:
    key = key.strip()
    if m := re.fullmatch(r"[nN]-?(\d{1,9})", key):
        return f"N-{m.group(1)} 를 거뒀습니다. 이력에는 남고, 다음 에이전트에게는 주지 않습니다. T-{Desk(prj).undo_note(int(m.group(1)))}"
    if re.fullmatch(r"[kK]-?\d{1,9}", key):
        return knowledge.undo(prj, knowledge.know_id(key))
    if re.fullmatch(r"[tT]-?\d{1,9}", key):
        desk, tid = Desk(prj), task_id(key)
        r = desk.row(tid)
        if r["closed"] or r["dropped"]:
            desk.reopen(tid)
            return f"T-{tid} 를 다시 열었습니다."
        if r["by"] == "person":
            raise Refused(f"T-{tid} 는 직접 만든 작업입니다. 그만두려면 `share-info drop T-{tid}` 를 쓰세요.")
        desk.drop(tid)
        return f"에이전트가 만든 T-{tid} 를 그만둔 작업으로 두었습니다. 고친 코드는 그대로입니다."
    c = prj.one("SELECT state FROM checks WHERE name=?", key.lower())
    if not c:
        raise Refused(f"'{clip(key, 40)}' 을 찾지 못했습니다. `share-info changes` 의 맨 앞 번호를 적으세요.")
    if c["state"] == "proposed":
        raise Refused("아직 허락하지 않은 명령입니다. 되돌릴 것이 없습니다.")
    prj.db.execute("UPDATE checks SET state='proposed' WHERE name=?", (key.lower(),))
    prj.log("check", {"name": key.lower(), "state": "proposed", "by": "person", "undo": True})
    return f"확인 '{key.lower()}' 의 판정을 되돌렸습니다. 다시 허락하기 전에는 돌지 않습니다."
