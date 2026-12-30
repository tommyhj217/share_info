"""사람 · 웹 로그인 · MCP 토큰.

MCP 토큰과 웹 로그인은 서로 바꿔 쓸 수 없다. 토큰은 /mcp 에서만, 비밀번호로 만든 세션 쿠키는 웹 화면에서만 통한다.
비밀번호는 scrypt 로, 토큰·세션·초대 값은 SHA-256 으로만 저장한다.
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

from .store import Actor, Refused, Store, later, log, name_key, stamp, text_field

MOST = 10
PREFIX = "tkmcp_"
SESSION_HOURS = 12
SCOPES = {"write": "읽고 올리기", "read": "읽기만"}
_tries: dict[str, list[float]] = defaultdict(list)


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)


def _find(db: sqlite3.Connection, name: str) -> sqlite3.Row:
    r = db.execute("SELECT * FROM members WHERE name_key=?", (name_key(name),)).fetchone()
    if not r:
        raise Refused(f"'{name}' 라는 사람이 없습니다.")
    return r  # type: ignore[no-any-return]


def _room(db: sqlite3.Connection) -> None:
    if db.execute("SELECT count(*) FROM members WHERE active=1").fetchone()[0] >= MOST:
        raise Refused(f"쓰는 사람은 {MOST}명까지입니다. 안 쓰는 사람을 먼저 끄세요.")


# ---- 서버에서 명령으로만 (관리자)
SERVER = Actor(None, "server")


def add(store: Store, name: str) -> str:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 30:
        raise Refused("이름은 1~30자로 적어 주세요.")
    with store.write() as db:
        if db.execute("SELECT 1 FROM members WHERE name_key=?", (name_key(name),)).fetchone():
            raise Refused(f"'{name}' 은(는) 이미 있습니다.")
        _room(db)
        mid = db.execute("INSERT INTO members(name,name_key,created) VALUES(?,?,?)", (name, name_key(name), stamp())).lastrowid
        assert mid
        log(db, SERVER, "member_add", "member", mid, note=name)
        return _invite(db, mid, name)


def _invite(db: sqlite3.Connection, member: int, name: str) -> str:
    s = secrets.token_urlsafe(24)
    db.execute("DELETE FROM invites WHERE member=?", (member,))
    db.execute("INSERT INTO invites VALUES(?,?,?)", (_sha(s), member, later(hours=24)))
    log(db, SERVER, "member_invite", "member", member, note=name)
    return s


def invite(store: Store, name: str) -> str:
    with store.write() as db:
        m = _find(db, name)
        if not m["active"]:
            raise Refused("꺼 둔 사람입니다. 먼저 enable 하세요.")
        return _invite(db, m["id"], m["name"])


def switch(store: Store, name: str, on: bool) -> None:
    """끄면 그 사람의 토큰과 로그인이 바로 막힌다. 올린 글과 기록은 남는다."""
    with store.write() as db:
        m = _find(db, name)
        if on and not m["active"]:
            _room(db)
        db.execute("UPDATE members SET active=? WHERE id=?", (int(on), m["id"]))
        if not on:
            db.execute("DELETE FROM sessions WHERE member=?", (m["id"],))
            db.execute("DELETE FROM invites WHERE member=?", (m["id"],))
        log(db, SERVER, "member_on" if on else "member_off", "member", m["id"], note=m["name"])


def people(store: Store) -> list[dict[str, Any]]:
    with store.read() as db:
        return [dict(r) for r in db.execute(
            "SELECT m.name, m.active, m.password IS NOT NULL AS joined, (SELECT count(*) FROM tokens t WHERE t.member=m.id AND t.revoked IS NULL AND t.expires>?) AS tokens "
            "FROM members m ORDER BY m.id", (stamp(),))]


# ---- 웹 로그인
@dataclass(frozen=True)
class Session:
    member: int
    name: str
    csrf: str


def invited(store: Store, secret: str) -> str | None:
    with store.read() as db:
        r = db.execute("SELECT m.name FROM invites i JOIN members m ON m.id=i.member WHERE i.hash=? AND i.expires>? AND m.active=1", (_sha(secret), stamp())).fetchone()
        return r["name"] if r else None


def join(store: Store, secret: str, password: str) -> None:
    if len(password) < 10:
        raise Refused("비밀번호는 10자 이상으로 정해 주세요.")
    if len(password) > 200:
        raise Refused("비밀번호가 너무 깁니다.")
    if password.startswith(PREFIX):
        raise Refused("MCP 토큰은 비밀번호로 쓸 수 없습니다.")
    salt = secrets.token_bytes(16)
    hashed = f"{salt.hex()}${_scrypt(password, salt).hex()}"
    with store.write() as db:
        r = db.execute("SELECT i.member FROM invites i JOIN members m ON m.id=i.member WHERE i.hash=? AND i.expires>? AND m.active=1", (_sha(secret), stamp())).fetchone()
        if not r:
            raise Refused("초대 링크가 이미 쓰였거나 24시간이 지났습니다. 관리자에게 새 링크를 받으세요.")
        db.execute("DELETE FROM invites WHERE member=?", (r["member"],))
        db.execute("DELETE FROM sessions WHERE member=?", (r["member"],))
        db.execute("UPDATE members SET password=? WHERE id=?", (hashed, r["member"]))
        log(db, Actor(r["member"], "web"), "password_set", "member", r["member"])


def login(store: Store, name: str, password: str, address: str) -> str:
    key, t = f"{name_key(name)[:60]}@{address}", time.monotonic()
    if len(_tries) > 5000:                                     # 없는 이름을 마구 넣어 메모리를 채우지 못하게
        _tries.clear()
    _tries[key] = [x for x in _tries[key] if t - x < 900]
    if len(_tries[key]) >= 8:
        raise Refused("여러 번 틀려 잠시 막았습니다. 15분 뒤에 다시 해 주세요.")
    with store.read() as db:
        m = db.execute("SELECT * FROM members WHERE name_key=? AND active=1", (name_key(name),)).fetchone()
    salt, _, want = (m["password"] if m and m["password"] else f"{'00' * 16}$").partition("$")
    got = _scrypt(password[:200], bytes.fromhex(salt)).hex()   # 없는 사람도 같은 시간이 걸리게
    if not want or not hmac.compare_digest(got, want):
        _tries[key].append(t)
        raise Refused("이름이나 비밀번호가 맞지 않습니다.")
    _tries.pop(key, None)
    s = secrets.token_urlsafe(32)
    with store.write() as db:
        db.execute("DELETE FROM sessions WHERE expires<=?", (stamp(),))
        db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (_sha(s), m["id"], secrets.token_urlsafe(24), later(hours=SESSION_HOURS)))
    return s


def session(store: Store, cookie: str) -> Session | None:
    if not cookie:
        return None
    with store.read() as db:
        r = db.execute("SELECT s.csrf, m.id, m.name FROM sessions s JOIN members m ON m.id=s.member WHERE s.hash=? AND s.expires>? AND m.active=1", (_sha(cookie), stamp())).fetchone()
        return Session(r["id"], r["name"], r["csrf"]) if r else None


def logout(store: Store, cookie: str) -> None:
    with store.write() as db:
        db.execute("DELETE FROM sessions WHERE hash=?", (_sha(cookie),))


# ---- MCP 토큰
def issue(store: Store, member: int, label: str, days: int, scope: str = "write", projects: list[int] | None = None) -> str:
    """projects 를 주면 그 프로젝트만 보는 토큰이 된다. 토큰은 주인이 볼 수 있는 것보다 더 보지 못한다."""
    from .access import seen
    if scope not in SCOPES:
        raise Refused("권한은 읽고 올리기나 읽기만 가운데 고릅니다.")
    if days not in (30, 90, 365):
        raise Refused("기간은 30일, 90일, 365일 중에서 고릅니다.")
    label = text_field("토큰 이름", label, 40, one_line=True)[0]
    s = PREFIX + secrets.token_urlsafe(32)
    with store.write() as db:
        if db.execute("SELECT count(*) FROM tokens WHERE member=? AND revoked IS NULL AND expires>?", (member, stamp())).fetchone()[0] >= 10:
            raise Refused("쓰고 있는 토큰이 10개입니다. 안 쓰는 토큰을 먼저 끊으세요.")
        tid = db.execute("INSERT INTO tokens(member,label,hash,created,expires,scope,limited) VALUES(?,?,?,?,?,?,?)", (member, label, _sha(s), stamp(), later(days=days), scope, int(projects is not None))).lastrowid
        assert tid
        for p in dict.fromkeys(projects or ()):
            if not seen(db, Actor(member, "web"), p):
                raise Refused("그런 프로젝트가 없습니다.")
            db.execute("INSERT INTO token_spaces VALUES(?,?)", (tid, p))
        log(db, Actor(member, "web"), "token_issue", "token", tid, note=f"{label} ({SCOPES[scope]})")
    return s


def revoke(store: Store, member: int, tid: int) -> None:
    with store.write() as db:
        r = db.execute("UPDATE tokens SET revoked=? WHERE id=? AND member=? AND revoked IS NULL RETURNING label", (stamp(), tid, member)).fetchone()
        if not r:
            raise Refused("끊을 토큰이 없습니다.")
        log(db, Actor(member, "web"), "token_revoke", "token", tid, note=r["label"])


def tokens(store: Store, member: int) -> list[dict[str, Any]]:
    with store.read() as db:
        return [{**dict(r), "live": r["revoked"] is None and r["expires"] > stamp(), "projects": [
            x["name"] for x in db.execute("SELECT s.name FROM token_spaces t JOIN spaces s ON s.id=t.space JOIN reach z ON z.space=s.id AND z.member=? WHERE t.token=? ORDER BY s.name", (member, r["id"]))]} for r in db.execute("SELECT * FROM tokens WHERE member=? ORDER BY id DESC", (member,))]


def verify(store: Store, token: str) -> Actor | None:
    """부를 때마다 본다. 끊거나 사람을 끄면 바로 막힌다."""
    if not token.startswith(PREFIX):
        return None
    with store.read() as db:
        r = db.execute("SELECT t.id, t.label, t.member, t.scope, t.limited, t.last_used FROM tokens t JOIN members m ON m.id=t.member WHERE t.hash=? AND t.revoked IS NULL AND t.expires>? AND m.active=1",
                       (_sha(token), stamp())).fetchone()
    if not r:
        return None
    if not r["last_used"] or r["last_used"] < later(minutes=-10):
        with store.write() as db:
            db.execute("UPDATE tokens SET last_used=? WHERE id=?", (stamp(), r["id"]))
    return Actor(r["member"], "mcp", r["label"], r["scope"] != "write", r["id"] if r["limited"] else 0)
