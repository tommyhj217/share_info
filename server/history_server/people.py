"""사람, 웹 로그인, 도구 토큰, 프로젝트와 구성원.

토큰은 /api 에서만, 비밀번호로 만든 로그인 쿠키는 웹 화면에서만 통한다. 비밀번호는 scrypt 로, 토큰·로그인·초대 값은 SHA-256 으로만 저장한다.
구성원을 바꾸는 길은 웹에만 있다. 볼 수 없는 프로젝트는 없는 프로젝트와 똑같이 답한다.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from .store import Refused, Store, later, line, log, name_key, stamp

MOST = 10
PREFIX = "tkmcp_"                                              # 가리기(mask.py)가 이 모양을 안다
LOGIN_HOURS = 12
NONE = "그런 프로젝트가 없습니다."
_tries: dict[str, list[float]] = defaultdict(list)


@dataclass(frozen=True)
class Me:
    id: int
    name: str
    csrf: str = ""           # 웹에 로그인한 사람만


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)


# ---- 서버에서 명령으로만 (관리자)
def _find(db: sqlite3.Connection, name: str) -> sqlite3.Row:
    r = db.execute("SELECT * FROM people WHERE name_key=?", (name_key(name),)).fetchone()
    if not r:
        raise Refused(f"'{name}' 라는 사람이 없습니다.")
    return r  # type: ignore[no-any-return]


def _room(db: sqlite3.Connection) -> None:
    if db.execute("SELECT count(*) FROM people WHERE active=1").fetchone()[0] >= MOST:
        raise Refused(f"쓰는 사람은 {MOST}명까지입니다. 안 쓰는 사람을 먼저 끄세요.")


def _invite(db: sqlite3.Connection, person: int) -> str:
    s = secrets.token_urlsafe(24)
    db.execute("DELETE FROM invites WHERE person=?", (person,))
    db.execute("INSERT INTO invites VALUES(?,?,?)", (_sha(s), person, later(hours=24)))
    return s


def add(store: Store, name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 30:
        raise Refused("이름은 1~30자로 적어 주세요.")
    with store.write() as db:
        if db.execute("SELECT 1 FROM people WHERE name_key=?", (name_key(name),)).fetchone():
            raise Refused(f"'{name}' 은(는) 이미 있습니다.")
        _room(db)
        pid = int(db.execute("INSERT INTO people(name,name_key,created) VALUES(?,?,?)", (name, name_key(name), stamp())).lastrowid or 0)
        log(db, None, "사람 추가", str(pid))
        return _invite(db, pid)


def invite(store: Store, name: str) -> str:
    with store.write() as db:
        m = _find(db, name)
        if not m["active"]:
            raise Refused("꺼 둔 사람입니다. 먼저 enable 하세요.")
        log(db, None, "초대 링크", str(m["id"]))
        return _invite(db, m["id"])


def switch(store: Store, name: str, on: bool) -> None:
    """끄면 그 사람의 토큰과 로그인이 바로 막힌다. 공개해 둔 이력은 남는다."""
    with store.write() as db:
        m = _find(db, name)
        if on and not m["active"]:
            _room(db)
        db.execute("UPDATE people SET active=? WHERE id=?", (int(on), m["id"]))
        if not on:
            db.execute("DELETE FROM logins WHERE person=?", (m["id"],))
            db.execute("DELETE FROM invites WHERE person=?", (m["id"],))
        log(db, None, "사람 켬" if on else "사람 끔", str(m["id"]))


def listing(store: Store) -> list[dict[str, Any]]:
    with store.read() as db:
        return [dict(r) for r in db.execute("SELECT p.name, p.active, p.password IS NOT NULL AS joined, (SELECT count(*) FROM tokens t WHERE t.person=p.id AND t.revoked IS NULL AND t.expires>?) AS tokens FROM people p ORDER BY p.id", (stamp(),))]


def appoint(store: Store, name: str, project: int) -> None:
    """관리하던 사람이 나갔을 때 서버에서 다른 사람에게 넘긴다."""
    with store.write() as db:
        m = _find(db, name)
        if not db.execute("UPDATE projects SET owner=? WHERE id=? RETURNING id", (m["id"], project)).fetchone():
            raise Refused(NONE)
        db.execute("INSERT OR IGNORE INTO members(project,person) VALUES(?,?)", (project, m["id"]))
        log(db, None, "관리하는 사람 바꿈", f"P-{project}")


# ---- HTTP 는 혼자 시험할 때만
def plain_http(base_url: str) -> bool:
    """암호화되지 않고 다른 컴퓨터까지 가는 주소인가."""
    u = urlsplit(base_url)
    return u.scheme != "https" and (u.hostname or "") not in ("127.0.0.1", "localhost", "::1")


def alone_only(store: Store, base_url: str) -> str:
    if plain_http(base_url) and sum(bool(m["active"]) for m in listing(store)) > 1:
        return "쓰는 사람이 둘 이상인데 서버 주소가 HTTP 라 이력을 주고받지 않습니다. HTTPS 로 바꾸면 기다리던 것부터 다시 받습니다 (README '둘이 쓰기 전에 HTTPS 로')."
    return ""


# ---- 웹 로그인
def invited(store: Store, secret: str) -> str | None:
    with store.read() as db:
        r = db.execute("SELECT p.name FROM invites i JOIN people p ON p.id=i.person WHERE i.hash=? AND i.expires>? AND p.active=1", (_sha(secret), stamp())).fetchone()
        return r["name"] if r else None


NAMED = ("사람 추가", "초대 링크", "사람 켬", "사람 끔", "구성원 더함", "구성원 뺌", "관리하는 사람 바꿈")


def trail(store: Store, days: int) -> list[tuple[str, str, str, str]]:
    """누가 언제 무엇을 했나 (시각, 사람, 한 일, 번호). 글은 적혀 있지 않다. 사람 번호는 이름으로 바꾼다."""
    with store.read() as db:
        names = {str(r["id"]): r["name"] for r in db.execute("SELECT id, name FROM people")}
        out = []
        for r in db.execute("SELECT * FROM changes WHERE at>=? ORDER BY id", (later(days=-days),)):
            head, _, last = r["ref"].rpartition(" ")
            out.append((r["at"], names.get(str(r["person"]), "서버 관리자"), r["what"], f"{head} {names.get(last, last)}".strip() if r["what"] in NAMED else r["ref"]))
        return out


def join(store: Store, secret: str, password: str) -> None:
    if len(password) < 10:
        raise Refused("비밀번호는 10자 이상으로 정해 주세요.")
    if len(password) > 200:
        raise Refused("비밀번호가 너무 깁니다.")
    if password.startswith(PREFIX):
        raise Refused("도구 토큰은 비밀번호로 쓸 수 없습니다.")
    salt = secrets.token_bytes(16)
    hashed = f"{salt.hex()}${_scrypt(password, salt).hex()}"
    with store.write() as db:
        r = db.execute("SELECT i.person FROM invites i JOIN people p ON p.id=i.person WHERE i.hash=? AND i.expires>? AND p.active=1", (_sha(secret), stamp())).fetchone()
        if not r:
            raise Refused("초대 링크가 이미 쓰였거나 24시간이 지났습니다. 관리자에게 새 링크를 받으세요.")
        db.execute("DELETE FROM invites WHERE person=?", (r["person"],))
        db.execute("DELETE FROM logins WHERE person=?", (r["person"],))
        db.execute("UPDATE people SET password=? WHERE id=?", (hashed, r["person"]))
        log(db, r["person"], "비밀번호 정함", "")


def login(store: Store, name: str, password: str, address: str) -> str:
    key, t = f"{name_key(name)[:60]}@{address}", time.monotonic()
    if len(_tries) > 5000:                                     # 없는 이름을 마구 넣어 메모리를 채우지 못하게
        _tries.clear()
    _tries[key] = [x for x in _tries[key] if t - x < 900]
    if len(_tries[key]) >= 8:
        raise Refused("여러 번 틀려 잠시 막았습니다. 15분 뒤에 다시 해 주세요.")
    with store.read() as db:
        m = db.execute("SELECT * FROM people WHERE name_key=? AND active=1", (name_key(name),)).fetchone()
    salt, _, want = (m["password"] if m and m["password"] else f"{'00' * 16}$").partition("$")
    got = _scrypt(password[:200], bytes.fromhex(salt)).hex()   # 없는 사람도 같은 시간이 걸리게
    if not want or not hmac.compare_digest(got, want):
        _tries[key].append(t)
        raise Refused("이름이나 비밀번호가 맞지 않습니다.")
    _tries.pop(key, None)
    s = secrets.token_urlsafe(32)
    with store.write() as db:
        db.execute("DELETE FROM logins WHERE expires<=?", (stamp(),))
        db.execute("INSERT INTO logins VALUES(?,?,?,?)", (_sha(s), m["id"], secrets.token_urlsafe(24), later(hours=LOGIN_HOURS)))
    return s


def who(store: Store, cookie: str) -> Me | None:
    if not cookie:
        return None
    with store.read() as db:
        r = db.execute("SELECT l.csrf, p.id, p.name FROM logins l JOIN people p ON p.id=l.person WHERE l.hash=? AND l.expires>? AND p.active=1", (_sha(cookie), stamp())).fetchone()
        return Me(r["id"], r["name"], r["csrf"]) if r else None


def logout(store: Store, cookie: str) -> None:
    with store.write() as db:
        db.execute("DELETE FROM logins WHERE hash=?", (_sha(cookie),))


# ---- 도구 토큰
def issue(store: Store, me: Me, label: str, days: int) -> str:
    if days not in (30, 90, 365):
        raise Refused("기간은 30일, 90일, 365일 중에서 고릅니다.")
    label = line("토큰 이름", label, 40)
    s = PREFIX + secrets.token_urlsafe(32)
    with store.write() as db:
        if db.execute("SELECT count(*) FROM tokens WHERE person=? AND revoked IS NULL AND expires>?", (me.id, stamp())).fetchone()[0] >= 10:
            raise Refused("쓰고 있는 토큰이 10개입니다. 안 쓰는 토큰을 먼저 끊으세요.")
        db.execute("INSERT INTO tokens(person,label,hash,created,expires) VALUES(?,?,?,?,?)", (me.id, label, _sha(s), stamp(), later(days=days)))
        log(db, me.id, "토큰 만듦", "")
    return s


def revoke(store: Store, me: Me, tid: int) -> None:
    with store.write() as db:
        if not db.execute("UPDATE tokens SET revoked=? WHERE id=? AND person=? AND revoked IS NULL RETURNING id", (stamp(), tid, me.id)).fetchone():
            raise Refused("끊을 토큰이 없습니다.")
        log(db, me.id, "토큰 끊음", str(tid))


def tokens(store: Store, me: Me) -> list[dict[str, Any]]:
    with store.read() as db:
        return [{**dict(r), "live": r["revoked"] is None and r["expires"] > stamp()} for r in db.execute("SELECT id, label, created, expires, last_used, revoked FROM tokens WHERE person=? ORDER BY id DESC LIMIT 30", (me.id,))]


def verify(store: Store, token: str) -> Me | None:
    """부를 때마다 본다. 끊거나 사람을 끄면 바로 막힌다."""
    if not token.startswith(PREFIX):
        return None
    with store.read() as db:
        r = db.execute("SELECT t.id AS tid, t.last_used, p.id, p.name FROM tokens t JOIN people p ON p.id=t.person WHERE t.hash=? AND t.revoked IS NULL AND t.expires>? AND p.active=1", (_sha(token), stamp())).fetchone()
    if not r:
        return None
    if not r["last_used"] or r["last_used"] < later(minutes=-10):
        with store.write() as db:
            db.execute("UPDATE tokens SET last_used=? WHERE id=?", (stamp(), r["tid"]))
    return Me(r["id"], r["name"])


# ---- 프로젝트와 구성원
def inside(db: sqlite3.Connection, me: Me, project: int, owner: bool = False) -> sqlite3.Row:
    """구성원일 때만 프로젝트를 준다. 글을 읽고 쓰는 길은 모두 여기나 history.SEE 를 지난다."""
    r = db.execute("SELECT p.*, m.auto, m.looked, p.owner=m.person AS mine FROM projects p JOIN members m ON m.project=p.id AND m.person=? WHERE p.id=?", (me.id, project)).fetchone()
    if not r:
        raise Refused(NONE)
    if owner and not r["mine"]:
        raise Refused("프로젝트를 관리하는 사람만 할 수 있습니다.")
    return r  # type: ignore[no-any-return]


def by_key(db: sqlite3.Connection, me: Me, key: str) -> sqlite3.Row | None:
    """이 저장소의 프로젝트 가운데 내가 들어 있는 것. 저마다 먼저 켜서 둘이면 함께 보는 사람이 많은 쪽."""
    return db.execute("SELECT p.* FROM projects p JOIN members m ON m.project=p.id AND m.person=? WHERE p.key=? ORDER BY (SELECT count(*) FROM members x WHERE x.project=p.id) DESC, p.id LIMIT 1", (me.id, key)).fetchone()  # type: ignore[no-any-return]


def register(store: Store, me: Me, key: str, name: str) -> dict[str, Any]:
    """PC 에서 켤 때. 내가 볼 수 있는 것이 있으면 그것, 없으면 나만 보는 새 프로젝트. 남의 것이 있다는 말은 하지 않는다."""
    with store.write() as db:
        r = by_key(db, me, key)
        if r:
            return {"id": r["id"], "name": r["name"], "new": False}
        name = line("프로젝트 이름", name, 40)
        pid = int(db.execute("INSERT INTO projects(key,name,owner,created) VALUES(?,?,?,?)", (key, name, me.id, stamp())).lastrowid or 0)
        db.execute("INSERT INTO members(project,person) VALUES(?,?)", (pid, me.id))
        log(db, me.id, "프로젝트 만듦", f"P-{pid}")
        return {"id": pid, "name": name, "new": True}


def projects(db: sqlite3.Connection, me: Me) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute("SELECT p.id, p.name, p.key, p.owner=m.person AS mine, m.auto, m.looked FROM projects p JOIN members m ON m.project=p.id AND m.person=? ORDER BY p.name, p.id", (me.id,))]


def members(db: sqlite3.Connection, project: int) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute("SELECT x.id, x.name, x.active, p.owner=x.id AS owner FROM members m JOIN people x ON x.id=m.person JOIN projects p ON p.id=m.project WHERE m.project=? ORDER BY x.name", (project,))]


def outside(db: sqlite3.Connection, project: int) -> list[dict[str, Any]]:
    return [dict(r) for r in db.execute("SELECT id, name FROM people WHERE active=1 AND id NOT IN (SELECT person FROM members WHERE project=?) ORDER BY name", (project,))]


DID = {"auto": "저절로 공개 바꿈", "look": "", "leave": "프로젝트에서 나감", "add": "구성원 더함", "remove": "구성원 뺌", "give": "관리하는 사람 바꿈", "name": "프로젝트 이름 바꿈", "erase": "프로젝트 지움"}


def settle(store: Store, me: Me, project: int, what: str, form: dict[str, str]) -> None:
    """웹의 '설정과 구성원'."""
    if what not in DID:
        raise Refused("모르는 요청입니다.")
    with store.write() as db:
        p = inside(db, me, project, owner=what not in ("auto", "look", "leave"))
        other = int(form["person"]) if form.get("person", "").isdigit() else 0
        if what == "auto":                                     # 이미 쌓인 것은 그대로 둔다
            db.execute("UPDATE members SET auto=? WHERE project=? AND person=?", (int(form.get("on") == "1"), project, me.id))
        elif what == "look":
            db.execute("UPDATE members SET looked=? WHERE project=? AND person=?", (stamp(), project, me.id))
        elif what == "add":
            if not db.execute("SELECT 1 FROM people WHERE id=? AND active=1", (other,)).fetchone():
                raise Refused("그런 사람이 없습니다.")
            db.execute("INSERT OR IGNORE INTO members(project,person) VALUES(?,?)", (project, other))
        elif what in ("remove", "leave"):
            gone = me.id if what == "leave" else other
            if gone == p["owner"]:
                raise Refused("관리하는 사람은 뺄 수 없습니다. 먼저 다른 사람에게 넘기세요.")
            db.execute("DELETE FROM members WHERE project=? AND person=?", (project, gone))
            db.execute("DELETE FROM wikis WHERE project=? AND person=?", (project, gone))
        elif what == "give":
            if not db.execute("SELECT 1 FROM members m JOIN people x ON x.id=m.person AND x.active=1 WHERE m.project=? AND m.person=?", (project, other)).fetchone():
                raise Refused("구성원에게만 넘길 수 있습니다.")
            db.execute("UPDATE projects SET owner=? WHERE id=?", (other, project))
        elif what == "name":
            db.execute("UPDATE projects SET name=? WHERE id=?", (line("프로젝트 이름", form.get("name", ""), 40), project))
        elif what == "erase":
            if form.get("name", "").strip() != p["name"]:
                raise Refused("지우려면 프로젝트 이름을 그대로 적어 주세요.")
            if db.execute("SELECT 1 FROM sessions WHERE project=? AND person<>?", (project, me.id)).fetchone():
                raise Refused("다른 사람의 이력이 들어 있어 지울 수 없습니다.")
            db.execute("DELETE FROM projects WHERE id=?", (project,))
        if DID[what]:
            log(db, me.id, DID[what], f"P-{project}" + (f" {other}" if other else ""))
