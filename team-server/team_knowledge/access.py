"""프로젝트와 구성원. 누가 어느 프로젝트를 볼 수 있는지는 모두 여기서 정한다.

- 새 프로젝트는 만든 사람만 본다. 다른 사람은 관리하는 사람이 웹에서 구성원으로 더해야 보인다.
- 구성원과 권한은 사람이 웹(또는 서버 관리자가 서버의 명령)에서만 바꾼다. 도구에도 /api 에도 그런 길이 없다.
- 볼 수 있는지는 부를 때마다 저장된 표에서 새로 본다. 토큰이나 세션에 권한을 담아 두지 않으므로, 제거하면 쓰던 토큰도 바로 막힌다.
- 볼 수 없는 것은 없는 것과 똑같이 답한다. 목록, 찾기, 건수, 번호, 변경 기록, 겹친 이름 어디에서도 있다는 것이 드러나지 않는다.
- 권한이 생기기 전부터 있던 프로젝트(open)는 그때까지의 글만 전처럼 모두 본다. 그 뒤에 새로 생긴 글(members_only)은 구성원만 본다.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from .store import Actor, Refused, Store, log, name_key, stamp, text_field

ROLES = {"read": "읽기만", "write": "읽고 쓰기", "manage": "관리"}
NONE = "none"                                                  # 사람이 제거했다는 표시. 전부터 열려 있던 프로젝트에서도 막힌다
TWIN = "\x1f"                                                  # 볼 수 없는 프로젝트와 이름이 같을 때 이름 열쇠에 붙인다. 받은 글에서는 제어 문자를 빼므로 겹칠 수 없다


# ---- SQL 조건 (모든 조회가 이것을 붙인다)
def can(who: Actor, space: str, only: str = "0") -> str:
    """who 가 space(공간 번호가 든 칸)를 볼 수 있나. only(칸이나 0·1)가 1이면 사람이 더한 구성원만."""
    if who.member is None:
        return "0"
    sql = f"EXISTS(SELECT 1 FROM reach z WHERE z.space={space} AND z.member={int(who.member)} AND z.added>={only})"
    if who.token:                                              # 볼 프로젝트를 정해 둔 토큰
        sql += f" AND EXISTS(SELECT 1 FROM spaces q WHERE q.id={space} AND (q.kind<>'project' OR q.id IN (SELECT space FROM token_spaces WHERE token={int(who.token)})))"
    return f"({sql})"


def row(who: Actor, t: str, owner: str = "", space: str = "") -> str:
    """space 와 members_only 칸이 있는 표 t 의 줄을 볼 수 있나. 프로젝트가 없는 줄은, 전부터 있던 것은 모두, 새것은 쓴 사람(owner)만."""
    space = space or t + ".space"
    if who.member is None:
        return "0"
    alone = "0" if who.token else f"({t}.members_only=0" + (f" OR {owner}={int(who.member)}" if owner else "") + ")"
    return f"(CASE WHEN {space} IS NULL THEN {alone} ELSE {can(who, space, t + '.members_only')} END)"


# ---- 프로젝트 찾기와 만들기
def seen(db: sqlite3.Connection, who: Actor, space: int) -> bool:
    return bool(db.execute(f"SELECT 1 FROM spaces s WHERE s.id=? AND {can(who, 's.id')}", (space,)).fetchone())


def find(db: sqlite3.Connection, who: Actor, name: str) -> sqlite3.Row | None:
    """이름이나 P-번호로. 볼 수 있는 것에서만 찾는다."""
    m = re.fullmatch(r"\s*P-(\d{1,9})\s*", name, re.I)
    k = name_key(name)
    where, args = ("s.id=?", (int(m[1]),)) if m else ("(s.name_key=? OR substr(s.name_key,1,?)=?)", (k, len(k) + 1, k + TWIN))
    got = db.execute(f"SELECT s.* FROM spaces s WHERE s.kind='project' AND {where} AND {can(who, 's.id')} ORDER BY s.id", args).fetchall()
    if len(got) > 1:
        raise Refused("같은 이름의 프로젝트가 여럿 보입니다: " + ", ".join(f"P-{r['id']}" for r in got) + ". 이름 대신 번호로 적어 주세요.")
    return got[0] if got else None


def named(db: sqlite3.Connection, who: Actor, name: str) -> sqlite3.Row:
    """있어야 하는 프로젝트. 짐작해서 새로 만들지 않고, 보이는 것 가운데 비슷한 이름을 알려 준다."""
    if r := find(db, who, name):
        return r
    k = name_key(name)
    near = [f"{r['name']} (P-{r['id']})" for r in db.execute(f"SELECT s.id, s.name FROM spaces s WHERE s.kind='project' AND {can(who, 's.id')} ORDER BY s.name", ())
            if len(k) > 1 and (k in name_key(r["name"]) or name_key(r["name"]) in k)][:3]
    raise Refused("그런 프로젝트가 없습니다." + (f" 비슷한 이름: {', '.join(near)}." if near else "") + " 이름은 project_list 로 봅니다. 새 프로젝트면 사용자에게 확인하고 project_open 을 create=true 로 부르거나, 사용자가 웹에서 만듭니다.")


def need(db: sqlite3.Connection, who: Actor, space: int | None, new: bool = False) -> None:
    """쓰기 전에. new 면 새 글을 더하는 것이라, 전부터 열려 있던 프로젝트에서도 사람이 더한 구성원이어야 한다."""
    if space is None:
        return
    r = db.execute(f"SELECT z.role, z.added FROM reach z WHERE z.space=? AND z.member=? AND {can(who, 'z.space')}", (space, who.member)).fetchone()
    if not r:
        raise Refused("그런 프로젝트가 없습니다.")
    if r["role"] == "read":
        raise Refused("이 프로젝트에서는 읽기만 할 수 있습니다. 쓰려면 프로젝트를 관리하는 사람이 웹의 '프로젝트' 화면에서 권한을 바꿔야 합니다.")
    if new and not r["added"]:
        raise Refused("이 프로젝트에 새로 올리려면 먼저 구성원이어야 합니다. 관리하는 사람(" + (", ".join(managers(db, space)) or "없음. 서버 관리자가 `manage` 명령으로 정함")
                      + ")에게 웹의 '프로젝트' 화면에서 더해 달라고 하세요. 저장한 것은 없습니다.")


def managers(db: sqlite3.Connection, space: int) -> list[str]:
    return [r["name"] for r in db.execute("SELECT m.name FROM access a JOIN members m ON m.id=a.member WHERE a.space=? AND a.role='manage' AND m.active=1 ORDER BY m.name", (space,))]


def create(db: sqlite3.Connection, who: Actor, name: str) -> int:
    """새 프로젝트. 만든 사람만 본다. 볼 수 없는 프로젝트와 이름이 같아도 그대로 만들고, 있다는 것은 알리지 않는다."""
    if who.member is None or who.read_only:
        raise Refused("프로젝트를 만들 수 없습니다.")
    if who.token:
        raise Refused("볼 프로젝트를 정해 둔 토큰으로는 새 프로젝트를 만들 수 없습니다.")
    name = text_field("프로젝트 이름", name, 40, one_line=True)[0]
    if re.fullmatch(r"P-\d+", name, re.I):
        raise Refused("P-번호는 프로젝트 이름으로 쓸 수 없습니다.")
    if r := find(db, who, name):
        raise Refused(f"같은 이름의 프로젝트가 이미 있습니다: P-{r['id']}")
    k = name_key(name)
    n = db.execute("SELECT count(*) FROM spaces WHERE kind='project' AND (name_key=? OR substr(name_key,1,?)=?)", (k, len(k) + 1, k + TWIN)).fetchone()[0]
    sid = db.execute("INSERT INTO spaces(kind,name,name_key,created) VALUES('project',?,?,?)", (name, f"{k}{TWIN}{n}" if n else k, stamp())).lastrowid
    assert sid
    db.execute("INSERT INTO access(space,member,role,by,changed) VALUES(?,?,'manage',?,?)", (sid, who.member, who.member, stamp()))
    log(db, who, "project_add", "project", sid, note=name)
    return sid


# ---- 사람이 웹에서 하는 것
def _person(who: Actor) -> None:
    if not who.person:
        raise Refused("프로젝트의 구성원은 사람이 웹 화면에서만 정합니다.")


def _managed(db: sqlite3.Connection, who: Actor, space: int) -> sqlite3.Row:
    s = db.execute(f"SELECT s.* FROM spaces s WHERE s.id=? AND s.kind='project' AND {can(who, 's.id')}", (space,)).fetchone()
    if not s:
        raise Refused("그런 프로젝트가 없습니다.")
    if not db.execute("SELECT 1 FROM access WHERE space=? AND member=? AND role='manage'", (space, who.member)).fetchone():
        raise Refused("구성원은 이 프로젝트를 관리하는 사람만 바꿉니다.")
    return s  # type: ignore[no-any-return]


def add(store: Store, who: Actor, name: str) -> int:
    _person(who)
    with store.write() as db:
        return create(db, who, name)


def set_role(store: Store, who: Actor, space: int, member: int, role: str) -> None:
    """더하거나, 권한을 바꾸거나, 제거한다. 다음 요청부터 바로 따른다."""
    _person(who)
    if role not in (*ROLES, NONE):
        raise Refused("권한을 골라 주세요.")
    with store.write() as db:
        _managed(db, who, space)
        _set(db, who, space, member, role)


def _set(db: sqlite3.Connection, who: Actor, space: int, member: int, role: str) -> None:
    m = db.execute("SELECT name, active FROM members WHERE id=?", (member,)).fetchone()
    if not m or not m["active"] and role != NONE:
        raise Refused("그런 팀원이 없거나 꺼 둔 사람입니다.")
    old = db.execute("SELECT role FROM access WHERE space=? AND member=?", (space, member)).fetchone()
    if (old["role"] if old else "") == role:
        return
    if old and old["role"] == "manage" and role != "manage" and not db.execute(
            "SELECT 1 FROM access a JOIN members m ON m.id=a.member WHERE a.space=? AND a.role='manage' AND a.member<>? AND m.active=1", (space, member)).fetchone():
        raise Refused("관리하는 사람이 한 명은 있어야 합니다. 다른 사람을 먼저 관리로 바꿔 주세요.")
    db.execute("INSERT INTO access(space,member,role,by,changed) VALUES(?,?,?,?,?) ON CONFLICT(space,member) DO UPDATE SET role=excluded.role, by=excluded.by, changed=excluded.changed",
               (space, member, role, who.member, stamp()))
    said = {**ROLES, NONE: "볼 수 없음"}
    log(db, who, "member_remove" if role == NONE else "member_role", "project", space, note=f"{m['name']}: {said[old['role']] if old else '구성원 아님'} → {said[role]}")


def shut(store: Store, who: Actor, space: int) -> None:
    """전부터 열려 있던 프로젝트를 구성원만 보게 닫는다. 다시 열지 않는다."""
    _person(who)
    with store.write() as db:
        if not _managed(db, who, space)["open"]:
            raise Refused("이미 구성원만 보는 프로젝트입니다.")
        db.execute("UPDATE spaces SET open=0 WHERE id=?", (space,))
        log(db, who, "project_shut", "project", space)


def set_summary(store: Store, who: Actor, space: int, on: bool) -> None:
    """이 프로젝트의 끝난 세션을 대화째 받아 AI 로 요약할지. 처음에는 꺼져 있고, 서버 설정에서도 켜야 돈다."""
    _person(who)
    with store.write() as db:
        _managed(db, who, space)
        db.execute("UPDATE spaces SET summary=? WHERE id=?", (int(on), space))
        log(db, who, "summary_on" if on else "summary_off", "project", space)


def rename(store: Store, who: Actor, space: int, name: str) -> None:
    _person(who)
    name = text_field("프로젝트 이름", name, 40, one_line=True)[0]
    if re.fullmatch(r"P-\d+", name, re.I):
        raise Refused("P-번호는 프로젝트 이름으로 쓸 수 없습니다.")
    with store.write() as db:
        s = _managed(db, who, space)
        if s["name"] == name:
            return
        k = name_key(name)
        if k != s["name_key"].partition(TWIN)[0]:
            if r := find(db, who, name):
                raise Refused(f"같은 이름의 프로젝트가 이미 있습니다: P-{r['id']}")
            k = f"{k}{TWIN}{space}r" if db.execute("SELECT 1 FROM spaces WHERE kind='project' AND name_key=?", (k,)).fetchone() else k
        else:
            k = s["name_key"]
        db.execute("UPDATE spaces SET name=?, name_key=? WHERE id=?", (name, k, space))
        log(db, who, "project_name", "project", space, note=f"{s['name']} → {name}")


def appoint(store: Store, name: str, project: int) -> str:
    """서버 관리자만, 서버의 명령으로. 관리하던 사람이 없어졌을 때 새로 정한다."""
    from .members import SERVER, _find
    with store.write() as db:
        m = _find(db, name)
        s = db.execute("SELECT name FROM spaces WHERE id=? AND kind='project'", (project,)).fetchone()
        if not s:
            raise Refused(f"P-{project} 가 없습니다.")
        _set(db, SERVER, project, m["id"], "manage")
        return f"{m['name']} 님이 {s['name']} (P-{project}) 을(를) 관리합니다."


# ---- 보기
def listing(store: Store, who: Actor, query: str = "") -> list[dict[str, Any]]:
    k = name_key(query)
    with store.read() as db:
        got = [dict(r) for r in db.execute(
            f"SELECT s.id, s.name, s.open, z.role, z.added, (SELECT count(*) FROM access a JOIN members m ON m.id=a.member WHERE a.space=s.id AND a.role<>'none' AND m.active=1) AS people "
            f"FROM spaces s JOIN reach z ON z.space=s.id AND z.member=? WHERE s.kind='project' AND {can(who, 's.id')} ORDER BY s.name, s.id", (who.member,))]
    return [r for r in got if k in name_key(r["name"]) or query.strip().upper() == f"P-{r['id']}"]


def names(store: Store, who: Actor) -> list[str]:
    """화면에서 고를 프로젝트 이름. 같은 이름이 둘 보이면 번호로."""
    got = listing(store, who)
    keys = [name_key(r["name"]) for r in got]
    return [r["name"] if keys.count(name_key(r["name"])) == 1 else f"P-{r['id']}" for r in got]


def page(store: Store, who: Actor, space: int) -> dict[str, Any]:
    with store.read() as db:
        s = db.execute(f"SELECT s.*, z.role, z.added FROM spaces s JOIN reach z ON z.space=s.id AND z.member=? WHERE s.id=? AND s.kind='project' AND {can(who, 's.id')}", (who.member, space)).fetchone()
        if not s:
            raise Refused("그런 프로젝트가 없습니다.")
        people = [dict(r) for r in db.execute(
            "SELECT m.id, m.name, m.active, a.role, a.changed, b.name AS by, EXISTS(SELECT 1 FROM wrote w WHERE w.space=:s AND w.member=m.id) AS wrote "
            "FROM members m LEFT JOIN access a ON a.member=m.id AND a.space=:s LEFT JOIN members b ON b.id=a.by WHERE m.active=1 OR a.role<>'none' ORDER BY m.name", {"s": space})]
        return {"id": space, "name": s["name"], "open": s["open"], "summary": s["summary"], "role": s["role"] if s["added"] else "", "manage": s["added"] and s["role"] == "manage",
                "inside": [p for p in people if p["role"] and p["role"] != NONE], "outside": [p for p in people if not p["role"] or p["role"] == NONE]}


def reachable(db: sqlite3.Connection, member: int, space: int | None, only: int = 0) -> bool:
    """남에게 맡길 때, 그 사람이 볼 수 있는 일인가."""
    return space is None or bool(db.execute("SELECT 1 FROM reach WHERE space=? AND member=? AND added>=?", (space, member, only)).fetchone())
