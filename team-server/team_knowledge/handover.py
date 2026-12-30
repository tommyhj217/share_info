"""작업 인계: 올리기 · 목록 · 읽기 · 가져가기 · 본인이 지우기. 한 인계는 한 사람만 가져간다."""
from __future__ import annotations

import sqlite3
from typing import Any

from . import access
from .store import Actor, Refused, Store, log, move, name_key, stamp, text_field

FIELDS = {"goal": "목표", "done": "한 일", "failed": "실패한 것", "decided": "정한 것", "remaining": "남은 일"}
STATUS = {"open": "가져갈 수 있음", "claimed": "가져감", "withdrawn": "거둠"}
EMPTY = {"status": "withdrawn", "claimed_by": None, "claimed_client": None, "claimed_at": None}
_ROW = "SELECT h.*, m.name AS author, c.name AS taker FROM handovers h JOIN members m ON m.id=h.member LEFT JOIN members c ON c.id=h.claimed_by "


def brief(r: sqlite3.Row) -> dict[str, Any]:
    out = {"id": f"H-{r['id']}", "project": r["project"], "summary": r["summary"], "status": STATUS[r["status"]], "by": r["author"], "posted": r["created"][:10], "ai": " · ".join(x for x in (r["app"], r["client"]) if x), "at": r["created"], "check": "확인 전"}
    if r["taker"]:
        out["claimed_by"] = r["taker"]
    if r["sensitive"]:                                         # 사람에게만 나가는 줄. 에이전트에게는 이 인계가 아예 없다
        out["sensitive"] = True
    return out


def whole(r: sqlite3.Row) -> dict[str, Any]:
    return {**brief(r), **{k: r[k] for k in FIELDS}, "masked": r["masked"]}


def _seen(who: Actor) -> str:
    """이 사람이나 에이전트에게 보이는 인계만. 새 인계는 그 프로젝트의 구성원만 보고, 프로젝트를 적지 않은 새 인계는 올린 사람만 본다."""
    return access.row(who, "h", "h.member") + ("" if who.person else " AND h.sensitive=0")


def _row(db: sqlite3.Connection, who: Actor, hid: int, write: bool = False) -> sqlite3.Row:
    r = db.execute(_ROW + f"WHERE h.id=? AND h.gone=0 AND {_seen(who)}", (hid,)).fetchone()
    if not r:
        raise Refused(f"H-{hid} 가 없습니다.")
    if write:
        access.need(db, who, r["space"])
    return r  # type: ignore[no-any-return]


def post(store: Store, who: Actor, summary: str, project: str = "", task: str = "", **parts: str) -> dict[str, Any]:
    assert who.member and set(parts) == set(FIELDS)
    summary, hits = text_field("한 줄 요약(summary)", summary, 160, one_line=True)
    project, n = text_field("프로젝트", project, 40, one_line=True, empty=True)
    hits += n
    for k, label in FIELDS.items():
        parts[k], n = text_field(f"{label}({k})", parts[k], 10_000)
        hits += n
    from . import tasks
    from .knowledge import ref
    with store.write() as db:
        tid = tasks.linkable(db, who, ref(task, "W")) if task.strip() else None
        space = access.named(db, who, project)["id"] if project else None
        linked = db.execute("SELECT x.space, x.project FROM tasks t JOIN task_texts x ON x.id=t.text WHERE t.id=?", (tid,)).fetchone() if tid else None
        if linked and linked["space"] and space != linked["space"]:
            if space:
                raise Refused(f"W-{tid} 는 다른 프로젝트({linked['project']})의 할 일입니다. 같은 프로젝트로 올리거나 task 를 비워 주세요.")
            space = linked["space"]
        if who.token and not space:
            raise Refused("볼 프로젝트를 정해 둔 토큰입니다. project 를 적어 주세요.")
        access.need(db, who, space, new=True)
        if space:
            project = db.execute("SELECT name FROM spaces WHERE id=?", (space,)).fetchone()["name"]
        cols = ["project", "summary", *FIELDS]
        vals = [project, summary, *(parts[k] for k in FIELDS)]
        same = db.execute(f"SELECT id FROM handovers WHERE status='open' AND member=? AND task IS ? AND space IS ? AND {' AND '.join(c + '=?' for c in cols)}", (who.member, tid, space, *vals)).fetchone()
        if same:                                               # 연결이 끊겨 두 번 보낸 것. 두 건이 되면 두 사람이 같은 일을 가져간다
            return {"id": f"H-{same['id']}", "changed": False, "message": "같은 인계가 이미 올라가 있어 새로 올리지 않았습니다."}
        hid = db.execute(f"INSERT INTO handovers({','.join(cols)},space,task,member,client,app,created,masked,status) VALUES({','.join('?' * len(cols))},?,?,?,?,?,?,?,'withdrawn')",
                         (*vals, space, tid, who.member, who.client, who.app, stamp(), hits)).lastrowid
        assert hid
        move(db, who, "post", "handover", hid, EMPTY, {"status": "open"})
        return {"id": f"H-{hid}", "changed": True, "masked": hits, "message": ("인계를 올렸습니다. 이 프로젝트의 구성원만 보고, 한 사람만 가져갈 수 있습니다." if space else
                                                                            "인계를 올렸습니다. 프로젝트를 적지 않아 이 사용자만 봅니다. 다른 사람이 이어받게 하려면 project 를 적어 다시 올리세요.") + (f" 가져간 사람이 W-{tid} 의 담당자가 됩니다." if tid else "")
                + (f" 비밀값이나 개인정보로 보이는 {hits}곳을 가리고 저장했습니다." if hits else "")}


