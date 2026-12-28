"""작업 인계: 올리기 · 목록 · 읽기 · 가져가기. 한 인계는 한 사람만 가져간다."""
from __future__ import annotations

import sqlite3
from typing import Any

from .store import Actor, Refused, Store, move, name_key, stamp, text_field

FIELDS = {"goal": "목표", "done": "한 일", "failed": "실패한 것", "decided": "정한 것", "remaining": "남은 일"}
STATUS = {"open": "가져갈 수 있음", "claimed": "가져감", "withdrawn": "거둠"}
EMPTY = {"status": "withdrawn", "claimed_by": None, "claimed_client": None, "claimed_at": None}
_ROW = "SELECT h.*, m.name AS author, c.name AS taker FROM handovers h JOIN members m ON m.id=h.member LEFT JOIN members c ON c.id=h.claimed_by "


def brief(r: sqlite3.Row) -> dict[str, Any]:
    out = {"id": f"H-{r['id']}", "project": r["project"], "summary": r["summary"], "status": STATUS[r["status"]], "by": r["author"], "posted": r["created"][:10]}
    if r["taker"]:
        out["claimed_by"] = r["taker"]
    return out


def whole(r: sqlite3.Row) -> dict[str, Any]:
    return {**brief(r), **{k: r[k] for k in FIELDS}, "masked": r["masked"]}


def _row(db: sqlite3.Connection, hid: int) -> sqlite3.Row:
    r = db.execute(_ROW + "WHERE h.id=?", (hid,)).fetchone()
    if not r:
        raise Refused(f"H-{hid} 가 없습니다.")
    return r  # type: ignore[no-any-return]


def post(store: Store, who: Actor, summary: str, project: str = "", **parts: str) -> dict[str, Any]:
    assert who.member and set(parts) == set(FIELDS)
    summary, hits = text_field("한 줄 요약(summary)", summary, 160, one_line=True)
    project, n = text_field("프로젝트", project, 40, one_line=True, empty=True)
    hits += n
    for k, label in FIELDS.items():
        parts[k], n = text_field(f"{label}({k})", parts[k], 10_000)
        hits += n
    cols = ["project", "summary", *FIELDS]
    vals = [project, summary, *(parts[k] for k in FIELDS)]
    with store.write() as db:
        same = db.execute(f"SELECT id FROM handovers WHERE status='open' AND member=? AND {' AND '.join(c + '=?' for c in cols)}", (who.member, *vals)).fetchone()
        if same:                                               # 연결이 끊겨 두 번 보낸 것. 두 건이 되면 두 사람이 같은 일을 가져간다
            return {"id": f"H-{same['id']}", "changed": False, "message": "같은 인계가 이미 올라가 있어 새로 올리지 않았습니다."}
        hid = db.execute(f"INSERT INTO handovers({','.join(cols)},member,client,created,masked,status) VALUES({','.join('?' * len(cols))},?,?,?,?,'withdrawn')",
                         (*vals, who.member, who.client, stamp(), hits)).lastrowid
        assert hid
        move(db, who, "post", "handover", hid, {"status": "open"}, before=EMPTY)
        return {"id": f"H-{hid}", "changed": True, "masked": hits, "message": "인계를 올렸습니다. 한 사람만 가져갈 수 있습니다."
                + (f" 비밀값이나 개인정보로 보이는 {hits}곳을 가리고 저장했습니다." if hits else "")}


def listing(store: Store, status: str = "open", project: str = "", limit: int = 20, offset: int = 0) -> dict[str, Any]:
    if status not in ("open", "claimed", "all"):
        raise Refused("status 는 open, claimed, all 중 하나입니다.")
    with store.read() as db:
        rows = db.execute(_ROW + "WHERE h.status<>'withdrawn' AND (?='all' OR h.status=?) ORDER BY h.id DESC", (status, status)).fetchall()
    rows = [r for r in rows if not project.strip() or name_key(r["project"]) == name_key(project)]
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"total": len(rows), "items": [brief(r) for r in rows[offset:offset + limit]]}
    if offset + limit < len(rows):
        out["next_offset"] = offset + limit
    return out


def read(store: Store, hid: int) -> dict[str, Any]:
    with store.read() as db:
        return whole(_row(db, hid))


def claim(store: Store, who: Actor, hid: int) -> dict[str, Any]:
    """먼저 온 한 사람만 가져간다. 같은 사람이 다시 부르면 같은 내용을 준다."""
    assert who.member
    with store.write() as db:
        r = _row(db, hid)
        if r["status"] == "withdrawn":
            raise Refused(f"H-{hid} 는 올린 것을 거둔 인계라 가져갈 수 없습니다.")
        if r["status"] == "claimed" and r["claimed_by"] != who.member:
            raise Refused(f"H-{hid} 는 이미 {r['taker']} 님이 가져갔습니다. 다른 인계를 고르거나 {r['taker']} 님과 이야기하세요.")
        if r["status"] == "open":
            move(db, who, "claim", "handover", hid, {"status": "claimed", "claimed_by": who.member, "claimed_client": who.client, "claimed_at": stamp()})
            return {**whole(_row(db, hid)), "message": "가져왔습니다. 이제 이 일은 이 사용자의 것입니다."}
        return {**whole(r), "message": "이미 이 사용자가 가져간 인계입니다."}
