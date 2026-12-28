"""SQLite 저장소와 변경 기록.

- 지식 글의 판(revisions)과 변경 기록(changes)은 더하기만 한다. 고치거나 지우는 SQL 은 트리거가 막는다.
- 모든 쓰기는 `write()` 안에서 한다. BEGIN IMMEDIATE 라 한 번에 하나씩만 들어온다.
- 되돌리기는 변경 전 상태를 다시 적는 새 변경이다. 기록은 지워지지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .mask import clean

VERSION = 1
SCHEMA = """
CREATE TABLE members(id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, password TEXT, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
CREATE TABLE invites(hash TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, expires TEXT NOT NULL);
CREATE TABLE sessions(hash TEXT PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, csrf TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE tokens(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, label TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
  created TEXT NOT NULL, expires TEXT NOT NULL, last_used TEXT, revoked TEXT);
CREATE TABLE spaces(id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('common','field','project')), name TEXT NOT NULL, name_key TEXT NOT NULL, UNIQUE(kind, name_key));
CREATE TABLE entries(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, topic TEXT NOT NULL, topic_key TEXT NOT NULL,
  confirmed INTEGER, proposed INTEGER, UNIQUE(space, topic_key));
CREATE TABLE revisions(entry INTEGER NOT NULL REFERENCES entries, n INTEGER NOT NULL, base INTEGER, summary TEXT NOT NULL, body TEXT NOT NULL, tags TEXT NOT NULL,
  source TEXT NOT NULL, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, search TEXT NOT NULL,
  PRIMARY KEY(entry, n));
CREATE TABLE handovers(id INTEGER PRIMARY KEY, project TEXT NOT NULL, summary TEXT NOT NULL, goal TEXT NOT NULL, done TEXT NOT NULL, failed TEXT NOT NULL,
  decided TEXT NOT NULL, remaining TEXT NOT NULL, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','claimed','withdrawn')), claimed_by INTEGER REFERENCES members, claimed_client TEXT, claimed_at TEXT,
  CHECK((status='claimed') = (claimed_by IS NOT NULL)));
CREATE TABLE changes(seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, member INTEGER REFERENCES members, via TEXT NOT NULL CHECK(via IN ('mcp','web','server')),
  client TEXT NOT NULL, action TEXT NOT NULL, kind TEXT NOT NULL, target INTEGER NOT NULL, before TEXT, after TEXT, note TEXT NOT NULL, undo_of INTEGER REFERENCES changes);
CREATE INDEX changes_target ON changes(kind, target);
"""
TRIGGERS = {
    "revisions_keep": "CREATE TRIGGER revisions_keep BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "revisions_stay": "CREATE TRIGGER revisions_stay BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "changes_keep": "CREATE TRIGGER changes_keep BEFORE UPDATE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "changes_stay": "CREATE TRIGGER changes_stay BEFORE DELETE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "handovers_text": "CREATE TRIGGER handovers_text BEFORE UPDATE OF project, summary, goal, done, failed, decided, remaining, member, created ON handovers "
                      "BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "handovers_stay": "CREATE TRIGGER handovers_stay BEFORE DELETE ON handovers BEGIN SELECT RAISE(ABORT, 'append only'); END",
}
STATE = {"entry": ("entries", ("confirmed", "proposed")), "handover": ("handovers", ("status", "claimed_by", "claimed_client", "claimed_at"))}


class Refused(Exception):
    """부른 쪽에 그대로 보여 줄 거절 이유. 받은 글을 되풀이해 넣지 않는다."""


@dataclass(frozen=True)
class Actor:
    member: int | None       # None 은 서버에서 직접 명령을 친 관리자
    via: str                 # mcp · web · server
    client: str = ""         # 토큰 이름. 웹이면 빈 글


def stamp(t: datetime | None = None) -> str:
    return (t or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")


def later(**kw: float) -> str:
    return stamp(datetime.now(UTC) + timedelta(**kw))


def name_key(s: str) -> str:
    """같은 이름인지 견주는 꼴. 띄어쓰기와 대소문자 차이는 같은 것으로 본다."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).casefold())


def text_field(label: str, value: str, most: int, one_line: bool = False, empty: bool = False) -> tuple[str, int]:
    """저장할 글 하나를 가리고 길이를 본다. 넘치면 자르지 않고 거절한다."""
    if len(value) > most * 3 + 1000:
        raise Refused(f"{label} 이(가) 너무 깁니다. {most}자까지 됩니다.")
    out, hits = clean(value)
    out = " ".join(out.split()) if one_line else out.strip()
    if one_line:
        out, more = clean(out)                                 # 줄을 이으면서 새로 드러난 값
        hits += more
    if not out and not empty:
        raise Refused(f"{label} 이(가) 비어 있습니다.")
    if len(out) > most:
        raise Refused(f"{label} 이(가) 너무 깁니다. {len(out)}자인데 {most}자까지 됩니다.")
    return out, hits


class Store:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = folder / "team.sqlite"
        if not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        with self.write() as db:
            v = db.execute("PRAGMA user_version").fetchone()[0]
            if v == 0:
                for sql in SCHEMA.split(";\n"):
                    if sql.strip():
                        db.execute(sql)
                for sql in TRIGGERS.values():
                    db.execute(sql)
                db.execute(f"PRAGMA user_version={VERSION}")
            elif v != VERSION:
                raise SystemExit(f"저장 파일의 판({v})이 이 프로그램({VERSION})과 다릅니다. 맞는 판의 프로그램을 쓰세요.")

    def open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        return db

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        db = self.open()
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        db = self.open()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()                                         # 중간에 멈추면 COMMIT 전이라 저절로 없던 일이 된다


# ---- 변경 기록과 되돌리기
def log(db: sqlite3.Connection, who: Actor, action: str, kind: str, target: int, before: dict[str, Any] | None = None, after: dict[str, Any] | None = None,
        note: str = "", undo_of: int | None = None) -> int:
    def dump(d: dict[str, Any] | None) -> str | None:
        return None if d is None else json.dumps(d, ensure_ascii=False, sort_keys=True)
    cur = db.execute("INSERT INTO changes(ts,member,via,client,action,kind,target,before,after,note,undo_of) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (stamp(), who.member, who.via, who.client, action, kind, target, dump(before), dump(after), note, undo_of))
    assert cur.lastrowid
    return cur.lastrowid


def state_of(db: sqlite3.Connection, kind: str, target: int) -> dict[str, Any]:
    table, cols = STATE[kind]
    return dict(db.execute(f"SELECT {','.join(cols)} FROM {table} WHERE id=?", (target,)).fetchone())


def move(db: sqlite3.Connection, who: Actor, action: str, kind: str, target: int, to: dict[str, Any], note: str = "", undo_of: int | None = None,
         before: dict[str, Any] | None = None) -> int:
    """상태를 바꾸고 바꾸기 전과 뒤를 남긴다."""
    table, cols = STATE[kind]
    old = before or state_of(db, kind, target)
    new = {**old, **to}
    db.execute(f"UPDATE {table} SET {','.join(c + '=?' for c in cols)} WHERE id=?", (*(new[c] for c in cols), target))
    return log(db, who, action, kind, target, old, new, note, undo_of)


def can_undo(db: sqlite3.Connection, c: sqlite3.Row) -> bool:
    return c["after"] is not None and state_of(db, c["kind"], c["target"]) == json.loads(c["after"])


def undo(store: Store, who: Actor, seq: int) -> int:
    """변경 하나를 되돌린다. 그 뒤에 또 바뀌었으면 나중 것부터 되돌리게 한다."""
    if who.via != "web" or who.member is None:
        raise Refused("되돌리기는 사람이 웹 화면에서만 할 수 있습니다.")
    with store.write() as db:
        c = db.execute("SELECT * FROM changes WHERE seq=?", (seq,)).fetchone()
        if not c:
            raise Refused(f"변경 {seq}번이 없습니다.")
        if c["after"] is None:
            raise Refused("사람과 토큰에 관한 기록은 여기서 되돌리지 않습니다. 새로 만들거나 서버에서 다시 켜세요.")
        if not can_undo(db, c):
            last = db.execute("SELECT max(seq) FROM changes WHERE kind=? AND target=? AND after IS NOT NULL", (c["kind"], c["target"])).fetchone()[0]
            raise Refused(f"그 뒤에 또 바뀌었거나 이미 되돌린 변경입니다. 가장 나중 변경은 {last}번입니다.")
        return move(db, who, "undo", c["kind"], c["target"], json.loads(c["before"]), undo_of=seq)


def changes(store: Store, kind: str = "", target: int = 0, before: int = 0, limit: int = 50) -> list[dict[str, Any]]:
    with store.read() as db:
        rows = db.execute(
            "SELECT c.*, m.name AS who, u.seq AS undone FROM changes c LEFT JOIN members m ON m.id=c.member LEFT JOIN changes u ON u.undo_of=c.seq "
            "WHERE (?='' OR c.kind=? AND c.target=?) AND (?=0 OR c.seq<?) GROUP BY c.seq ORDER BY c.seq DESC LIMIT ?",
            (kind, kind, target, before, before, limit)).fetchall()
        return [{**dict(r), "can_undo": can_undo(db, r)} for r in rows]