def listing(store: Store, who: Actor, status: str = "open", project: str = "", limit: int = 20, offset: int = 0) -> dict[str, Any]:
    if status not in ("open", "claimed", "all"):
        raise Refused("status 는 open, claimed, all 중 하나입니다.")
    with store.read() as db:
        rows = db.execute(_ROW + f"WHERE h.status<>'withdrawn' AND {_seen(who)} AND (?='all' OR h.status=?) ORDER BY h.id DESC", (status, status)).fetchall()
        at = access.find(db, who, project) if project.strip() else None
    rows = [r for r in rows if not project.strip() or (r["space"] == at["id"] if at else r["space"] is None and name_key(r["project"]) == name_key(project))]
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"total": len(rows), "items": [brief(r) for r in rows[offset:offset + limit]]}
    if offset + limit < len(rows):
        out["next_offset"] = offset + limit
    return out


def read(store: Store, who: Actor, hid: int) -> dict[str, Any]:
    with store.read() as db:
        return _linked(db, who, _row(db, who, hid))


def owned(store: Store, who: Actor, hid: int) -> dict[str, Any] | None:
    """본인이 올린 것이면 지우기 전에 알려 줄 것. 남의 것이면 None."""
    with store.read() as db:
        r = _row(db, who, hid)
        if r["member"] != who.member:
            return None
        made = db.execute("SELECT target FROM changes WHERE kind='task' AND action='task_add' AND note=?", (f"H-{hid} 로 만듦",)).fetchone()
        return {"taker": r["taker"] if r["claimed_by"] != who.member else "", "made": made["target"] if made else 0}


def discard(store: Store, who: Actor, hid: int) -> None:
    """올린 본인이 글을 지운다. 되돌릴 수 없다. 번호와 지웠다는 기록만 남고, 누가 가져갔는지도 비운다."""
    if not who.person:
        raise Refused("지우기는 사람이 웹 화면에서만 합니다.")
    with store.write() as db:
        if _row(db, who, hid)["member"] != who.member:
            raise Refused("인계는 올린 본인만 지울 수 있습니다.")
        db.execute(f"UPDATE handovers SET project='', summary='', {', '.join(k + '=' + chr(39) * 2 for k in FIELDS)}, client='', app='', masked=0, task=NULL, status='withdrawn', claimed_by=NULL, claimed_client=NULL, "
                   "claimed_at=NULL, gone=1 WHERE id=?", (hid,))
        log(db, who, "discard", "handover", hid)


def _linked(db: sqlite3.Connection, who: Actor, r: sqlite3.Row) -> dict[str, Any]:
    """이어진 할 일의 번호는 볼 수 있을 때만 붙인다."""
    from .tasks import seen_link
    tid = seen_link(db, who, r["task"])
    return {**whole(r), **({"task": f"W-{tid}"} if tid else {})}


def alerts(store: Store, who: Actor) -> dict[int, list[dict[str, Any]]]:
    """보이는 인계 가운데 민감한 글의 이름이 든 것. 사람이 보고 숨길지 정한다."""
    from .knowledge import mentions
    with store.read() as db:
        rows = db.execute(f"SELECT * FROM handovers h WHERE status<>'withdrawn' AND sensitive=0 AND {_seen(who)}").fetchall()
        got = {r["id"]: mentions(db, who, " ".join([r["project"], r["summary"], *(r[k] for k in FIELDS)])) for r in rows}
    return {k: v for k, v in got.items() if v}


def claim(store: Store, who: Actor, hid: int) -> dict[str, Any]:
    """먼저 온 한 사람만 가져간다. 같은 사람이 다시 부르면 같은 내용을 준다."""
    assert who.member
    from .tasks import take
    with store.write() as db:
        r = _row(db, who, hid, write=True)
        if r["status"] == "withdrawn":
            raise Refused(f"H-{hid} 는 올린 것을 거둔 인계라 가져갈 수 없습니다.")
        if r["status"] == "claimed" and r["claimed_by"] != who.member:
            raise Refused(f"H-{hid} 는 이미 {r['taker']} 님이 가져갔습니다. 다른 인계를 고르거나 {r['taker']} 님과 이야기하세요.")
        if r["status"] == "open":
            move(db, who, "claim", "handover", hid, {k: r[k] for k in EMPTY}, {"status": "claimed", "claimed_by": who.member, "claimed_client": who.client, "claimed_at": stamp()})
            if r["task"]:
                take(db, who, r["task"], hid)                  # 바로 다음 줄이어야 되돌릴 때 함께 돌아간다
            got = _linked(db, who, _row(db, who, hid))
            return {**got, "message": "가져왔습니다. 이제 이 일은 이 사용자의 것입니다." + (f" {got['task']} 의 담당자도 이 사용자입니다." if "task" in got else "")}
        return {**_linked(db, who, r), "message": "이미 이 사용자가 가져간 인계입니다."}
