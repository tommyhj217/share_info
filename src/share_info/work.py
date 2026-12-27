"""작업과 슈퍼바이저.

작업의 상태는 저장하지 않고 볼 때마다 기록에서 계산한다. 에이전트가 '다 했다' 고 적은 것은 주장이고,
'완료' 는 (1) 허락된 확인이 지금 코드에서 모두 통과하고 커밋됐거나 (2) 사람이 확인했을 때만 된다.
알 수 없으면 '모름' 쪽으로 둔다.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from . import checks
from .redact import clip
from .store import Project, Refused, ago, file_hash, now, short_time

TOOL_KO = {"claude-code": "Claude Code", "copilot-cli": "Copilot CLI", "copilot-vscode": "Copilot (VS Code)", "person": "사람"}
ACTIVE_MIN = 30
KINDS = {"progress": "한 일", "next": "남은 일", "failed": "해 봤지만 안 된 것", "decision": "정한 것", "blocked": "막힌 것", "done": "마쳤다고 적음"}
# 사람이 볼 차례. 앞에 있을수록 먼저
ORDER = ["기준 실패", "막힘", "사람 확인 필요", "허락 필요", "확인 필요", "커밋 전", "멈춤", "진행 중", "할 일", "완료", "그만둠"]
OPEN = set(ORDER) - {"완료", "그만둠"}


def tool_ko(t: str | None) -> str:
    return TOOL_KO.get(t or "", t or "도구 모름")


def task_id(v: Any) -> int:
    m = re.fullmatch(r"\s*[tT]?-?(\d{1,9})\s*", str(v))
    if not m:
        raise Refused(f"작업 번호를 읽지 못했습니다: {clip(str(v), 40)}. 예: T-3")
    return int(m.group(1))


@dataclass
class View:
    id: int
    title: str
    goal: str
    state: str
    why: list[str] = field(default_factory=list)          # 상태의 근거
    cautions: list[str] = field(default_factory=list)
    criteria: list[tuple[str, str]] = field(default_factory=list)      # (기준, 지금 상태)
    passed: int = 0
    next: str = ""
    who: str = ""
    active: str = ""
    waits: list[int] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"T-{self.id}"


class Desk:
    """한 번 볼 때 쓰는 계산기. 코드 지문은 한 번만 계산한다."""

    def __init__(self, prj: Project):
        self.prj = prj

    @cached_property
    def files(self) -> dict[str, str] | None:
        return checks.tree(self.prj)

    @cached_property
    def code(self) -> str:
        return checks.digest(self.files)

    @cached_property
    def committed(self) -> str:
        return checks.digest(checks.head_tree(self.prj))

    # ---- 쓰기
    def create(self, title: str, goal: str = "", criteria: list[dict[str, str]] | None = None, by: str = "agent", after: list[int] | None = None, origin: str = "") -> int:
        title = clip(" ".join(title.split()), 120)
        if not title:
            raise Refused("작업 제목이 비어 있습니다.")
        with self.prj.tx():
            same = self.prj.one("SELECT id FROM tasks WHERE title=? AND closed IS NULL AND dropped=0", title)
            if same:
                raise Refused(f"같은 제목의 작업이 이미 있습니다: T-{same['id']}. 이어서 하려면 그 번호로 시작하세요.")
            for a in after or []:
                self.row(a)
            tid = self.prj.add("tasks", title=title, goal=clip(goal, 1500), by=by, created=now(), after=",".join(map(str, after or [])), origin=clip(origin, 120))
            for c in criteria or []:
                self._criterion(tid, c, by)
            self.prj.log("task", {"title": title, "by": by}, task=tid)
        return tid

    def _criterion(self, tid: int, c: dict[str, str], by: str) -> None:
        text, name, command = clip(c.get("text") or "", 300), (c.get("check") or "").strip().lower(), c.get("command") or ""
        if command and not name:
            raise Refused("명령을 적으려면 check 에 짧은 이름도 적으세요. 예: tests")
        if name:
            if command:
                checks.propose(self.prj, name, command, by)
            elif not self.prj.one("SELECT 1 FROM checks WHERE name=?", name):
                raise Refused(f"확인 '{name}' 이 없습니다. command 를 함께 적어 제안하세요.")
        if not (text or name):
            raise Refused("완료 기준에 글이나 확인 이름이 있어야 합니다.")
        if not self.prj.one("SELECT 1 FROM criteria WHERE task=? AND text=? AND COALESCE(chk,'')=?", tid, text or f"확인 '{name}'", name):
            self.prj.add("criteria", task=tid, text=text or f"확인 '{name}'", chk=name or None, by=by)

    def add_criteria(self, tid: int, items: list[dict[str, str]], by: str) -> None:
        with self.prj.tx():
            self.row(tid)
            for c in items:
                self._criterion(tid, c, by)

    def row(self, tid: int) -> sqlite3.Row:
        r = self.prj.one("SELECT * FROM tasks WHERE id=?", tid)
        if not r:
            raise Refused(f"T-{tid} 이라는 작업이 이 프로젝트({self.prj.name})에 없습니다.")
        return r

    def claim(self, tid: int, holder: str, tool: str, take_over: bool = False) -> None:
        """한 작업은 한 번에 한 세션만 잡는다. 앞 세션이 움직이고 있으면 막는다."""
        base = self.files                                   # 잠금 밖에서 먼저 계산
        with self.prj.tx() as db:
            r = self.row(tid)
            if r["dropped"] or r["closed"]:
                raise Refused(f"T-{tid} 는 이미 {'그만둔' if r['dropped'] else '끝난'} 작업입니다. 더 할 일이 있으면 새 작업을 만드세요.")
            mine = holder in (r["holder"], r["session"])
            if not mine and self._live(r) and not take_over:
                raise Refused(f"T-{tid} 는 {tool_ko(r['tool'])} 가 {short_time(self._active(r))} 까지 하고 있었습니다. 같은 파일을 함께 고치지 않게 다른 작업을 고르거나, "
                              "사용자가 넘겨받으라고 한 때만 take_over 를 쓰세요.")
            db.execute("UPDATE tasks SET holder=?, session=CASE WHEN ? THEN session END, tool=?, active=?, claimed_done=NULL, blocked=NULL WHERE id=?",
                       (r["holder"] if mine else holder, mine, tool, now(), tid))
            if r["base_commit"] is None:
                db.execute("UPDATE tasks SET base_commit=?, base_tests=? WHERE id=?", (self.prj.head(), json.dumps(checks.test_files(base)), tid))
            self.prj.log("claim", {"tool": tool, "take_over": bool(take_over and not mine)}, task=tid)

    def link(self, sid: str, tid: int) -> None:
        """훅이 본 진짜 세션 번호를 작업에 잇는다. 이 작업을 시킨 요청부터 이 작업의 이력이 된다."""
        with self.prj.tx() as db:
            db.execute("UPDATE events SET task=? WHERE session=? AND task IS NULL AND n >= "
                       "(SELECT COALESCE(max(n), 9e18) FROM events WHERE session=? AND kind='prompt')", (tid, sid, sid))
            db.execute("UPDATE sessions SET task=? WHERE id=?", (tid, sid))
            db.execute("UPDATE tasks SET session=?, active=? WHERE id=? AND closed IS NULL", (sid, now(), tid))

    def note(self, tid: int, kind: str, text: str, by: str = "agent", holder: str = "", tool: str = "", files: list[str] | None = None) -> None:
        if kind not in KINDS:
            raise Refused(f"kind 는 {', '.join(KINDS)} 중 하나입니다.")
        text = clip(text, 2000)
        if not text and kind != "done":
            raise Refused("적을 글이 비어 있습니다.")
        with self.prj.tx() as db:
            r = self.row(tid)
            if r["closed"] or r["dropped"]:
                raise Refused(f"T-{tid} 는 끝난 작업이라 더 적지 않습니다.")
            self.prj.add("notes", t=now(), task=tid, session=r["session"], tool=tool, by=by, kind=kind, text=text, files=json.dumps(file_marks(self.prj, files or []), ensure_ascii=False))
            # 남은 일이 있거나 막혔다고 적으면 '마쳤다' 는 거둔 것이다
            claimed = now() if kind == "done" else None if kind in ("next", "blocked") else r["claimed_done"]
            db.execute("UPDATE tasks SET active=?, blocked=?, claimed_done=? WHERE id=?", (now(), text if kind == "blocked" else None, claimed, tid))

    def person_done(self, tid: int, note: str = "") -> None:
        """사람이 확인했다. 이때만 기준이 없어도 끝난다."""
        self.row(tid)
        self.prj.db.execute("UPDATE tasks SET closed=?, closed_by='person', closed_note=? WHERE id=?", (now(), clip(note, 300), tid))
        self.prj.log("close", {"by": "person", "note": clip(note, 300), "commit": self.prj.head()}, task=tid)

    def reopen(self, tid: int) -> None:
        self.row(tid)
        self.prj.db.execute("UPDATE tasks SET closed=NULL, closed_by=NULL, closed_note=NULL, claimed_done=NULL, dropped=0 WHERE id=?", (tid,))
        self.prj.log("reopen", {"by": "person"}, task=tid)

    def drop(self, tid: int) -> None:
        self.row(tid)
        self.prj.db.execute("UPDATE tasks SET dropped=1 WHERE id=?", (tid,))
        self.prj.log("drop", {"by": "person"}, task=tid)

    def verify(self, tid: int) -> list[dict[str, Any]]:
        """이 작업의 허락된 확인을 직접 돌린다. 에이전트가 돌렸다고 한 결과는 쓰지 않는다."""
        self.row(tid)
        names = [c["chk"] for c in self.prj.all("SELECT DISTINCT chk FROM criteria WHERE task=? AND chk IS NOT NULL ORDER BY id", tid)]
        ok = [n for n in names if (c := self.prj.one("SELECT state FROM checks WHERE name=?", n)) and c["state"] == "approved"]
        out = [checks.run(self.prj, n) for n in ok]
        for k in ("files", "code", "committed"):
            self.__dict__.pop(k, None)
        return out

    # ---- 읽기
    def _active(self, r: sqlite3.Row) -> str:
        s = self.prj.one("SELECT last, ended FROM sessions WHERE id=?", r["session"]) if r["session"] else None
        return max(filter(None, [r["active"], s["last"] if s else ""]), default="")

    def _live(self, r: sqlite3.Row) -> bool:
        if not r["holder"]:
            return False
        s = self.prj.one("SELECT ended FROM sessions WHERE id=?", r["session"]) if r["session"] else None
        return not (s and s["ended"]) and self._active(r) > ago(minutes=ACTIVE_MIN)

    def criterion(self, c: sqlite3.Row) -> tuple[str, str]:
        """(상태, 사람이 읽을 근거). 상태: pass old fail unknown none approve person."""
        if not c["chk"]:
            return "person", "사람이 봐야 함"
        k = self.prj.one("SELECT * FROM checks WHERE name=?", c["chk"])
        if not k or k["state"] != "approved":
            return "approve", f"`{k['command'] if k else c['chk']}` 를 사람이 허락해야 돌릴 수 있음"
        r = self.prj.one("SELECT * FROM runs WHERE chk=? AND command=? ORDER BY id DESC", c["chk"], k["command"])
        if not r:
            return "none", "아직 돌리지 않음"
        at = f"{short_time(r['t'])}, 커밋 {r['commit_id'] or '없음'}"
        if r["result"] == "unknown":
            return "unknown", f"모름: {r['why']} ({at})"
        if not r["code"] or not self.code:
            return "unknown", f"{'통과' if r['result'] == 'pass' else '실패'}했지만 지금 코드와 같은지 모름 ({at})"
        if r["code"] != self.code:
            return "old", f"{'통과' if r['result'] == 'pass' else '실패'}한 뒤 코드가 바뀜 ({at})"
        if r["result"] == "fail":
            return "fail", f"실패: {r['why']} ({at})"
        return "pass", "통과" + (f", 시험 {r['passed']}개" if r["passed"] is not None else "") + f" ({at})"

    def view(self, tid: int) -> View:
        r = self.row(tid)
        v = View(r["id"], r["title"], r["goal"] or "", "", who=tool_ko(r["tool"]) if r["holder"] else "", active=self._active(r))
        nx = self.prj.one("SELECT text FROM notes WHERE task=? AND kind='next' ORDER BY id DESC", tid)
        v.next = nx["text"] if nx else ""
        crit = self.prj.all("SELECT * FROM criteria WHERE task=? ORDER BY id", tid)
        if r["dropped"]:
            v.state = "그만둠"
            return v
        if r["closed"]:
            v.state = "완료"
            v.why = [f"사람이 확인함 ({short_time(r['closed'])})" + (f": {r['closed_note']}" if r["closed_note"] else "")] if r["closed_by"] == "person" else [r["closed_note"]]
            v.criteria = [(c["text"], "끝날 때 확인함") for c in crit]
            v.passed = len(crit)
            for c in crit:                                   # 끝난 뒤 같은 확인이 실패하면 알린다
                k = self.prj.one("SELECT * FROM runs WHERE chk=? ORDER BY id DESC", c["chk"]) if c["chk"] else None
                if k and k["result"] == "fail" and k["t"] > r["closed"]:
                    v.cautions.append(f"끝난 뒤 '{c['chk']}' 가 실패함 ({short_time(k['t'])}). 이 작업 때문인지는 모름")
            return v
        got = [(c, *self.criterion(c)) for c in crit]
        v.criteria = [(c["text"], why) for c, _, why in got]
        st = [s for _, s, _ in got]
        v.passed = st.count("pass")
        v.waits = [a for a in map(int, filter(None, (r["after"] or "").split(","))) if not self.row(a)["closed"]]
        v.cautions = self._cautions(r, crit)
        claimed = r["claimed_done"]
        machine = [s for s in st if s != "person"]
        if r["blocked"]:
            v.state, v.why = "막힘", [f"[에이전트] {r['blocked']}"]
        elif "fail" in st and (claimed or not self._live(r)):
            v.state, v.why = "기준 실패", [f"[코드] {c['text']}: {w}" for c, s, w in got if s == "fail"]
        elif not claimed:
            if not r["holder"]:
                v.state = "할 일"
                v.why = ["먼저 끝나야 할 작업: " + ", ".join(f"T-{a}" for a in v.waits)] if v.waits else []
            elif self._live(r):
                v.state, v.why = "진행 중", [f"[코드] {v.who}, 마지막 움직임 {short_time(v.active)}"] + [f"[코드] {c['text']}: {w}" for c, s, w in got if s == "fail"]
            else:
                v.state, v.why = "멈춤", [f"[코드] {v.who} 가 {short_time(v.active)} 뒤로 움직임이 없음"]
        elif not crit:
            v.state, v.why = "사람 확인 필요", ["에이전트는 마쳤다고 적었지만 완료 기준이 없어 코드로는 알 수 없음"]
        elif "approve" in st:
            v.state, v.why = "허락 필요", [f"[코드] {c['text']}: {w}" for c, s, w in got if s == "approve"]
        elif any(s != "pass" for s in machine):
            v.state, v.why = "확인 필요", ["에이전트는 마쳤다고 적었지만 근거가 모자람"] + [f"[코드] {c['text']}: {w}" for c, s, w in got if s in ("old", "none", "unknown")]
        elif machine and self.committed != self.code:
            v.state, v.why = "커밋 전", ["[코드] 확인은 통과했지만 커밋하지 않은 변경이 있음"]
        elif "person" in st:
            v.state, v.why = "사람 확인 필요", [f"사람이 봐야 하는 기준: {c['text']}" for c, s, _ in got if s == "person"]
        else:
            who = "" if any(c["by"] == "person" for c in crit) else " (기준은 에이전트가 정함)"
            note = f"[코드] 기준 {len(crit)}개가 커밋 {self.prj.head()} 에서 모두 통과{who}"
            if v.cautions:                                   # 시험을 건드렸으면 저절로 끝내지 않는다
                v.state, v.why = "사람 확인 필요", [note, "다만 아래 주의를 사람이 봐야 함"]
                return v
            self.prj.db.execute("UPDATE tasks SET closed=?, closed_by='code', closed_note=? WHERE id=? AND closed IS NULL", (now(), note, tid))
            self.prj.log("close", {"by": "code", "note": note}, task=tid)
            return self.view(tid)
        return v

    def _cautions(self, r: sqlite3.Row, crit: list[sqlite3.Row]) -> list[str]:
        """통과해도 믿기 전에 볼 것: 기존 시험을 고치거나 지움, 도는 시험 수가 줄어듦."""
        out = []
        base = json.loads(r["base_tests"] or "{}")
        if base and self.files is not None:
            gone = [p for p in base if p not in self.files]
            changed = [p for p in base if p in self.files and self.files[p] != base[p]]
            if gone:
                out.append(f"[코드] 작업을 시작한 뒤 시험 파일 {len(gone)}개가 없어짐: {', '.join(gone[:3])}")
            if changed:
                out.append(f"[코드] 작업을 시작한 뒤 있던 시험 파일 {len(changed)}개가 고쳐짐: {', '.join(changed[:3])}")
        for name in dict.fromkeys(c["chk"] for c in crit if c["chk"]):
            n = [x["passed"] for x in self.prj.all("SELECT passed FROM runs WHERE chk=? AND result='pass' AND passed IS NOT NULL ORDER BY id DESC LIMIT 20", name)]
            if n and n[0] < max(n):
                out.append(f"[코드] '{name}' 에서 통과한 시험 수가 {max(n)}개에서 {n[0]}개로 줄어듦")
        return out

    def views(self, closed: int = 5) -> list[View]:
        """사람이 볼 차례 순. 끝난 것은 최근 몇 개만."""
        live = [self.view(r["id"]) for r in self.prj.all("SELECT id FROM tasks WHERE closed IS NULL AND dropped=0 ORDER BY id")]
        done = [self.view(r["id"]) for r in self.prj.all("SELECT id FROM tasks WHERE closed IS NOT NULL ORDER BY closed DESC LIMIT ?", closed)]
        seen = {v.id: v for v in live + done}
        return sorted(seen.values(), key=lambda v: (ORDER.index(v.state), v.id if v.state in ("할 일", "멈춤") else -v.id))

    def suggest(self, vs: list[View]) -> View | None:
        """다음에 이어서 할 것: 실패한 것 → 근거가 모자란 것 → 멈춘 것 → 시작 안 한 것. 사람을 기다리는 것은 뺀다."""
        for s in ("기준 실패", "확인 필요", "커밋 전", "멈춤", "할 일"):
            for v in vs:
                if v.state == s and not v.waits and not self._live(self.row(v.id)):
                    return v
        return None


def file_marks(prj: Project, files: list[str]) -> dict[str, str]:
    """이 글이 가리키는 파일의 지금 지문. 나중에 파일이 바뀌었는지 보려고 남긴다."""
    root, out = prj.root.resolve(), {}
    for f in files[:20]:
        p = (prj.root / str(f).strip().strip("`\"'").lstrip("@")).resolve()
        if p.is_file() and p.is_relative_to(root):
            out[p.relative_to(root).as_posix()] = file_hash(p)
    return out


def freshness(prj: Project, marks: str | dict[str, str]) -> str:
    """'' = 그대로, 아니면 다시 확인할 이유. 지우지 않고 알리기만 한다."""
    m = json.loads(marks) if isinstance(marks, str) else marks
    gone = [f for f in m if not (prj.root / f).is_file()]
    if gone:
        return f"가리키는 파일이 없음: {', '.join(gone[:3])}"
    changed = [f for f, h in m.items() if file_hash(prj.root / f) != h]
    return f"적은 뒤 파일이 바뀜: {', '.join(changed[:3])}" if changed else ""
