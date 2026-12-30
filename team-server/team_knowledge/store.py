"""SQLite 저장소와 변경 기록.

- 지식 글의 판(revisions)과 변경 기록(changes)은 더하기만 한다. 고치거나 지우는 SQL 은 트리거가 막는다.
- 모든 쓰기는 `write()` 안에서 한다. BEGIN IMMEDIATE 라 한 번에 하나씩만 들어온다.
- 되돌리기는 변경 전 상태를 다시 적는 새 변경이다. 기록은 지워지지 않는다.
- 인계의 글은 고칠 수 없고, 본인이 지우면 한꺼번에 비워진다. 번호와 '지웠다' 는 기록은 남는다.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import unicodedata
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .mask import clean

VERSION = 13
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
# 판을 올릴 때 하는 일. 새 파일도 1판에서 시작해 같은 길을 지나므로 새로 깐 곳과 올린 곳의 모양이 같다.
UPGRADES = {2: """
ALTER TABLE entries ADD COLUMN sensitive INTEGER NOT NULL DEFAULT 0;
ALTER TABLE entries ADD COLUMN behind INTEGER REFERENCES entries;
ALTER TABLE handovers ADD COLUMN sensitive INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tokens ADD COLUMN scope TEXT NOT NULL DEFAULT 'write' CHECK(scope IN ('read','write'));
CREATE TABLE imports(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, place TEXT NOT NULL);
ALTER TABLE revisions ADD COLUMN import INTEGER REFERENCES imports;
""", 3: """
ALTER TABLE spaces ADD COLUMN field INTEGER REFERENCES spaces;
CREATE TABLE repos(key TEXT PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL);
CREATE TABLE sharing(member INTEGER NOT NULL REFERENCES members, space INTEGER NOT NULL REFERENCES spaces, decisions INTEGER NOT NULL DEFAULT 0, records INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(member, space));
CREATE TABLE records(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, session TEXT NOT NULL, after INTEGER NOT NULL,
  upto INTEGER NOT NULL, tool TEXT NOT NULL, started TEXT NOT NULL, ended TEXT NOT NULL, cut INTEGER NOT NULL, partial INTEGER NOT NULL, goal TEXT NOT NULL, done TEXT NOT NULL, failed TEXT NOT NULL,
  remaining TEXT NOT NULL, dropped INTEGER NOT NULL, created TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0, gone INTEGER NOT NULL DEFAULT 0, UNIQUE(member, session, after));
