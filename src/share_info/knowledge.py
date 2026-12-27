"""프로젝트별 지식.

- 확정은 사람만 한다. 에이전트가 적은 것은 '제안' 이고, 확정된 주제를 덮어쓰지 못한다.
- 한 주제에는 확정된 글이 하나만 있다. 새로 확정하면 옛 글은 지우지 않고 '물러남' 으로 둔다.
- 가리키는 파일이 바뀌면 지우거나 순위를 낮추지 않고 '다시 확인' 이라고 알린다.
- 다른 프로젝트에는 사람이 '나누기' 로 정한 것만 보인다.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from .redact import clip
from .store import Project, Refused, Space, now, registry, shared
from .work import file_marks, freshness

STATES = {"confirmed": "확정", "proposed": "제안", "rejected": "틀림", "retired": "물러남"}


def know_id(v: object) -> int:
    m = re.fullmatch(r"\s*[kK]?-?(\d{1,9})\s*", str(v))
    if not m:
        raise Refused(f"지식 번호를 읽지 못했습니다: {clip(str(v), 40)}. 예: K-3")
    return int(m.group(1))


def _norm(topic: str) -> str:
    return " ".join(topic.split()).lower()


def add(prj: Project, text: str, by: str, topic: str = "", kind: str = "knowledge", tool: str = "", files: list[str] | None = None, origin: str = "") -> sqlite3.Row:
    """파일 경로 하나만 적으면 그 파일을 '읽을 문서' 로 지정한다. 내용은 복사하지 않아 늘 원본을 읽게 한다."""
    text = text.strip()
    if not text:
        raise Refused("지식 글이 비어 있습니다.")
    source, marks = "", file_marks(prj, files or [])
    if "\n" not in text and len(text) < 300 and (m := file_marks(prj, [text])):
        source = next(iter(m))
        marks, topic, text = m, topic or source, f"작업 전에 `{source}` 를 읽는다"
    topic, text = clip(topic or text.splitlines()[0], 80), clip(text, 3000)
    with prj.tx() as db:
        same = prj.one("SELECT * FROM knowledge WHERE state IN ('confirmed','proposed','rejected') AND lower(topic)=? AND text=?", _norm(topic), text)
        if same and (by != "person" or same["state"] == "confirmed"):
            return same                                      # 되풀이해 적지 않는다. 틀렸다고 한 글도 다시 제안하지 않는다
        old = prj.one("SELECT id FROM knowledge WHERE state='confirmed' AND lower(topic)=?", _norm(topic))
        kid = prj.add("knowledge", t=now(), topic=topic, text=text, kind=kind, source=source, files=json.dumps(marks, ensure_ascii=False),
                      by=by, tool=tool, state="proposed", replaces=old["id"] if old else None, origin=clip(origin, 120))
        if by == "person":
            _confirm(prj, db, kid)
        prj.log("knowledge", {"id": kid, "topic": topic, "by": by})
    return prj.one("SELECT * FROM knowledge WHERE id=?", kid)  # type: ignore[return-value]


def _confirm(prj: Project, db: sqlite3.Connection, kid: int) -> None:
    r = prj.one("SELECT * FROM knowledge WHERE id=?", kid)
    if not r:
        raise Refused(f"K-{kid} 라는 지식이 이 프로젝트에 없습니다.")
    db.execute("UPDATE knowledge SET state='retired', decided=? WHERE state='confirmed' AND lower(topic)=? AND id<>?", (now(), _norm(r["topic"]), kid))
    marks = file_marks(prj, list(json.loads(r["files"])))      # 지금 파일을 보고 맞다고 한 것으로 친다
    db.execute("UPDATE knowledge SET state='confirmed', decided=?, files=? WHERE id=?", (now(), json.dumps(marks, ensure_ascii=False), kid))


def decide(prj: Project, kid: int, state: str) -> None:
    """사람의 판정: confirmed · rejected · retired."""
    with prj.tx() as db:
        if state == "confirmed":
            _confirm(prj, db, kid)
        elif not db.execute("UPDATE knowledge SET state=?, decided=? WHERE id=?", (state, now(), kid)).rowcount:
            raise Refused(f"K-{kid} 라는 지식이 이 프로젝트에 없습니다.")
        prj.log("knowledge", {"id": kid, "state": state, "by": "person"})
    if state != "confirmed":
        unshare(prj, kid)


# ---- 다른 프로젝트와 나누기 (사람만)
def share(prj: Project, kid: int, targets: list[str]) -> list[str]:
    r = prj.one("SELECT * FROM knowledge WHERE id=? AND state='confirmed'", kid)
    if not r:
        raise Refused(f"K-{kid} 는 확정된 지식이 아닙니다. 확정한 것만 나눌 수 있습니다.")
    if r["source"]:
        raise Refused("파일을 가리키는 지식은 다른 프로젝트에서 열 수 없습니다. 내용을 글로 적어 확정한 뒤 나누세요.")
    ids = {d.name: i.get("name", d.name) for d, i in registry()}
    want: list[str] = []
    for t in targets:
        hit = ["*"] if t == "*" else [k for k, n in ids.items() if t in (k, n)]
        if len(hit) != 1:
            raise Refused(f"'{t}' 에 맞는 프로젝트가 {len(hit)}개입니다. `share-info projects` 의 ID 를 적어 주세요.")
        want += hit
    unshare(prj, kid)
    shared().add("knowledge", t=now(), topic=r["topic"], text=r["text"], kind=r["kind"], by="person", state="confirmed",
                 targets=",".join(["", *want, ""]), origin=f"{prj.id}#K-{kid}", files="{}")
    return [ids.get(w, "모든 프로젝트") for w in want]


def unshare(prj: Project, kid: int) -> None:
    if (shared().folder / "store.sqlite").exists():
        shared().db.execute("DELETE FROM knowledge WHERE origin=?", (f"{prj.id}#K-{kid}",))


def received(prj: Project) -> list[sqlite3.Row]:
    sp: Space = shared()
    if not (sp.folder / "store.sqlite").exists():
        return []
    return sp.all("SELECT * FROM knowledge WHERE (instr(targets, ?) OR instr(targets, ',*,')) AND origin NOT LIKE ? ORDER BY id", f",{prj.id},", f"{prj.id}#%")


# ---- 읽기
def confirmed(prj: Project) -> list[sqlite3.Row]:
    return prj.all("SELECT * FROM knowledge WHERE state='confirmed' ORDER BY id")


def line(prj: Project, r: sqlite3.Row, own: bool = True) -> str:
    who = "사람" if r["state"] == "confirmed" else "에이전트 제안, 확인 전"
    warn = freshness(prj, r["files"]) if own else ""
    where = f"K-{r['id']} " if own else ""
    return f"[{who}] {where}{r['topic']}: {r['text']}".replace("\n", "\n  ") + ("" if own else f" (다른 프로젝트 {Path(r['origin'].split('#')[0]).name} 에서 나눠 받음)") + (f" ⚠ {warn}. 쓰기 전에 다시 확인" if warn else "")


def tokens(text: str) -> set[str]:
    """낱말과 한글 두 글자 조각 (형태소 분석기 없이 조사가 붙어도 찾게)."""
    out: set[str] = set()
    for w in re.findall(r"[0-9a-z_]+|[가-힣]+", text.lower()):
        out.add(w)
        if "가" <= w[0] <= "힣":
            out |= {w[i:i + 2] for i in range(len(w) - 1)}
    return out


def find(prj: Project, words: str, n: int = 8) -> list[str]:
    """이 프로젝트의 지식·작업 글과 나눠 받은 지식에서 찾는다. 틀림·물러남은 내지 않는다."""
    q = tokens(words)
    if not q:
        return []
    pool: list[tuple[str, str, str]] = []
    for r in prj.all("SELECT * FROM knowledge WHERE state IN ('confirmed','proposed')"):
        pool.append((r["t"], f"{r['topic']} {r['text']}", line(prj, r)))
    for r in received(prj):
        pool.append((r["t"], f"{r['topic']} {r['text']}", line(prj, r, own=False)))
    for r in prj.all("SELECT n.*, k.title FROM notes n JOIN tasks k ON k.id=n.task ORDER BY n.id DESC LIMIT 2000"):
        pool.append((r["t"], f"{r['title']} {r['text']}", note_line(prj, r, title=r["title"])))
    hits = [(len(q & tokens(body)) / len(q), t, out) for t, body, out in pool]
    return [out for score, _, out in sorted(hits, key=lambda h: h[:2], reverse=True) if score >= 0.5][:n]


def note_line(prj: Project, r: sqlite3.Row, title: str = "", short: bool = False) -> str:
    """short 는 작업과 종류가 이미 제목에 있을 때."""
    from .work import KINDS, tool_ko
    from .store import short_time
    who = "사람" if r["by"] == "person" else f"에이전트 {tool_ko(r['tool'])}"
    warn = freshness(prj, r["files"]) if r["kind"] == "failed" else ""
    where = "" if short else f" T-{r['task']}{' ' + title if title else ''} · {KINDS.get(r['kind'], r['kind'])}:"
    return f"[{who}] {short_time(r['t'])}{where} {r['text']}" + (f" (그 뒤 {warn.split(': ')[-1]} 가 바뀌어 지금은 다를 수 있음)" if warn else "")
