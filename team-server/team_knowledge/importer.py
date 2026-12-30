"""있던 마크다운 문서를 한꺼번에 가져오기. 사람이 웹에서 폴더를 고르고, 미리 본 뒤에 올린다.

- 파일 하나가 글 하나의 '제안' 이 된다. 확정은 여느 제안처럼 한 건씩 승인한다.
- 받은 파일은 메모리에서만 다루고, 미리보기로 들고 있는 것도 가린 뒤의 글이다. 원본은 어디에도 저장하지 않는다.
- 본문은 파일에 적힌 그대로다(가린 곳 제외). 가져오지 않은 것은 이유와 함께 모두 보여 준다.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Any

from . import access, knowledge
from .mask import tidy
from .store import Actor, Refused, Store, can_undo, log, name_key, stamp, text_field, undo_in

MOST_FILES, MOST_BYTES, FILE_BYTES = 500, 20 * 1024 * 1024, 1024 * 1024
CLIENT = "문서 가져오기"
GO = {"new": "새 글", "change": "고침"}                          # 올릴 것. 나머지(skip · refuse)는 이유만 보여 준다
_IMAGE = re.compile(r"!\[[^\]\n]{0,300}\]\(|!\[\[|<img\b", re.I)
_LINK = re.compile(r"(?<!!)\[[^\]\n]{0,300}\]\((?!\s*<?(?:https?:|mailto:|#))|(?<!!)\[\[")


@dataclass(frozen=True)
class Item:
    path: str
    action: str                                                # new · change · skip · refuse
    why: str = ""
    topic: str = ""
    summary: str = ""
    body: str = ""
    masked: int = 0
    head: int | None = None                                    # 고칠 글의 지금 판. 올릴 때 그대로인지 다시 본다
    entry: int = 0
    notes: tuple[str, ...] = ()


@dataclass
class Plan:
    member: int
    scope: str
    name: str
    items: list[Item]
    ignored: list[tuple[str, int]]                             # 마크다운이 아닌 것: 종류와 수
    made: float = field(default_factory=time.monotonic)


_plans: dict[str, Plan] = {}
_lock = threading.Lock()


def leftovers(body: str) -> list[str]:
    """글자로는 남지만 여기서 열리지 않는 것."""
    code = re.sub(r"(?ms)^(```|~~~).*?^\1|`[^`\n]*`", "", body)
    images, links = len(_IMAGE.findall(code)), len(_LINK.findall(code))
    return [f"그림 {images}개는 가져오지 않고 적힌 글자만 남음"] * bool(images) + [f"다른 파일로 가는 링크 {links}개는 여기서 열리지 않음"] * bool(links)


def _decode(raw: bytes) -> tuple[str, str]:
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            return raw.decode(enc), ""
    try:
        return raw.decode("utf-8"), ""
    except UnicodeDecodeError:
        return raw.decode("cp949"), "UTF-8 이 아니라 CP949(예전 한글 윈도우)로 읽음. 글자가 깨지지 않았는지 확인 필요"


def _front(text: str) -> tuple[dict[str, str], str]:
    """맨 앞 --- 사이의 '이름: 값' 가운데 한 줄짜리만 읽는다. 본문에서 빼지는 않는다."""
    m = re.match(r"---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", text, re.S)
    if not m:
        return {}, text
    pairs = (x.groups() for x in re.finditer(r"(?m)^(title|description|summary)[ \t]*:[ \t]*(\S.*?)[ \t]*$", m[1], re.I))
    return {k.lower(): v.strip("\"'") for k, v in pairs if v.strip("\"'") not in ("", ">", "|", ">-", "|-")}, text[m.end():]


def _plain(line: str) -> str:
    line = re.sub(r"!\[[^\]]{0,300}\]\([^)]{0,300}\)|<[^>]{1,300}>", "", line)
    line = re.sub(r"\[([^\]]{0,300})\]\([^)]{0,300}\)", r"\1", line)
    return re.sub(r"[*_`]{1,3}(?=\S)|(?<=\S)[*_`]{1,3}", "", re.sub(r"^\s*(?:[-*+>]|\d+[.)])\s+", "", line)).strip()


def _name(front: dict[str, str], rest: str, path: str) -> str:
    code = re.sub(r"(?ms)^(```|~~~).*?^\1", "", rest)
    m = re.search(r"(?m)^#[ \t]+(.*)$|^(\S.*)\n=+[ \t]*$", code)
    head = re.sub(r"(?:^|\s)#+$", "", (m[1] or m[2] or "").rstrip()) if m else ""
    return front.get("title") or _plain(head[:2000]) or PurePosixPath(path).stem


def _summary(front: dict[str, str], rest: str, topic: str) -> str:
    if text := front.get("description") or front.get("summary"):
        return text
    code = re.sub(r"(?m)^\S.*\n(?:=+|-{3,})[ \t]*$", "", re.sub(r"(?ms)^(```|~~~).*?^\1", "", rest))
    for block in re.split(r"\n\s*\n", code):
        lines = [x for x in block.strip().split("\n") if not re.match(r"\s*(?:#|-{3,}\s*$|\|)", x)]
        if text := " ".join(filter(None, map(_plain, lines))):
            return text
    return topic


def _parse(path: str, raw: bytes) -> Item:
    """파일 하나를 가린 글로 바꾼다. 여기서 나가는 것은 모두 가린 뒤의 것이다."""
    show = text_field("경로", path, 1000, one_line=True, empty=True)[0][-200:] or "이름 없는 파일"
    if len(raw) > FILE_BYTES:
        return Item(show, "refuse", f"파일이 너무 큼 (1개에 {FILE_BYTES // 1024 // 1024}MB 까지)")
    try:
        text, note = _decode(raw)
    except UnicodeDecodeError:
        return Item(show, "refuse", "글자를 읽을 수 없음 (UTF-8, UTF-16, CP949 가 아님)")
    text = tidy(text)
    if not text.strip():
        return Item(show, "skip", "빈 파일")
    if len(text.strip()) > knowledge.BODY:
        return Item(show, "refuse", f"너무 김: {len(text.strip()):,}자 ({knowledge.BODY:,}자까지). 나눠서 다시 가져오세요")
    front, rest = _front(text)
    title = _name(front, rest, path)
    if len(" ".join(title.split())) > knowledge.TOPIC:
        return Item(show, "refuse", f"제목이 너무 김 ({knowledge.TOPIC}자까지)")
    notes = [note] * bool(note)
    try:
        topic, a = text_field("주제", title, knowledge.TOPIC, one_line=True)
        body, b = text_field("본문", text, knowledge.BODY)
        line = " ".join(_summary(front, rest, topic).split())
        line, c = text_field("요약", line[:2000], 2500, one_line=True, empty=True)
        line = line or topic
        if len(line) > knowledge.SUMMARY:
            line = line[:knowledge.SUMMARY - 1].rstrip() + "…"
    except Refused as e:
        return Item(show, "refuse", str(e))
    if b:
        notes.append(f"비밀값·개인정보로 보이는 {b}곳을 가림")
    return Item(show, "new", topic=topic, summary=line, body=body, masked=max(b, a + c), notes=(*notes, *leftovers(body)))


def _place(db: sqlite3.Connection, space: int | None, it: Item) -> Item:
    """지금 저장된 것과 견줘 새 글인지, 고침인지, 건너뛸 것인지 정한다."""
    e = knowledge.find(db, space, it.topic) if space else None
    if not e:
        return replace(it, action="new", why="", head=None, entry=0)
    at = replace(it, entry=e["id"], head=e["proposed"] or e["confirmed"])
    last = db.execute("SELECT * FROM revisions WHERE entry=? ORDER BY n DESC LIMIT 1", (e["id"],)).fetchone()
    now = db.execute("SELECT * FROM revisions WHERE entry=? AND n=?", (e["id"], at.head)).fetchone() if at.head else None
    if now and now["body"] == it.body:
        return replace(at, action="skip", why="같은 내용이 이미 확인을 기다림" if e["proposed"] else "같은 내용이 이미 확정돼 있음")
    if e["proposed"]:
        return replace(at, action="skip", why="같은 주제의 다른 제안이 확인을 기다림. 그것을 먼저 승인하거나 거절한 뒤 다시 가져오세요")
    if not at.head:
        act = db.execute("SELECT action FROM changes WHERE kind='entry' AND target=? AND after LIKE '%proposed%' ORDER BY seq DESC LIMIT 1", (e["id"],)).fetchone()
        if last and last["body"] == it.body and act["action"] == "reject":
            return replace(at, action="skip", why="같은 내용을 전에 거절함")
        return replace(at, action="new", why="")
    return replace(at, action="change", why="확정된 글과 달라 고침 제안으로 올림. 승인 전에는 그대로")


def preview(store: Store, who: Actor, scope: str, name: str, files: Iterable[tuple[str, bytes]]) -> tuple[str, Plan]:
    """무엇이 생기고, 바뀌고, 빠지는지 보여 준다. 아무것도 저장하지 않는다."""
    if not who.person or who.member is None:
        raise Refused("문서 가져오기는 사람이 웹 화면에서만 할 수 있습니다.")
    items: list[Item] = []
    ignored: Counter[str] = Counter()
    for path, raw in files:
        path = path.replace("\\", "/").lstrip("/")
        p = PurePosixPath(path)
        if any(x.startswith(".") for x in p.parts):
            ignored["숨은 폴더나 파일(.git 등)"] += 1
        elif p.suffix.lower() in (".md", ".markdown"):
            items.append(_parse(path, raw))
        elif path:
            ignored[p.suffix.lower()[:12] or "확장자 없음"] += 1
    if not items and not ignored:
        raise Refused("고른 파일이 없습니다. 폴더나 파일을 골라 주세요.")
    seen = Counter(name_key(i.topic) for i in items if i.action == "new")
    items = [replace(i, action="refuse", why="이번에 고른 파일 가운데 제목이 같은 것이 또 있음. 한 주제에 글 하나라서, 제목을 다르게 하거나 하나로 합쳐 주세요")
             if i.action == "new" and seen[name_key(i.topic)] > 1 else i for i in items]
    with store.read() as db:
        space = knowledge.space_id(db, who, scope, name, make=False)
        access.need(db, who, space, new=True)
        items = [_place(db, space, i) if i.action == "new" else i for i in items]
    plan = Plan(who.member, scope, name, sorted(items, key=lambda i: (list(("change", "new", "refuse", "skip")).index(i.action), i.path)), sorted(ignored.items()))
    key = secrets.token_urlsafe(16)
    with _lock:
        for k in [k for k, v in _plans.items() if time.monotonic() - v.made > 1800 or v.member == who.member]:
            del _plans[k]                                      # 한 사람이 하나씩, 30분까지만 들고 있는다
        _plans[key] = plan
    return key, plan


def apply(store: Store, who: Actor, key: str, picked: set[int]) -> int:
    """미리 본 것 가운데 고른 것을 한 번에 올린다. 그새 하나라도 달라졌으면 아무것도 올리지 않는다."""
    with _lock:
        plan = _plans.get(key)
    if not who.person or not plan or plan.member != who.member or time.monotonic() - plan.made > 1800:
        raise Refused("미리보기가 끝났습니다. 파일을 다시 골라 주세요.")
    todo = [i for n, i in enumerate(plan.items) if n in picked and i.action in GO]
    if not todo:
        raise Refused("올릴 글을 하나 이상 골라 주세요.")
    me = replace(who, client=CLIENT)
    with store.write() as db:
        space = knowledge.space_id(db, who, plan.scope, plan.name, make=True)
        assert space
        access.need(db, who, space, new=True)
        for i in todo:
            now = _place(db, space, i)
            if (now.action, now.head) != (i.action, i.head):
                raise Refused(f"미리 본 뒤에 '{i.topic}' 주제가 바뀌어 아무것도 올리지 않았습니다. 파일을 다시 골라 미리보기를 새로 해 주세요.")
        where = db.execute("SELECT * FROM spaces WHERE id=?", (space,)).fetchone()
        batch = db.execute("INSERT INTO imports(member,created,place,space) VALUES(?,?,?,?)", (who.member, stamp(), knowledge.place(where["kind"], where["name"]), space)).lastrowid
        assert batch
        for i in todo:
            e = knowledge.find(db, space, i.topic) or knowledge.create(db, space, i.topic)
            source = text_field("근거", f"가져온 파일: {i.path}", 300, one_line=True)[0]
            knowledge.add_revision(db, me, e, i.summary, i.body, "", source, i.masked, batch=batch)
        log(db, me, "import", "import", batch, note=f"{len(todo)}건")
    with _lock:
        _plans.pop(key, None)
    return batch


def past(store: Store, who: Actor) -> list[dict[str, Any]]:
    with store.read() as db:
        return [dict(r) for r in db.execute(
            "SELECT i.*, m.name AS who, count(r.entry) AS total, coalesce(sum(r.n=e.proposed),0) AS waiting, coalesce(sum(r.n=e.confirmed),0) AS confirmed FROM imports i "
            f"JOIN members m ON m.id=i.member LEFT JOIN revisions r ON r.import=i.id LEFT JOIN entries e ON e.id=r.entry WHERE {access.row(who, 'i', 'i.member')} GROUP BY i.id ORDER BY i.id DESC LIMIT 50")]


def _changes(db: sqlite3.Connection, batch: int) -> list[sqlite3.Row]:
    return db.execute("SELECT c.* FROM changes c JOIN revisions r ON r.entry=c.target AND json_extract(c.after,'$.proposed')=r.n "
                      "WHERE c.kind='entry' AND c.action='propose' AND r.import=? ORDER BY c.seq DESC", (batch,)).fetchall()


def one(store: Store, who: Actor, batch: int) -> dict[str, Any]:
    with store.read() as db:
        r = db.execute("SELECT i.*, m.name AS who FROM imports i JOIN members m ON m.id=i.member WHERE i.id=? AND " + access.row(who, "i", "i.member"), (batch,)).fetchone()
        if not r:
            raise Refused("그런 가져오기가 없습니다.")
        rows = [dict(x) for x in db.execute("SELECT e.id, e.topic, e.confirmed, e.proposed, r.n, r.source, r.summary FROM revisions r JOIN entries e ON e.id=r.entry WHERE r.import=? ORDER BY e.id", (batch,))]
        return {**dict(r), "rows": rows, "undoable": sum(can_undo(db, c) for c in _changes(db, batch))}


def undo(store: Store, who: Actor, batch: int) -> tuple[int, int]:
    """가져온 것을 한 번에 되돌린다. 이미 승인했거나 거절했거나 그 뒤에 고친 글은 건드리지 않고 수만 알린다."""
    if not who.person:
        raise Refused("되돌리기는 사람이 웹 화면에서만 할 수 있습니다.")
    with store.write() as db:
        i = db.execute("SELECT space FROM imports i WHERE i.id=? AND " + access.row(who, "i", "i.member"), (batch,)).fetchone()
        if not i:
            raise Refused("그런 가져오기가 없습니다.")
        access.need(db, who, i["space"])
        rows = _changes(db, batch)
        ready = [c for c in rows if can_undo(db, c)]
        if not ready:
            raise Refused("되돌릴 것이 없습니다. 이미 처리했거나 그 뒤에 바뀐 글은 글마다 되돌려 주세요.")
        for c in ready:
            undo_in(db, who, c)
        return len(ready), len(rows) - len(ready)