CREATE TABLE reasons(id INTEGER PRIMARY KEY, decision INTEGER REFERENCES decisions, why TEXT NOT NULL, why_by TEXT NOT NULL CHECK(why_by IN ('said','inferred','none')),
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL);
CREATE TABLE decisions(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, record INTEGER NOT NULL REFERENCES records, member INTEGER NOT NULL REFERENCES members, topic TEXT NOT NULL,
  what TEXT NOT NULL, what_by TEXT NOT NULL CHECK(what_by IN ('said','agreed','inferred')), reason INTEGER NOT NULL REFERENCES reasons, alternatives TEXT NOT NULL, files TEXT NOT NULL, k INTEGER NOT NULL,
  decided TEXT NOT NULL, created TEXT NOT NULL, shared INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected')),
  replaced_by INTEGER REFERENCES decisions, gone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX decisions_space ON decisions(space, shared, member);
CREATE TABLE pairs(a INTEGER NOT NULL REFERENCES decisions, b INTEGER NOT NULL REFERENCES decisions, verdict TEXT NOT NULL CHECK(verdict IN ('same','different')),
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, PRIMARY KEY(a, b), CHECK(a < b));
""", 4: """
CREATE TABLE task_texts(id INTEGER PRIMARY KEY, task INTEGER REFERENCES tasks, title TEXT NOT NULL, body TEXT NOT NULL, project TEXT NOT NULL, source TEXT NOT NULL,
  member INTEGER NOT NULL REFERENCES members, created TEXT NOT NULL, masked INTEGER NOT NULL);
CREATE TABLE tasks(id INTEGER PRIMARY KEY, text INTEGER NOT NULL REFERENCES task_texts, state TEXT NOT NULL CHECK(state IN ('withdrawn','proposed','refused','todo','doing','blocked','done','dropped')),
  priority INTEGER NOT NULL DEFAULT 2 CHECK(priority IN (1,2,3)), due TEXT, owner INTEGER REFERENCES members, offered INTEGER REFERENCES members, offered_by INTEGER REFERENCES members,
  seen INTEGER NOT NULL DEFAULT 0, ended TEXT, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, created TEXT NOT NULL, sensitive INTEGER NOT NULL DEFAULT 0,
  CHECK((offered IS NULL) = (offered_by IS NULL)));
CREATE TABLE reports(id INTEGER PRIMARY KEY, task INTEGER NOT NULL REFERENCES tasks, kind TEXT NOT NULL CHECK(kind IN ('progress','blocked','done','more','returned','refused')), text TEXT NOT NULL,
  member INTEGER NOT NULL REFERENCES members, via TEXT NOT NULL CHECK(via IN ('mcp','web')), client TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, gone INTEGER NOT NULL);
CREATE INDEX reports_task ON reports(task, id);
CREATE TABLE memos(id INTEGER PRIMARY KEY, member INTEGER NOT NULL REFERENCES members, text TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL, gone INTEGER NOT NULL DEFAULT 0);
ALTER TABLE handovers ADD COLUMN task INTEGER REFERENCES tasks;
CREATE TRIGGER task_texts_keep BEFORE UPDATE OF title, body, project, source, member, created ON task_texts BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER task_texts_stay BEFORE DELETE ON task_texts BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER reports_keep BEFORE UPDATE OF task, kind, text, member, via, client, created ON reports BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER reports_stay BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER tasks_stay BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT, 'append only'); END;
""", 5: """
CREATE TABLE wordings(id INTEGER PRIMARY KEY, decision INTEGER NOT NULL REFERENCES decisions, record INTEGER NOT NULL REFERENCES records, what TEXT NOT NULL,
  what_by TEXT NOT NULL CHECK(what_by IN ('said','agreed','inferred')), alternatives TEXT NOT NULL, files TEXT NOT NULL, k INTEGER NOT NULL, decided TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX wordings_decision ON wordings(decision);
ALTER TABLE decisions ADD COLUMN wording INTEGER REFERENCES wordings;
ALTER TABLE reasons ADD COLUMN record INTEGER REFERENCES records;
ALTER TABLE records ADD COLUMN unplaced TEXT NOT NULL DEFAULT '[]';
""", 6: """
ALTER TABLE decisions ADD COLUMN kind TEXT NOT NULL DEFAULT 'decision' CHECK(kind IN ('decision','fact'));
ALTER TABLE decisions ADD COLUMN entry INTEGER REFERENCES entries;
""", 7: """
CREATE TABLE ai_calls(id INTEGER PRIMARY KEY, at TEXT NOT NULL, member INTEGER REFERENCES members, kind TEXT NOT NULL, deployment TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK(outcome IN ('ok','cut','odd','refused','lost')), input INTEGER NOT NULL, cached INTEGER NOT NULL, output INTEGER NOT NULL, reasoning INTEGER NOT NULL,
  guessed INTEGER NOT NULL, secs REAL NOT NULL);
CREATE INDEX ai_calls_at ON ai_calls(at);
CREATE TRIGGER ai_calls_keep BEFORE UPDATE ON ai_calls BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER ai_calls_stay BEFORE DELETE ON ai_calls BEGIN SELECT RAISE(ABORT, 'append only'); END;
""", 8: """
ALTER TABLE decisions ADD COLUMN sort TEXT NOT NULL DEFAULT 'decision' CHECK(sort IN ('decision','fact','tried'));
UPDATE decisions SET sort=kind;
ALTER TABLE decisions DROP COLUMN kind;
ALTER TABLE decisions RENAME COLUMN sort TO kind;
ALTER TABLE decisions ADD COLUMN proof TEXT NOT NULL DEFAULT '' CHECK(proof IN ('','check','said','note','ai'));
ALTER TABLE sharing ADD COLUMN tried INTEGER NOT NULL DEFAULT 0;
""", 9: """
CREATE TABLE evidence(id INTEGER PRIMARY KEY, report INTEGER NOT NULL REFERENCES reports, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL,
  at TEXT NOT NULL, created TEXT NOT NULL, commit_id TEXT NOT NULL, dirty INTEGER, items TEXT NOT NULL, cautions TEXT NOT NULL, UNIQUE(report, at));
CREATE TRIGGER evidence_keep BEFORE UPDATE ON evidence BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER evidence_stay BEFORE DELETE ON evidence BEGIN SELECT RAISE(ABORT, 'append only'); END;
""", 10: """
ALTER TABLE handovers ADD COLUMN gone INTEGER NOT NULL DEFAULT 0;
DROP TRIGGER handovers_text;
CREATE TRIGGER handovers_text BEFORE UPDATE OF project, summary, goal, done, failed, decided, remaining, member, created ON handovers
  WHEN NOT (NEW.gone=1 AND NEW.project||NEW.summary||NEW.goal||NEW.done||NEW.failed||NEW.decided||NEW.remaining='' AND NEW.member=OLD.member AND NEW.created=OLD.created)
  BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER handovers_gone BEFORE UPDATE ON handovers WHEN OLD.gone=1 BEGIN SELECT RAISE(ABORT, 'append only'); END;
""", 11: """
ALTER TABLE spaces ADD COLUMN open INTEGER NOT NULL DEFAULT 0;
ALTER TABLE spaces ADD COLUMN created TEXT NOT NULL DEFAULT '';
ALTER TABLE spaces ADD COLUMN summary INTEGER NOT NULL DEFAULT 0;
UPDATE spaces SET open=1 WHERE kind='project';
CREATE TABLE access(space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, role TEXT NOT NULL CHECK(role IN ('read','write','manage','none')),
  by INTEGER REFERENCES members, changed TEXT NOT NULL, PRIMARY KEY(space, member));
CREATE VIEW reach AS SELECT s.id AS space, m.id AS member, coalesce(a.role,'write') AS role, (s.kind<>'project' OR a.role IS NOT NULL) AS added
  FROM spaces s CROSS JOIN members m LEFT JOIN access a ON a.space=s.id AND a.member=m.id
  WHERE m.active=1 AND (s.kind<>'project' OR a.role<>'none' OR a.role IS NULL AND s.open=1);
ALTER TABLE tokens ADD COLUMN limited INTEGER NOT NULL DEFAULT 0;
CREATE TABLE token_spaces(token INTEGER NOT NULL REFERENCES tokens, space INTEGER NOT NULL REFERENCES spaces, PRIMARY KEY(token, space));
ALTER TABLE entries ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE entries SET members_only=0;
ALTER TABLE records ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE records SET members_only=0;
ALTER TABLE decisions ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE decisions SET members_only=0;
ALTER TABLE imports ADD COLUMN space INTEGER REFERENCES spaces;
ALTER TABLE imports ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE imports SET members_only=0, space=(SELECT e.space FROM revisions r JOIN entries e ON e.id=r.entry WHERE r.import=imports.id LIMIT 1);
ALTER TABLE handovers ADD COLUMN space INTEGER REFERENCES spaces;
ALTER TABLE handovers ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE handovers SET members_only=0, space=(SELECT s.id FROM spaces s WHERE s.kind='project' AND s.name_key=key_of(handovers.project)) WHERE gone=0;
ALTER TABLE task_texts ADD COLUMN space INTEGER REFERENCES spaces;
UPDATE task_texts SET space=(SELECT s.id FROM spaces s WHERE s.kind='project' AND s.name_key=key_of(task_texts.project));
ALTER TABLE tasks ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1;
UPDATE tasks SET members_only=0;
CREATE TABLE works(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, title TEXT NOT NULL, goal TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'doing' CHECK(state IN ('doing','done','stopped')),
  claimed INTEGER REFERENCES notes, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL, app TEXT NOT NULL, created TEXT NOT NULL, last TEXT NOT NULL, masked INTEGER NOT NULL,
  holder INTEGER REFERENCES members, holder_ai TEXT NOT NULL DEFAULT '', held TEXT, gone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX works_space ON works(space, state);
CREATE TABLE notes(id INTEGER PRIMARY KEY, space INTEGER NOT NULL REFERENCES spaces, work INTEGER REFERENCES works, kind TEXT NOT NULL CHECK(kind IN ('progress','next','blocked','check','done')),
  text TEXT NOT NULL, why TEXT NOT NULL, basis TEXT NOT NULL, files TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN ('person','claimed','ai')), member INTEGER NOT NULL REFERENCES members,
  via TEXT NOT NULL CHECK(via IN ('mcp','web')), client TEXT NOT NULL, app TEXT NOT NULL, at TEXT NOT NULL, created TEXT NOT NULL, masked INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected')), closed_by INTEGER REFERENCES notes, replaced_by INTEGER REFERENCES notes, gone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX notes_space ON notes(space, work);
CREATE TRIGGER notes_text BEFORE UPDATE OF space, work, kind, text, why, basis, files, member, via, client, app, at, created ON notes
  WHEN NOT (NEW.gone=1 AND NEW.text||NEW.why||NEW.basis='' AND NEW.files='[]' AND NEW.member=OLD.member AND NEW.created=OLD.created AND NEW.space=OLD.space AND NEW.work IS OLD.work)
  BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER notes_gone BEFORE UPDATE ON notes WHEN OLD.gone=1 AND OLD.text='' BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER notes_stay BEFORE DELETE ON notes BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER works_text BEFORE UPDATE OF space, title, goal, member, client, app, created ON works BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER works_stay BEFORE DELETE ON works BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TABLE proofs(id INTEGER PRIMARY KEY, work INTEGER NOT NULL REFERENCES works, space INTEGER NOT NULL REFERENCES spaces, member INTEGER NOT NULL REFERENCES members, client TEXT NOT NULL,
  at TEXT NOT NULL, created TEXT NOT NULL, commit_id TEXT NOT NULL, dirty INTEGER, items TEXT NOT NULL, cautions TEXT NOT NULL);
CREATE TRIGGER proofs_keep BEFORE UPDATE ON proofs BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER proofs_stay BEFORE DELETE ON proofs BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TABLE sends(member INTEGER NOT NULL REFERENCES members, key TEXT NOT NULL, hash TEXT NOT NULL, result TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(member, key));
ALTER TABLE decisions ADD COLUMN work INTEGER REFERENCES works;
ALTER TABLE decisions ADD COLUMN basis TEXT NOT NULL DEFAULT '';
ALTER TABLE decisions ADD COLUMN client TEXT NOT NULL DEFAULT '';
ALTER TABLE decisions ADD COLUMN app TEXT NOT NULL DEFAULT '';
ALTER TABLE decisions ADD COLUMN claimed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE reasons ADD COLUMN claimed INTEGER NOT NULL DEFAULT 0;
ALTER TABLE handovers ADD COLUMN app TEXT NOT NULL DEFAULT '';
ALTER TABLE changes ADD COLUMN app TEXT NOT NULL DEFAULT '';
CREATE VIEW wrote AS SELECT space, member, created FROM records WHERE shared=1 UNION ALL SELECT space, member, created FROM decisions WHERE shared=1
  UNION ALL SELECT e.space, r.member, r.created FROM revisions r JOIN entries e ON e.id=r.entry UNION ALL SELECT space, member, created FROM handovers WHERE space IS NOT NULL
  UNION ALL SELECT space, member, created FROM task_texts WHERE space IS NOT NULL;
INSERT INTO access(space, member, role, by, changed) SELECT space, member, 'manage', NULL, created FROM (SELECT w.space, w.member, min(w.created) AS created
  FROM (SELECT * FROM wrote UNION ALL SELECT space, member, created FROM repos UNION ALL SELECT space, member, created FROM records) w
  JOIN spaces s ON s.id=w.space AND s.kind='project' JOIN members m ON m.id=w.member AND m.active=1 GROUP BY w.space);
""", 12: """
ALTER TABLE records ADD COLUMN origin TEXT NOT NULL DEFAULT 'ai' CHECK(origin IN ('ai','auto'));
ALTER TABLE records ADD COLUMN app TEXT NOT NULL DEFAULT '';
ALTER TABLE records ADD COLUMN state TEXT NOT NULL DEFAULT 'open' CHECK(state IN ('open','confirmed','rejected'));
ALTER TABLE records ADD COLUMN work INTEGER REFERENCES works;
ALTER TABLE records ADD COLUMN blocked TEXT NOT NULL DEFAULT '[]';
ALTER TABLE records ADD COLUMN commits TEXT NOT NULL DEFAULT '[]';
ALTER TABLE records ADD COLUMN checks TEXT NOT NULL DEFAULT '[]';
ALTER TABLE records ADD COLUMN files TEXT NOT NULL DEFAULT '[]';
ALTER TABLE records ADD COLUMN masked INTEGER NOT NULL DEFAULT 0;
CREATE INDEX records_space ON records(space, ended);
""", 13: """
ALTER TABLE notes ADD COLUMN shared INTEGER NOT NULL DEFAULT 0;
UPDATE notes SET shared=1 WHERE text<>'';
ALTER TABLE works ADD COLUMN shared INTEGER NOT NULL DEFAULT 0;
UPDATE works SET shared=1;
CREATE TABLE looked(member INTEGER NOT NULL REFERENCES members, space INTEGER NOT NULL REFERENCES spaces, at TEXT NOT NULL, PRIMARY KEY(member, space));
"""}
TRIGGERS = {
    "revisions_keep": "CREATE TRIGGER revisions_keep BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "revisions_stay": "CREATE TRIGGER revisions_stay BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "changes_keep": "CREATE TRIGGER changes_keep BEFORE UPDATE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "changes_stay": "CREATE TRIGGER changes_stay BEFORE DELETE ON changes BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "handovers_text": "CREATE TRIGGER handovers_text BEFORE UPDATE OF project, summary, goal, done, failed, decided, remaining, member, created ON handovers "
                      "BEGIN SELECT RAISE(ABORT, 'append only'); END",
    "handovers_stay": "CREATE TRIGGER handovers_stay BEFORE DELETE ON handovers BEGIN SELECT RAISE(ABORT, 'append only'); END",
}
TABLES = {"entry": "entries", "handover": "handovers", "decision": "decisions", "record": "records", "task": "tasks", "report": "reports", "note": "notes", "work": "works"}         # 되돌릴 수 있는 것


class Refused(Exception):
    """부른 쪽에 그대로 보여 줄 거절 이유. 받은 글을 되풀이해 넣지 않는다."""


@dataclass(frozen=True)
class Actor:
    member: int | None       # None 은 서버에서 직접 명령을 친 관리자
    via: str                 # mcp · web · server
    client: str = ""         # 토큰 이름. 웹이면 빈 글
    read_only: bool = False  # 읽기 전용 토큰
    token: int = 0           # 볼 프로젝트를 정해 둔 토큰이면 그 번호
    app: str = ""            # 요청이 스스로 밝힌 AI 프로그램의 이름과 판. 표시에만 쓰고 권한에는 쓰지 않는다
    key: str = ""            # 이 보내기의 번호. 다시 와도 한 번만 저장하려고 쓴다

    @property
    def person(self) -> bool:
        """웹에 로그인한 사람인가. 민감한 글은 사람에게만 보인다."""
        return self.via == "web" and self.member is not None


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


def run(db: sqlite3.Connection, script: str) -> None:
    for sql in script.split(";\n"):
        if sql.strip():
            db.execute(sql)


class Store:
    def __init__(self, folder: Path, backups: Path | None = None) -> None:
        self.folder, self.backups = folder, backups or folder / "backups"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = folder / "team.sqlite"
        if not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        with self.write() as db:
            v = db.execute("PRAGMA user_version").fetchone()[0]
            if v > VERSION:
                raise SystemExit(f"저장 파일의 판({v})이 이 프로그램({VERSION})보다 새것입니다. 새 프로그램을 쓰거나, 판을 올리기 전에 만든 백업을 넣으세요.")
            if v == 0:
                run(db, SCHEMA)
                for sql in TRIGGERS.values():
                    db.execute(sql)
            elif v < VERSION:                                  # 자료가 있는 파일. 백업이 안 되면 손대지 않는다
                from .backup import copy
                src = self.open()                              # 쓰기 잠금은 db 가 쥔 채, 바뀌기 전 모습을 다른 연결로 읽는다
                try:
                    saved = copy(src, self.backups, f"before-v{VERSION}-{datetime.now(UTC):%Y%m%d-%H%M%S}.sqlite")
                except (OSError, sqlite3.Error, Refused) as e:
                    raise SystemExit(f"저장 파일을 새 판으로 올리기 전 백업에 실패해 아무것도 바꾸지 않았습니다 ({type(e).__name__}). 백업 폴더와 남은 공간을 확인하세요.") from None
                finally:
                    src.close()
                print(f"저장 파일을 {v}판에서 {VERSION}판으로 올립니다. 올리기 전 백업: {saved}", file=sys.stderr)
            for n in range(max(v, 1) + 1, VERSION + 1):
                run(db, UPGRADES[n])
            if v != VERSION:
                db.execute(f"PRAGMA user_version={VERSION}")

    def open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        db.create_function("key_of", 1, name_key, deterministic=True)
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
    cur = db.execute("INSERT INTO changes(ts,member,via,client,action,kind,target,before,after,note,undo_of,app) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (stamp(), who.member, who.via, who.client, action, kind, target, dump(before), dump(after), note, undo_of, who.app))
    assert cur.lastrowid
    return cur.lastrowid


def state_of(db: sqlite3.Connection, kind: str, target: int, keys: Iterable[str]) -> dict[str, Any]:
    return dict(db.execute(f"SELECT {','.join(keys)} FROM {TABLES[kind]} WHERE id=?", (target,)).fetchone())


def move(db: sqlite3.Connection, who: Actor, action: str, kind: str, target: int, before: dict[str, Any], to: dict[str, Any], note: str = "", undo_of: int | None = None) -> int:
    """상태를 바꾸고 바꾸기 전과 뒤를 남긴다. before 에 든 칸만 다루므로, 내용을 바꾼 것과 민감 표시를 바꾼 것은 따로 되돌아간다."""
    new = {**before, **to}
    db.execute(f"UPDATE {TABLES[kind]} SET {','.join(c + '=?' for c in new)} WHERE id=?", (*new.values(), target))
    if kind == "entry":
        _twins(db, target)
    return log(db, who, action, kind, target, before, new, note, undo_of)


def _twins(db: sqlite3.Connection, target: int) -> None:
    """한 주제에 글 하나. 민감한 글을 모르고 올린 짝(behind)은 그 글이 숨어 있는 동안 제안으로만 있을 수 있다."""
    e = db.execute("SELECT * FROM entries WHERE id=?", (target,)).fetchone()
    main = db.execute("SELECT * FROM entries WHERE id=?", (e["behind"] or target,)).fetchone()
    twin = db.execute("SELECT * FROM entries WHERE behind=? AND coalesce(confirmed,proposed) IS NOT NULL", (main["id"],)).fetchone()
    if twin and twin["confirmed"]:
        raise Refused(f"같은 주제의 민감한 글 K-{main['id']} 가 이미 있어 따로 확정할 수 없습니다. 그 글의 고침으로 옮기거나 거절해 주세요.")
    if twin and not main["sensitive"]:
        raise Refused(f"같은 주제로 들어온 제안 K-{twin['id']} 가 있습니다. 그 제안을 먼저 옮기거나 거절해 주세요.")
    if e["behind"] and e["sensitive"]:
        raise Refused(f"이 제안은 민감한 글 K-{main['id']} 와 같은 주제입니다. 숨기는 대신 그 글의 고침으로 옮기거나 거절해 주세요.")


def can_undo(db: sqlite3.Connection, c: sqlite3.Row) -> bool:
    if c["after"] is None:
        return False
    after = json.loads(c["after"])
    return state_of(db, c["kind"], c["target"], after) == after


def undo_in(db: sqlite3.Connection, who: Actor, c: sqlite3.Row, note: str = "") -> int:
    return move(db, who, "undo", c["kind"], c["target"], json.loads(c["after"]), json.loads(c["before"]), note, undo_of=c["seq"])


def with_handover(c: sqlite3.Row) -> bool:
    """인계를 가져가면서 함께 바뀐 할 일의 담당자. 혼자 되돌리지 않고 인계 쪽을 되돌릴 때 함께 되돌린다."""
    return c["kind"] == "task" and c["note"].startswith("H-") and c["note"].endswith(" 와 함께")


def undo(store: Store, who: Actor, seq: int) -> int:
    """변경 하나를 되돌린다. 그 뒤에 또 바뀌었으면 나중 것부터 되돌리게 한다."""
    if not who.person:
        raise Refused("되돌리기는 사람이 웹 화면에서만 할 수 있습니다.")
    from . import access
    with store.write() as db:
        c = db.execute("SELECT * FROM changes WHERE seq=?", (seq,)).fetchone()
        if not c:
            raise Refused(f"변경 {seq}번이 없습니다.")
        from .decisions import may_undo
        if not db.execute(f"SELECT 1 FROM changes c WHERE c.seq=? AND {shown(who)}", (seq,)).fetchone():
            raise Refused(f"변경 {seq}번이 없습니다.")
        if c["after"] is None:
            raise Refused("사람과 토큰에 관한 기록은 여기서 되돌리지 않습니다. 새로 만들거나 서버에서 다시 켜세요.")
        if not may_undo(db, who, c):
            raise Refused("지운 글은 되돌릴 수 없습니다." if c["kind"] == "handover" else "이 변경은 그 기록의 본인만 되돌릴 수 있습니다.")
        if not can_undo(db, c):
            last = db.execute("SELECT max(seq) FROM changes WHERE kind=? AND target=? AND after IS NOT NULL", (c["kind"], c["target"])).fetchone()[0]
            raise Refused(f"그 뒤에 또 바뀌었거나 이미 되돌린 변경입니다. 가장 나중 변경은 {last}번입니다.")
        if with_handover(c):
            raise Refused(f"인계를 가져가면서 함께 바뀐 담당자입니다. {c['note'].split()[0]} 의 '인계 가져감' 을 되돌리면 함께 돌아갑니다. 담당자만 바꾸려면 할 일 화면에서 바꿔 주세요.")
        for space in spaces_of(db, c["kind"], c["target"]):
            access.need(db, who, space)
        got = undo_in(db, who, c)
        for space in spaces_of(db, c["kind"], c["target"]):     # 되돌리면 다른 프로젝트로 옮겨 가는 글이면 거기에도 쓸 수 있어야 한다
            access.need(db, who, space)
        if c["kind"] == "handover":
            pair = db.execute("SELECT * FROM changes WHERE seq=?", (seq + 1,)).fetchone()
            if pair and with_handover(pair) and pair["note"].split()[0] == f"H-{c['target']}" and can_undo(db, pair):       # 그새 담당자를 또 바꿨으면 그대로 둔다
                undo_in(db, who, pair, pair["note"])
        return got


def shown(who: Actor) -> str:
    """변경 기록 한 줄(c)을 이 사람에게 보여도 되나. 가리키는 것이 보일 때만이다. 모르는 종류는 보이지 않는다."""
    from .access import can, row
    from .works import _seen
    m = int(who.member or 0)
    task = f"SELECT t.id FROM tasks t JOIN task_texts x ON x.id=t.text WHERE {row(who, 't', 't.member', 'x.space')}"
    at = lambda table, more="1=1", own="": f"EXISTS(SELECT 1 FROM {table} o WHERE o.id=c.target AND {row(who, 'o', own)} AND ({more}))"  # noqa: E731
    mine = f"o.member={m} OR o.shared=1 AND o.gone=0"
    return ("(CASE c.kind "
            f"WHEN 'entry' THEN {at('entries')} WHEN 'decision' THEN {at('decisions', mine)} WHEN 'record' THEN {at('records', mine)} WHEN 'import' THEN {at('imports')} "
            f"WHEN 'handover' THEN {at('handovers', own='o.member')} WHEN 'task' THEN c.target IN ({task}) WHEN 'report' THEN EXISTS(SELECT 1 FROM reports o WHERE o.id=c.target AND o.task IN ({task})) "
            f"WHEN 'note' THEN EXISTS(SELECT 1 FROM notes o WHERE o.id=c.target AND {_seen(who, 'o')}) WHEN 'work' THEN EXISTS(SELECT 1 FROM works w WHERE w.id=c.target AND {_seen(who, 'w')}) "
            f"WHEN 'project' THEN {can(who, 'c.target')} WHEN 'memo' THEN c.member={m} WHEN 'member' THEN 1 WHEN 'token' THEN 1 "
            f"WHEN 'server' THEN c.action NOT IN ('auto_share','repo_add','field_set') OR c.member={m} ELSE 0 END)")


def spaces_of(db: sqlite3.Connection, kind: str, target: int) -> list[int]:
    """그 기록이 든 공간. 프로젝트가 없으면 빈 목록."""
    if kind in ("task", "report"):
        tid = "?" if kind == "task" else "(SELECT task FROM reports WHERE id=?)"
        r = db.execute(f"SELECT x.space FROM tasks t JOIN task_texts x ON x.id=t.text WHERE t.id={tid}", (target,)).fetchone()
    else:
        r = db.execute(f"SELECT space FROM {TABLES[kind]} WHERE id=?", (target,)).fetchone()
    return [r["space"]] if r and r["space"] else []


def changes(store: Store, who: Actor, kind: str = "", target: int = 0, before: int = 0, limit: int = 50) -> list[dict[str, Any]]:
    """볼 수 없는 프로젝트의 것, 남이 공유하지 않은 결정과 요약, 남의 메모에 관한 줄은 빼고 준다."""
    from .decisions import may_undo
    with store.read() as db:
        rows = db.execute(
            "SELECT c.*, m.name AS who, u.seq AS undone FROM changes c LEFT JOIN members m ON m.id=c.member LEFT JOIN changes u ON u.undo_of=c.seq "
            "WHERE (?='' OR c.kind=? AND c.target=?) AND (?=0 OR c.seq<?) "
            f"AND {shown(who)} GROUP BY c.seq ORDER BY c.seq DESC LIMIT ?", (kind, kind, target, before, before, limit)).fetchall()
        return [{**dict(r), "can_undo": can_undo(db, r) and may_undo(db, who, r) and not with_handover(r)} for r in rows]
