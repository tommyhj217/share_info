"""SQLite 저장소. 파일 하나(history.sqlite)에 사람, 프로젝트, 이력(세션), 거기서 나온 항목을 둔다.

- 모든 쓰기는 `write()` 안에서 한다. BEGIN IMMEDIATE 라 한 번에 하나씩만 들어온다.
- 무엇을 했는지는 changes 에 더하기만 한다. 글은 적지 않고 번호만 적는다.
- 저장하는 글은 모두 `line` 을 거쳐 비밀값과 개인정보를 가린다.
"""
from __future__ import annotations

import contextlib
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .mask import clean

VERSION = 1
SCHEMA = """
CREATE TABLE people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, password TEXT, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL);
CREATE TABLE invites(hash TEXT PRIMARY KEY, person INTEGER NOT NULL REFERENCES people, expires TEXT NOT NULL);
CREATE TABLE logins(hash TEXT PRIMARY KEY, person INTEGER NOT NULL REFERENCES people, csrf TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE tokens(id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES people, label TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, created TEXT NOT NULL, expires TEXT NOT NULL, last_used TEXT, revoked TEXT);
CREATE TABLE projects(id INTEGER PRIMARY KEY, key TEXT NOT NULL, name TEXT NOT NULL, owner INTEGER NOT NULL REFERENCES people, created TEXT NOT NULL);
CREATE INDEX projects_key ON projects(key);
CREATE TABLE members(project INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES people, auto INTEGER NOT NULL DEFAULT 0, looked TEXT NOT NULL DEFAULT '', PRIMARY KEY(project, person));
CREATE TABLE sessions(id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES people, key TEXT NOT NULL, tool TEXT NOT NULL,
  title TEXT NOT NULL, started TEXT NOT NULL, ended TEXT NOT NULL, commits TEXT NOT NULL, files TEXT NOT NULL, checks TEXT NOT NULL,
  shared TEXT NOT NULL DEFAULT '', wide INTEGER NOT NULL DEFAULT 0, gone TEXT NOT NULL DEFAULT '', stored TEXT NOT NULL, UNIQUE(project, person, key));
CREATE INDEX sessions_when ON sessions(project, ended);
CREATE TABLE items(id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES people, session INTEGER NOT NULL REFERENCES sessions ON DELETE CASCADE, key TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('done','decision','failed','fact','next','blocked')), topic TEXT NOT NULL, text TEXT NOT NULL, why TEXT NOT NULL, files TEXT NOT NULL,
  said INTEGER NOT NULL, why_said INTEGER NOT NULL, tool TEXT NOT NULL, at TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT '' CHECK(state IN ('','ok','no','end')), replaced INTEGER REFERENCES items ON DELETE SET NULL, edited TEXT NOT NULL DEFAULT '',
  shared TEXT NOT NULL DEFAULT '', wide INTEGER NOT NULL DEFAULT 0, gone TEXT NOT NULL DEFAULT '', UNIQUE(session, key));
CREATE INDEX items_wide ON items(wide) WHERE wide=1;
CREATE INDEX items_when ON items(project, at);
CREATE TABLE past(id INTEGER PRIMARY KEY, item INTEGER NOT NULL REFERENCES items ON DELETE CASCADE, text TEXT NOT NULL, why TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE wikis(project INTEGER NOT NULL REFERENCES projects ON DELETE CASCADE, person INTEGER NOT NULL REFERENCES people, hash TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', sources TEXT NOT NULL DEFAULT '{}', built TEXT NOT NULL DEFAULT '',
  failed TEXT NOT NULL DEFAULT '', stuck INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0, due TEXT NOT NULL DEFAULT '', problem TEXT NOT NULL DEFAULT '', PRIMARY KEY(project, person));
CREATE TABLE ai_calls(id INTEGER PRIMARY KEY, at TEXT NOT NULL, project INTEGER, deployment TEXT NOT NULL, outcome TEXT NOT NULL, input INTEGER NOT NULL, output INTEGER NOT NULL, guessed INTEGER NOT NULL, secs REAL NOT NULL);
CREATE TABLE changes(id INTEGER PRIMARY KEY, at TEXT NOT NULL, person INTEGER, what TEXT NOT NULL, ref TEXT NOT NULL);
CREATE TRIGGER changes_keep BEFORE UPDATE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER changes_stay BEFORE DELETE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END;
"""


class Refused(Exception):
    """부른 쪽에 그대로 보여 줄 거절 이유. 받은 글을 되풀이해 넣지 않는다."""


def stamp(t: datetime | None = None) -> str:
    return (t or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="milliseconds")


def later(**kw: float) -> str:
    return stamp(datetime.now(UTC) + timedelta(**kw))


def name_key(s: str) -> str:
    """같은 이름인지 견주는 꼴. 띄어쓰기와 대소문자 차이는 같은 것으로 본다."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).casefold())


def line(label: str, value: str, most: int, empty: bool = False) -> str:
    """저장할 한 줄. 가리고, 빈칸을 고르고, 길이를 본다. 넘치면 자르지 않고 거절한다."""
    if len(value) > most * 3 + 1000:
        raise Refused(f"{label} 이(가) 너무 깁니다. {most}자까지 됩니다.")
    out = clean(" ".join(clean(value)[0].split()))[0]          # 줄을 이으면서 새로 드러난 값까지
    if not out and not empty:
        raise Refused(f"{label} 이(가) 비어 있습니다.")
    if len(out) > most:
        raise Refused(f"{label} 이(가) 너무 깁니다. {most}자까지 됩니다.")
    return out


def log(db: sqlite3.Connection, person: int | None, what: str, ref: str) -> None:
    db.execute("INSERT INTO changes(at,person,what,ref) VALUES(?,?,?,?)", (stamp(), person, what, ref))


class Store:
    def __init__(self, folder: Path, backups: Path | None = None) -> None:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path, self.backups = folder / "history.sqlite", backups or folder / "backups"
        self.path.touch(0o600)
        db = self.open()
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            v = db.execute("PRAGMA user_version").fetchone()[0]
            if v > VERSION:
                raise SystemExit(f"저장 파일이 더 새로운 판의 것입니다 (형식 {v}). 서버를 새 판으로 올려 주세요.")
            if v == 0:
                for sql in re.findall(r"CREATE TRIGGER.*?END;|CREATE .*?;", SCHEMA, re.S):
                    db.execute(sql)
                db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("COMMIT")
        finally:
            db.close()

    def open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        return db

    @contextlib.contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        db = self.open()
        try:
            db.execute("BEGIN")
            yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        db = self.open()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()                                         # COMMIT 전에 닫히면 모두 물린다
