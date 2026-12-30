"""할 일과 '오늘'.

- 담당자 · 마감일 · 상태는 할 일에만 있다. 인계는 할 일에 붙고, PC 의 작업은 W-번호만 적는다.
- 에이전트는 새 일을 제안하고, 토큰 주인이 담당인 일에 보고만 한다. 상태 · 담당자 · 마감일은 사람이 웹에서 바꾼다.
  예외는 하나: 인계를 가져가면 이어진 할 일의 담당자도 가져간 사람이 된다 (handover.claim 이 take 를 부른다).
- 남에게 맡긴 일은 그 사람이 받기를 눌러야 담당자가 된다. 그 전에는 '맡김, 받기 전' 이고 담당자는 그대로다.
- 에이전트가 '다 했다' 고 보고해도 끝난 것이 아니다. 사람이 확인하기 전까지 '다 했다고 함' 으로만 보인다.
- 빠른 메모는 쓴 사람만 본다. 남의 화면 · 변경 기록 · 에이전트 어디에도 나오지 않는다.
- 제목과 내용은 고칠 때마다 새 줄(task_texts)로 남긴다. 변경 기록에는 그 번호만 적힌다.
"""
from __future__ import annotations

import calendar as cal
import json
import sqlite3
from datetime import date, datetime, time, timedelta
from typing import Any

from . import access, decisions, handover, knowledge
from .backup import KST
from .store import Actor, Refused, Store, log, move, name_key, stamp, text_field

STATE = {"todo": "할 일", "doing": "하는 중", "blocked": "막힘", "done": "끝", "dropped": "그만둠", "proposed": "제안(확인 전)", "refused": "받지 않음"}
OPEN = ("todo", "doing", "blocked")
PRIORITY = {1: "먼저", 2: "보통", 3: "나중"}
REPORT = {"progress": "진행", "blocked": "막힘", "done": "다 했다고 함", "more": "덜 됨", "returned": "돌려줌", "refused": "받지 않음"}
CLAIM = {"done": "다 했다고 함", "blocked": "막혔다고 함"}            # 에이전트가 말했고 사람이 아직 보지 않은 것
TITLE, BODY, NOTE, MEMO = 120, 10_000, 2_000, 2_000
_OPEN = "t.state IN ('todo','doing','blocked')"
_ROW = ("SELECT t.*, x.title, x.body, x.project, x.space, x.source, x.masked, m.name AS author, o.name AS owner_name, "
        "(x.space IS NULL AND o.active OR EXISTS(SELECT 1 FROM reach y WHERE y.space=x.space AND y.member=t.owner AND y.added>=t.members_only)) AS owner_on, f.name AS offered_name, g.name AS giver, "
        "r.kind AS claim, r.text AS claim_text, r.id AS claim_id FROM tasks t JOIN task_texts x ON x.id=t.text JOIN members m ON m.id=t.member LEFT JOIN members o ON o.id=t.owner "
        "LEFT JOIN members f ON f.id=t.offered LEFT JOIN members g ON g.id=t.offered_by "
        "LEFT JOIN reports r ON r.id=(SELECT max(id) FROM reports WHERE task=t.id AND gone=0 AND (via='mcp' OR kind='more')) AND r.id>t.seen AND r.kind IN ('done','blocked') AND " + _OPEN + " ")


def today() -> date:
    """하루는 한국 시간 0시에 바뀐다."""
    return datetime.now(KST).date()


def day(s: str) -> str | None:
    """마감일. 비우면 없음."""
    s = s.strip()
    if not s:
        return None
    try:
        d = date.fromisoformat(s)
    except ValueError:
        d = None
    if not d or len(s) != 10 or not 2000 <= d.year < 2100:
        raise Refused("마감일은 2026-12-31 처럼 적어 주세요.")
    return s


# ---- 확인 결과
def _clock(s: str) -> str:
    return f"{datetime.fromisoformat(s).astimezone(KST):%m-%d %H:%M}"


def _judge(v: sqlite3.Row) -> dict[str, Any]:
    """PC 가 보낸 확인 결과를 사람이 읽을 말로. 하나라도 모자라면 무엇이 모자란지를 앞에 적는다."""
    items, cautions = json.loads(v["items"]), json.loads(v["cautions"])
    ran = [i for i in items if i["how"] == "run"]
    look = ran or items                                            # share-info 가 직접 돌린 것이 있으면 그것으로 본다
    bad, old = [i["name"] for i in look if i["result"] != "pass"], [i["name"] for i in look if i["same"] is not True]
    good = False
    if not items:
        head = "돌린 확인이 기록에 없습니다. 에이전트의 말뿐입니다."
    elif bad:
        head = f"통과했다고 볼 수 없는 확인이 있습니다: {', '.join(bad)}"
    elif old:
        head = f"통과한 뒤 코드가 바뀌었거나 지금 코드와 같은지 모르는 확인이 있습니다: {', '.join(old)}"
    elif not ran:
        head = "에이전트가 스스로 돌린 확인만 통과했습니다. share-info 가 직접 돌린 것은 없습니다."
    elif v["dirty"] is None or v["dirty"]:
        head = "확인은 통과했지만 " + ("커밋하지 않은 변경이 있습니다." if v["dirty"] else "커밋한 코드와 같은지 모릅니다.")
    elif cautions:
        head = "확인은 통과했지만 사람이 볼 것이 있습니다."
    else:
        good, head = True, f"확인 {len(ran)}개가 커밋 {v['commit_id']} 에서 모두 통과했습니다."
    lines = []
    for i in items:
        if i["result"] == "none":
            lines.append(f"{i['name']}: 아직 돌리지 않음")
            continue
        text = {"pass": "통과", "fail": "실패", "unknown": "결과 모름"}[i["result"]] + (f", 시험 {i['tests']}개" if i["tests"] is not None else "")
        by = "share-info 가 직접 돌림" if i["how"] == "run" else "에이전트가 돌린 것" + (", 일부만 골라서" if i["part"] else "")
        lines.append(f"{i['name']}: {text} ({by}, {_clock(i['at'])}" + (f", 커밋 {i['commit']}" if i["commit"] else "") + ")" + ("" if i["same"] else " · 그 뒤 코드가 바뀜" if i["same"] is False else " · 지금 코드와 같은지 모름"))
    lines += [f"주의: {c}" for c in cautions]
    return {"good": good, "head": head, "lines": lines,
            "foot": f"{v['project']} · 보고할 때의 커밋 {v['commit_id'] or '없음'} · {_clock(v['at'])}"}


def _proof(db: sqlite3.Connection, rid: int) -> dict[str, Any] | None:
    v = db.execute("SELECT v.*, s.name AS project FROM evidence v JOIN spaces s ON s.id=v.space WHERE v.report=? ORDER BY v.at DESC, v.id DESC LIMIT 1", (rid,)).fetchone()
    return _judge(v) if v else None


def attach(store: Store, who: Actor, rid: int, key: str, at: str, commit: str, dirty: bool | None, items: list[dict[str, Any]], cautions: list[str]) -> dict[str, Any]:
    """본인의 에이전트가 '다 했다' 고 한 보고에 확인 결과를 붙인다. 할 일의 상태는 바꾸지 않는다."""
    with store.write() as db:
        r = db.execute("SELECT task FROM reports WHERE id=? AND member=? AND via='mcp' AND kind='done'", (rid, who.member)).fetchone()
        if not r or not db.execute(_ROW + f"WHERE t.id=? AND {_seen(who)}", (r["task"],)).fetchone():
            raise Refused(f"R-{rid} 라는, 이 사용자의 에이전트가 다 했다고 한 보고가 없습니다.")
        space = decisions.space_of(db, who, key)
        if not db.execute("SELECT 1 FROM evidence WHERE report=? AND at=?", (rid, at)).fetchone():       # 답이 끊겨 다시 보낸 것
            db.execute("INSERT INTO evidence(report,space,member,client,at,created,commit_id,dirty,items,cautions) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (rid, space, who.member, who.client, at, stamp(), commit, None if dirty is None else int(dirty), json.dumps(items, ensure_ascii=False), json.dumps(cautions, ensure_ascii=False)))
            log(db, who, "evidence", "report", rid, note=f"W-{r['task']}")
        return {"id": f"W-{r['task']}"}


# ---- 보기
def _seen(who: Actor) -> str:
    """project 는 글(x)에 있다. 전부터 있던 할 일과 프로젝트가 없는 할 일은 전처럼 모두, 프로젝트를 적은 새 할 일은 그 구성원만."""
    return f"t.state<>'withdrawn' AND {access.row(who, 't', 't.member', 'x.space')}" + ("" if who.person else " AND t.sensitive=0")


def _one(db: sqlite3.Connection, who: Actor, tid: int, write: bool = False) -> sqlite3.Row:
    r = db.execute(_ROW + f"WHERE t.id=? AND {_seen(who)}", (tid,)).fetchone()
    if not r:
        raise Refused(f"W-{tid} 가 없습니다.")
    if write:
        access.need(db, who, r["space"])
    return r  # type: ignore[no-any-return]


def brief(r: sqlite3.Row, now: date) -> dict[str, Any]:
    out: dict[str, Any] = {"id": f"W-{r['id']}", "title": r["title"], "state": STATE[r["state"]], "priority": PRIORITY[r["priority"]], "project": r["project"], "owner": r["owner_name"] or ""}
    if r["due"]:
        out["due"] = r["due"]
        left = (date.fromisoformat(r["due"]) - now).days
        if r["state"] in OPEN and left <= 0:
            out["when"] = "오늘까지" if left == 0 else f"{-left}일 늦음"
    if r["state"] == "proposed":
        out |= {"suggested_owner": r["offered_name"]} if r["offered"] else {}
    elif r["offered"]:
        out["offered_to"] = f"{r['offered_name']} (맡김, 받기 전)"
    if r["claim"]:
        out["reported"] = CLAIM[r["claim"]]
    return out


def _full(r: sqlite3.Row, now: date) -> dict[str, Any]:
    """사람 화면에 쓰는 꼴."""
    return {**brief(r, now), "tid": r["id"], "raw": r["state"], "due": r["due"] or "", "late": bool(r["due"] and r["state"] in OPEN and r["due"] < now.isoformat()), "is_today": r["due"] == now.isoformat() and r["state"] in OPEN,
            "claim": r["claim"] or "", "claim_text": r["claim_text"] or "", "sensitive": r["sensitive"], "owner_off": bool(r["owner"]) and not r["owner_on"], "offered": r["offered_name"] or "", "giver": r["giver"] or "",
            "author": r["author"], "client": r["client"], "created": r["created"], "when": brief(r, now).get("when", "")}


def _order(r: sqlite3.Row) -> tuple[Any, ...]:
    return (r["due"] or "9999", r["priority"], r["id"])


def _rows(db: sqlite3.Connection, who: Actor, where: str, *args: Any) -> list[sqlite3.Row]:
    return sorted(db.execute(_ROW + f"WHERE {_seen(who)} AND {where}", args), key=_order)


def _find(db: sqlite3.Connection, who: Actor, rows: list[sqlite3.Row], query: str, project: str) -> list[sqlite3.Row]:
    words = [w for w in map(name_key, query.split()) if w][:12]
    at = access.find(db, who, project) if project.strip() else None
    return [r for r in rows if (not project.strip() or (r["space"] == at["id"] if at else r["space"] is None and name_key(r["project"]) == name_key(project)))
            and all(any(f in name_key(" ".join([f"W-{r['id']}", r["title"], r["body"], r["project"]])) for f in knowledge._forms(w)) for w in words)]


def listing(store: Store, who: Actor, query: str = "", state: str = "open", mine: bool = False, project: str = "", limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """에이전트에게 주는 목록. 한 줄씩만."""
    where = {"open": _OPEN, "proposed": "t.state='proposed'", "done": "t.state='done'", "all": "1=1"}.get(state)
    if not where:
        raise Refused("state 는 open, proposed, done, all 중 하나입니다.")
    with store.read() as db:
        rows = _find(db, who, _rows(db, who, where + (" AND t.owner=?" if mine else " AND ?=?"), *((who.member,) if mine else (1, 1))), query, project)
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"today": today().isoformat(), "total": len(rows), "items": [brief(r, today()) for r in rows[offset:offset + limit]]}
    if offset + limit < len(rows):
        out["next_offset"] = offset + limit
    return out


def _reports(db: sqlite3.Connection, tid: int) -> list[dict[str, Any]]:
    return [{**dict(r), "what": REPORT[r["kind"]], "proof": _proof(db, r["id"]) if r["kind"] == "done" and r["via"] == "mcp" else None} for r in db.execute(
        "SELECT r.*, m.name AS by, (SELECT max(seq) FROM changes c WHERE c.kind='report' AND c.target=r.id) AS seq FROM reports r JOIN members m ON m.id=r.member WHERE r.task=? AND r.gone=0 ORDER BY r.id DESC", (tid,))]


def _handovers(db: sqlite3.Connection, who: Actor, tid: int) -> list[dict[str, Any]]:
    return [handover.brief(h) for h in db.execute(handover._ROW + f"WHERE h.task=? AND h.status<>'withdrawn' AND {handover._seen(who)} ORDER BY h.id DESC", (tid,))]


def read(store: Store, who: Actor, tid: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, tid)
        out = {**brief(r, today()), "body": r["body"], "by": r["author"], "created": r["created"][:10],
               "reports": [{"what": x["what"], "text": x["text"], "by": x["by"] + (" 의 에이전트" if x["via"] == "mcp" else ""), "at": x["created"][:10]} | ({"checks": [x["proof"]["head"], *x["proof"]["lines"]]} if x["proof"] else {}) for x in _reports(db, tid)[:20]],
               "handovers": _handovers(db, who, tid)}
        return out | ({"source": r["source"]} if r["source"] else {})


# ---- 에이전트가 하는 것: 제안과 보고
def _text(title: str, body: str, project: str, source: str = "") -> tuple[dict[str, str], int]:
    got = {"title": text_field("제목(title)", title, TITLE, one_line=True), "body": text_field("내용(body)", body, BODY, empty=True),
           "project": text_field("프로젝트", project, 40, one_line=True, empty=True), "source": text_field("나온 곳(source)", source, 300, one_line=True, empty=True)}
    return {k: v[0] for k, v in got.items()}, sum(v[1] for v in got.values())


def _place(db: sqlite3.Connection, who: Actor, t: dict[str, str], new: bool = True) -> int | None:
    """적은 이름의 프로젝트. 이름을 그 프로젝트의 것으로 맞춘다. 비우면 팀 모두가 보는 할 일이다."""
    if not t["project"]:
        if who.token:
            raise Refused("볼 프로젝트를 정해 둔 토큰입니다. project 를 적어 주세요.")
        return None
    s = access.named(db, who, t["project"])
    access.need(db, who, s["id"], new)
    t["project"] = s["name"]
    return int(s["id"])


def _write(db: sqlite3.Connection, who: Actor, tid: int | None, t: dict[str, str], hits: int, space: int | None) -> int:
    xid = db.execute("INSERT INTO task_texts(task,title,body,project,source,member,created,masked,space) VALUES(?,?,?,?,?,?,?,?,?)", (tid, *(t[k] for k in ("title", "body", "project", "source")), who.member, stamp(), hits, space)).lastrowid
    assert xid
    return xid


def _make(db: sqlite3.Connection, who: Actor, t: dict[str, str], hits: int, space: int | None, state: str, action: str, priority: int = 2, due: str | None = None, owner: int | None = None, offered: int | None = None,
          sensitive: int = 0, note: str = "") -> int:
    if priority not in PRIORITY:
        raise Refused("순서는 1(먼저), 2(보통), 3(나중) 중 하나입니다.")
    for m in (owner, offered):
        _can_do(db, m, space)
    xid = _write(db, who, None, t, hits, space)
    tid = db.execute("INSERT INTO tasks(text,state,priority,due,owner,offered,offered_by,member,client,created,sensitive,members_only) VALUES(?,'withdrawn',?,?,?,?,?,?,?,?,?,?)",
                     (xid, priority, due, owner, offered, who.member if offered else None, who.member, who.client, stamp(), sensitive, int(space is not None))).lastrowid
    assert tid
    db.execute("UPDATE task_texts SET task=? WHERE id=?", (tid, xid))
    move(db, who, action, "task", tid, {"state": "withdrawn"}, {"state": state}, note)
    return tid


def _can_do(db: sqlite3.Connection, m: int | None, space: int | None, only: int = 1) -> None:
    """맡을 사람이 그 프로젝트를 볼 수 있어야 한다."""
    if m and not access.reachable(db, m, space, only if space else 0):
        raise Refused("맡기려는 사람이 이 프로젝트의 구성원이 아닙니다. 먼저 구성원으로 더하거나 다른 사람을 고르세요.")


def propose(store: Store, who: Actor, title: str, body: str, project: str = "", priority: int = 2, due: str = "", owner: str = "", source: str = "") -> dict[str, Any]:
    """제안으로만 들어간다. 담당자와 마감일은 권하는 값일 뿐이고, 사람이 웹에서 받아들일 때 정한다."""
    assert who.member
    t, hits = _text(title, body, project, source)
    d = day(due)
    with store.write() as db:
        m, space = None, _place(db, who, t)
        if owner.strip():
            m = db.execute("SELECT id FROM members WHERE name_key=? AND active=1", (name_key(owner),)).fetchone()
            if not m:
                raise Refused("owner 에 적은 팀원이 없습니다. 모르면 비워 두세요. 담당자는 사람이 정합니다.")
        for r in _rows(db, who, "t.state IN ('todo','doing','blocked','proposed')"):
            if name_key(r["title"]) == name_key(t["title"]) and r["space"] == space:
                if r["state"] == "proposed" and r["member"] == who.member and r["body"] == t["body"]:      # 연결이 끊겨 두 번 보낸 것
                    return {"id": f"W-{r['id']}", "changed": False, "message": "같은 제안이 이미 기다리고 있어 새로 올리지 않았습니다."}
                raise Refused(f"같은 제목의 할 일이 이미 있습니다: W-{r['id']} ({STATE[r['state']]}). task_read 로 읽어 보세요. 다른 일이면 제목을 다르게 적으세요.")
        tid = _make(db, who, t, hits, space, "proposed", "task_propose", priority, d, offered=m["id"] if m else None)
    return {"id": f"W-{tid}", "changed": True, "masked": hits, "message": "제안으로 올렸습니다. 사람이 웹 화면에서 받아들여야 할 일이 되고, 담당자와 마감일도 그때 정해집니다." + ("" if space else " 프로젝트를 적지 않아 팀 모두가 봅니다.")
            + (f" 비밀값이나 개인정보로 보이는 {hits}곳을 가리고 저장했습니다." if hits else "")}


def _say(db: sqlite3.Connection, who: Actor, tid: int, kind: str, text: str, hits: int) -> int:
    rid = db.execute("INSERT INTO reports(task,kind,text,member,via,client,created,masked,gone) VALUES(?,?,?,?,?,?,?,?,1)", (tid, kind, text, who.member, who.via, who.client, stamp(), hits)).lastrowid
    assert rid
    move(db, who, "report", "report", rid, {"gone": 1}, {"gone": 0}, note=f"W-{tid}")
    return rid


def report(store: Store, who: Actor, tid: int, kind: str, text: str) -> dict[str, Any]:
    """토큰 주인이 담당인 열린 일에만. 상태는 바뀌지 않는다."""
    if kind not in ("progress", "blocked", "done"):
        raise Refused("kind 는 progress, blocked, done 중 하나입니다.")
    text, hits = text_field("보고(text)", text, NOTE)
    with store.write() as db:
        r = _one(db, who, tid, write=True)
        if r["owner"] != who.member:
            raise Refused(f"W-{tid} 는 아직 받지 않은 일입니다. 사용자가 웹 화면에서 받기를 눌러야 보고할 수 있습니다." if r["offered"] == who.member and r["state"] != "proposed"
                          else f"W-{tid} 의 담당자는 이 사용자가 아닙니다. 담당인 일에만 보고할 수 있습니다.")
        if r["state"] not in OPEN:
            raise Refused(f"W-{tid} 는 '{STATE[r['state']]}' 이라 보고를 받지 않습니다.")
        last = db.execute("SELECT * FROM reports WHERE task=? AND gone=0 ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        if last and (last["member"], last["via"], last["kind"], last["text"]) == (who.member, who.via, kind, text) and last["id"] > r["seen"]:
            return {"id": f"W-{tid}", "report": f"R-{last['id']}", "changed": False, "message": "같은 보고가 이미 있어 새로 적지 않았습니다."}
        rid = _say(db, who, tid, kind, text, hits)
        return {"id": f"W-{tid}", "report": f"R-{rid}", "changed": True, "masked": hits, "state": STATE[r["state"]],
                "message": {"progress": "보고를 붙였습니다.", "blocked": "막혔다고 보고했습니다. 상태는 사람이 웹 화면에서 바꿉니다.",
                            "done": "다 했다고 보고했습니다. 아직 끝난 것이 아닙니다. 사람이 웹 화면에서 확인해야 끝납니다."}[kind]}


# ---- 인계와 잇기
def linkable(db: sqlite3.Connection, who: Actor, tid: int) -> int:
    """인계를 붙일 수 있나. 에이전트는 토큰 주인이 담당인 열린 일에만 (남의 일의 담당자를 인계로 옮기지 못하게)."""
    r = _one(db, who, tid, write=True)
    if r["state"] not in OPEN:
        raise Refused(f"W-{tid} 는 '{STATE[r['state']]}' 이라 인계를 붙일 수 없습니다.")
    if not who.person and r["owner"] != who.member:
        raise Refused(f"W-{tid} 의 담당자는 이 사용자가 아닙니다. 담당인 일에만 인계를 붙일 수 있습니다.")
    return tid


def seen_link(db: sqlite3.Connection, who: Actor, tid: int | None) -> int | None:
    """이어진 할 일이 이 사람이나 에이전트에게 보이면 그 번호."""
    return tid if tid and db.execute(f"SELECT 1 FROM tasks t JOIN task_texts x ON x.id=t.text WHERE t.id=? AND {_seen(who)}", (tid,)).fetchone() else None


def take(db: sqlite3.Connection, who: Actor, tid: int, hid: int) -> None:
    """인계를 가져간 사람이 담당자가 된다. '인계 가져감' 바로 다음 줄로 적혀, 그것을 되돌릴 때 함께 되돌아간다 (store.undo)."""
    r = db.execute(f"SELECT t.* FROM tasks t JOIN task_texts x ON x.id=t.text WHERE t.id=? AND {_OPEN} AND {access.row(who, 't', 't.member', 'x.space')}", (tid,)).fetchone()
    if r and (r["owner"] != who.member or r["offered"]):
        move(db, who, "take", "task", tid, {k: r[k] for k in ("owner", "offered", "offered_by")}, {"owner": who.member, "offered": None, "offered_by": None}, note=f"H-{hid} 와 함께")


def link(store: Store, who: Actor, hid: int, tid: int | None) -> None:
    if not who.person:
        raise Refused("잇기는 사람이 웹 화면에서만 바꿉니다.")
    with store.write() as db:
        h = handover._row(db, who, hid, write=True)
        if tid != h["task"]:
            if tid and h["space"] and (at := _one(db, who, tid)["space"]) and at != h["space"]:
                raise Refused("서로 다른 프로젝트의 인계와 할 일은 잇지 않습니다.")
            move(db, who, "link", "handover", hid, {"task": h["task"]}, {"task": linkable(db, who, tid) if tid else None}, note=f"W-{tid}" if tid else "")


def from_handover(store: Store, who: Actor, hid: int) -> int:
    """할 일 없이 올라온 인계로 할 일을 만든다. 이미 가져간 사람이 있으면 그 사람이 담당자다."""
    if not who.person:
        raise Refused("할 일 만들기는 사람이 웹 화면에서만 합니다.")
    with store.write() as db:
        h = handover._row(db, who, hid, write=True)
        if seen_link(db, who, h["task"]) or h["status"] == "withdrawn":
            raise Refused("이미 할 일에 이어져 있거나 거둔 인계입니다.")
        t, hits = _text(h["summary"][:TITLE], f"목표\n{h['goal']}\n\n남은 일\n{h['remaining']}"[:BODY], h["project"])
        if h["members_only"] and not h["space"]:
            raise Refused("프로젝트가 없는 인계라 나만 봅니다. 할 일로 만들면 팀 모두가 보게 되니, 프로젝트를 정한 할 일을 따로 만들어 주세요.")
        access.need(db, who, h["space"], new=True)
        tid = _make(db, who, t, hits, h["space"], "todo", "task_add", owner=h["claimed_by"], sensitive=h["sensitive"], note=f"H-{hid} 로 만듦")
        move(db, who, "link", "handover", hid, {"task": h["task"]}, {"task": tid}, note=f"W-{tid}")
        return tid


# ---- 사람이 웹에서 하는 것
def _person(who: Actor) -> None:
    if not who.person:
        raise Refused("할 일을 정하고 바꾸는 것은 사람이 웹 화면에서만 합니다.")


def version(db: sqlite3.Connection, tid: int) -> int:
    """화면이 본 판. 그새 누가 바꿨으면 덮어쓰지 않는다."""
    return db.execute("SELECT coalesce(max(seq),0) FROM changes WHERE kind='task' AND target=? AND after IS NOT NULL", (tid,)).fetchone()[0]  # type: ignore[no-any-return]


def _held(db: sqlite3.Connection, who: Actor, tid: int, seen: int) -> sqlite3.Row:
    r = _one(db, who, tid, write=True)
    if version(db, tid) != seen:
        raise Refused(f"보고 계신 동안 W-{tid} 가 바뀌었습니다. 지금 내용을 다시 보고 해 주세요. 방금 적은 것은 저장하지 않았습니다.")
    return r


def _member(db: sqlite3.Connection, m: int | None) -> int | None:
    if m and not db.execute("SELECT 1 FROM members WHERE id=? AND active=1", (m,)).fetchone():
        raise Refused("그런 팀원이 없거나 꺼 둔 사람입니다.")
    return m or None


def _to(who: Actor, m: int | None) -> dict[str, Any]:
    """나는 바로 담당자, 남은 받기 전."""
    if m == who.member or not m:
        return {"owner": m, "offered": None, "offered_by": None}
    return {"offered": m, "offered_by": who.member}


def add(store: Store, who: Actor, title: str, body: str = "", project: str = "", priority: int = 2, due: str = "", owner: int | None = None) -> int:
    _person(who)
    t, hits = _text(title, body, project)
    d = day(due)
    with store.write() as db:
        to, space = _to(who, _member(db, owner)), _place(db, who, t)
        return _make(db, who, t, hits, space, "todo", "task_add", priority, d, to.get("owner"), to["offered"])


def edit(store: Store, who: Actor, tid: int, seen: int, title: str, body: str, project: str, priority: int, due: str) -> None:
    _person(who)
    d = day(due)
    if priority not in PRIORITY:
        raise Refused("순서를 골라 주세요.")
    with store.write() as db:
        r = _held(db, who, tid, seen)
        t, hits = _text(title, body, project, r["source"])
        old = {k: r[k] for k in ("text", "priority", "due")}
        space = r["space"]
        if t["project"] != r["project"]:                           # 다른 프로젝트로 옮기면 거기에도 새로 올릴 수 있어야 하고, 맡은 사람도 볼 수 있어야 한다
            space = _place(db, who, t)
            for m in (r["owner"], r["offered"]):
                _can_do(db, m, space)
            old |= {"members_only": r["members_only"]}
        same = all(t[k] == r[k] for k in ("title", "body", "project"))
        new = {"text": r["text"] if same else _write(db, who, tid, t, hits, space), "priority": priority, "due": d} | ({"members_only": int(space is not None)} if "members_only" in old else {})
        if new != old:
            changed = [n for k, n in (("text", "글"), ("priority", "순서"), ("due", "마감일")) if new[k] != old[k]]
            move(db, who, "task_edit", "task", tid, {k: old[k] for k in old if new[k] != old[k]}, {k: new[k] for k in old if new[k] != old[k]}, note=", ".join(changed) + (f" → {d or '없음'}" if "마감일" in changed else ""))


def answer(store: Store, who: Actor, tid: int, seen: int, ok: bool, owner: int | None = None, due: str = "", reason: str = "") -> None:
    """제안을 받아들이거나 받지 않는다. 받아들일 때 담당자와 마감일을 사람이 정한다."""
    _person(who)
    d = day(due)
    reason, hits = text_field("이유", reason, 300, one_line=True, empty=True)
    with store.write() as db:
        r = _held(db, who, tid, seen)
        if r["state"] != "proposed":
            raise Refused("이미 처리한 제안입니다.")
        old = {k: r[k] for k in ("state", "owner", "offered", "offered_by", "due")}
        if ok:
            _can_do(db, _member(db, owner), r["space"], r["members_only"])
            move(db, who, "task_accept", "task", tid, old, {"state": "todo", "owner": None, **_to(who, _member(db, owner)), "due": d})
        else:
            if reason:
                _say(db, who, tid, "refused", reason, hits)
            move(db, who, "task_refuse", "task", tid, old, {"state": "refused", "offered": None, "offered_by": None})


def assign(store: Store, who: Actor, tid: int, seen: int, owner: int | None) -> None:
    _person(who)
    with store.write() as db:
        r = _held(db, who, tid, seen)
        if r["state"] not in OPEN:
            raise Refused("열린 할 일만 맡길 수 있습니다.")
        old = {k: r[k] for k in ("owner", "offered", "offered_by")}
        m = _member(db, owner)
        _can_do(db, m, r["space"], r["members_only"])
        new = {**old, **({"offered": None, "offered_by": None} if m and m == r["owner"] else _to(who, m))}
        if (new["owner"], new["offered"]) != (old["owner"], old["offered"]):
            to = db.execute("SELECT name FROM members WHERE id=?", (m,)).fetchone()
            move(db, who, "offer" if new["offered"] else "assign", "task", tid, old, new, note=to["name"] if to else "담당자 없음")


def respond(store: Store, who: Actor, tid: int, ok: bool, reason: str = "") -> None:
    """나에게 맡긴 일을 받거나 돌려준다. 맡은 본인만 한다."""
    _person(who)
    reason, hits = text_field("이유", reason, 300, one_line=True, empty=True)
    with store.write() as db:
        r = _one(db, who, tid, write=True)
        if r["offered"] != who.member or r["state"] not in OPEN:
            raise Refused(f"W-{tid} 는 지금 나에게 맡겨진 일이 아닙니다.")
        old = {k: r[k] for k in ("owner", "offered", "offered_by")}
        if not ok:
            _say(db, who, tid, "returned", reason or "이유를 적지 않음", hits)
        move(db, who, "accept" if ok else "give_back", "task", tid, old, {"owner": who.member if ok else r["owner"], "offered": None, "offered_by": None})


def set_state(store: Store, who: Actor, tid: int, seen: int, state: str, reason: str = "") -> None:
    _person(who)
    if state not in (*OPEN, "done", "dropped"):
        raise Refused("상태를 골라 주세요.")
    reason, hits = text_field("막힌 이유", reason, NOTE, empty=state != "blocked")
    with store.write() as db:
        r = _held(db, who, tid, seen)
        if r["state"] in ("proposed", "refused"):
            raise Refused("제안은 먼저 받아들여 주세요.")
        if state == r["state"] and not r["claim"]:
            return
        if reason:
            _say(db, who, tid, "blocked" if state == "blocked" else "progress", reason, hits)
        last = db.execute("SELECT coalesce(max(id),0) FROM reports WHERE task=?", (tid,)).fetchone()[0]
        old = {k: r[k] for k in ("state", "seen", "ended", "offered", "offered_by")}
        shut = state in ("done", "dropped")
        move(db, who, "task_state", "task", tid, old, {"state": state, "seen": last, "ended": stamp() if shut else None, **({"offered": None, "offered_by": None} if shut else {})}, note=STATE[state])


def comment(store: Store, who: Actor, tid: int, text: str, more: bool = False) -> None:
    """사람이 붙이는 글. more 는 '다 했다' 는 보고를 보고 덜 됐다고 하는 것이다."""
    _person(who)
    text, hits = text_field("글", text, NOTE, empty=more)
    with store.write() as db:
        _one(db, who, tid, write=True)
        _say(db, who, tid, "more" if more else "progress", text or "사람이 보고 아직 덜 됐다고 함", hits)


def page(store: Store, who: Actor, tid: int) -> dict[str, Any]:
    now = today()
    with store.read() as db:
        r = _one(db, who, tid)
        hands = _handovers(db, who, tid)
        mine = decisions._pairs(r["title"])
        near = [{"tid": x["id"], "title": x["title"], "state": STATE[x["state"]]} for x in _rows(db, who, "t.id<>? AND t.state IN ('todo','doing','blocked','proposed')", tid)
                if decisions._like(mine, decisions._pairs(x["title"])) >= 0.6][:3] if r["state"] == "proposed" else []
        texts = [dict(x) for x in db.execute("SELECT x.*, m.name AS by FROM task_texts x JOIN members m ON m.id=x.member JOIN tasks t ON t.id=x.task "
                                         f"WHERE x.task=? AND x.id<>? AND {access.row(who, 't', 't.member', 'x.space')} ORDER BY x.id DESC", (tid, r["text"]))]
        reports = _reports(db, tid)
        return {**_full(r, now), "proof": next((x["proof"] for x in reports if x["id"] == r["claim_id"]), None), "body": r["body"], "source": r["source"], "masked": r["masked"], "priority_n": r["priority"], "owner_id": r["owner"] or 0, "offered_id": r["offered"] or 0, "mine": r["owner"] == who.member,
                "for_me": r["offered"] == who.member and r["state"] in OPEN, "seen": version(db, tid), "reports": reports, "handovers": hands, "near": near, "texts": texts,
                "leaks": bool(r["sensitive"] and any(not h.get("sensitive") for h in hands)), "mentions": knowledge.mentions(db, who, " ".join([r["title"], r["body"], r["project"]]))}


def people(store: Store) -> list[dict[str, Any]]:
    with store.read() as db:
        return [dict(r) for r in db.execute("SELECT id, name FROM members WHERE active=1 AND password IS NOT NULL ORDER BY name")]


def projects(store: Store, who: Actor) -> list[str]:
    return access.names(store, who)


OWNER = {"": "모두", "me": "나", "none": "담당자 없음"}


def _whose(owner: str, who: Actor) -> tuple[str, tuple[Any, ...]]:
    if owner == "none":
        return " AND coalesce(owner_on,0)=0", ()
    m = who.member if owner == "me" else int(owner) if owner.isdigit() and len(owner) < 9 else None
    return (" AND t.owner=?", (m,)) if m else ("", ())


def board(store: Store, who: Actor, query: str = "", state: str = "open", owner: str = "", project: str = "", offset: int = 0) -> dict[str, Any]:
    where = _OPEN if state == "open" else "1=1" if state == "all" else "t.state='" + state + "'" if state in STATE else _OPEN
    more, args = _whose(owner, who)
    now = today()
    with store.read() as db:
        rows = _find(db, who, _rows(db, who, where + more, *args), query, project)
    if state in ("done", "dropped", "all"):
        rows.sort(key=lambda r: (r["ended"] or "", r["id"]), reverse=True)
    return {"total": len(rows), "items": [_full(r, now) for r in rows[offset:offset + 50]], "next": offset + 50 if offset + 50 < len(rows) else 0}


def month(store: Store, who: Actor, ask: str = "", owner: str = "") -> dict[str, Any]:
    """한 달을 마감일로. 일요일부터."""
    now = today()
    try:
        first = date.fromisoformat(ask + "-01") if len(ask) == 7 else now.replace(day=1)
    except ValueError:
        first = now.replace(day=1)
    if not 2000 <= first.year < 2100:
        first = now.replace(day=1)
    more, args = _whose(owner, who)
    with store.read() as db:
        rows = _rows(db, who, "t.state IN ('todo','doing','blocked','done')" + more, *args)
    days: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r["due"]:
            days.setdefault(r["due"], []).append(_full(r, now))
    weeks = [[{"date": d.isoformat(), "n": d.day, "name": "월화수목금토일"[d.weekday()], "inside": d.month == first.month, "today": d == now, "items": days.get(d.isoformat(), []) if d.month == first.month else []} for d in w]
             for w in cal.Calendar(6).monthdatescalendar(first.year, first.month)]
    return {"title": f"{first.year}년 {first.month}월", "weeks": weeks, "before": (first - timedelta(days=1)).isoformat()[:7], "after": (first + timedelta(days=31)).isoformat()[:7],
            "undated": [_full(r, now) for r in rows if not r["due"] and r["state"] in OPEN]}


# ---- 빠른 메모 (쓴 사람만)
def _memo(db: sqlite3.Connection, who: Actor, mid: int) -> sqlite3.Row:
    r = db.execute("SELECT * FROM memos WHERE id=? AND member=? AND gone=0", (mid, who.member)).fetchone()
    if not r:
        raise Refused("그런 메모가 없습니다.")
    return r  # type: ignore[no-any-return]


def memos(store: Store, who: Actor) -> list[dict[str, Any]]:
    _person(who)
    with store.read() as db:
        return [dict(r) for r in db.execute("SELECT * FROM memos WHERE member=? AND gone=0 ORDER BY id DESC", (who.member,))]


def memo_add(store: Store, who: Actor, text: str) -> None:
    _person(who)
    text, hits = text_field("메모", text, MEMO)
    with store.write() as db:
        if db.execute("SELECT count(*) FROM memos WHERE member=? AND gone=0", (who.member,)).fetchone()[0] >= 200:
            raise Refused("메모가 200개입니다. 안 쓰는 것을 먼저 지워 주세요.")
        mid = db.execute("INSERT INTO memos(member,text,created,masked) VALUES(?,?,?,?)", (who.member, text, stamp(), hits)).lastrowid
        assert mid
        log(db, who, "memo_add", "memo", mid)


def memo_do(store: Store, who: Actor, mid: int, do: str) -> int | None:
    """지우거나, 내가 담당인 팀 할 일로 옮긴다. 어느 쪽이든 메모의 글은 사라진다."""
    _person(who)
    if do not in ("discard", "task"):
        raise Refused("무엇을 할지 알 수 없습니다.")
    with store.write() as db:
        r, tid = _memo(db, who, mid), None
        if do == "task":
            one = " ".join(r["text"].split())
            t, hits = _text(one[:TITLE], r["text"] if len(one) > TITLE or "\n" in r["text"] else "", "")
            tid = _make(db, who, t, hits or r["masked"], None, "todo", "task_add", owner=who.member)
        db.execute("UPDATE memos SET text='', gone=1 WHERE id=?", (mid,))
        log(db, who, "memo_task" if tid else "memo_drop", "memo", mid)
        return tid


# ---- 오늘
def home(store: Store, who: Actor) -> dict[str, Any]:
    _person(who)
    now = today()
    soon, iso = (now + timedelta(days=7)).isoformat(), now.isoformat()
    since = stamp(datetime.combine(now - timedelta(days=1), time(), KST))
    with store.read() as db:
        def group(r: sqlite3.Row) -> int:
            due = r["due"] or "9999"
            return 0 if due < iso else 1 if due == iso else 2 if r["state"] in ("blocked", "doing") or r["claim"] else 3 if due <= soon else 4
        mine = sorted(_rows(db, who, _OPEN + " AND t.owner=?", who.member), key=lambda r: (group(r), *_order(r)))
        near = [r for r in mine if group(r) < 4]
        count = lambda q, *a: db.execute(q, a).fetchone()[0]  # noqa: E731
        changed = [{"what": "바뀐 결정", "href": f"/d/{r['id']}", "text": r["topic"]} for r in db.execute(
            "SELECT DISTINCT d.id, d.topic FROM decisions d JOIN changes c ON c.kind='decision' AND c.target=d.id AND c.action='replace' WHERE d.shared=1 AND d.gone=0 AND d.replaced_by IS NOT NULL AND c.ts>=? AND " + access.row(who, "d") + " ORDER BY d.id DESC", (since,))]
        changed += [{"what": "확정된 지식", "href": f"/k/{r['id']}", "text": r["topic"]} for r in db.execute(
            "SELECT DISTINCT e.id, e.topic FROM entries e JOIN changes c ON c.kind='entry' AND c.target=e.id AND c.action='approve' WHERE e.confirmed IS NOT NULL AND c.ts>=? AND " + access.row(who, "e") + " "
            "AND json_extract(c.after,'$.confirmed')=e.confirmed ORDER BY e.id DESC", (since,))]
        changed += [{"what": "끝난 할 일", "href": f"/w/{r['id']}", "text": r["title"]} for r in _rows(db, who, "t.state='done' AND t.ended>=?", since)]
        return {"day": f"{now.month}월 {now.day}일 {'월화수목금토일'[now.weekday()]}요일", "mine": [_full(r, now) for r in near[:10]], "rest": len(mine) - len(near[:10]),
                "given": [_full(r, now) for r in _rows(db, who, _OPEN + " AND t.offered=?", who.member)],
                "sent": [_full(r, now) for r in _rows(db, who, _OPEN + " AND t.offered_by=? AND t.offered<>?", who.member, who.member)],
                "count": {"know": count("SELECT count(*) FROM entries e WHERE proposed IS NOT NULL AND " + access.row(who, "e")), "task": len(_rows(db, who, "t.state='proposed'")),
                          "claim": sum(r["claim"] == "done" for r in mine), "stuck": sum(r["claim"] == "blocked" for r in mine),
                          "nobody": len(_rows(db, who, _OPEN + _whose("none", who)[0] + " AND t.offered IS NULL")),
                          "why": count("SELECT count(*) FROM decisions d JOIN reasons w ON w.id=d.reason WHERE d.member=? AND d.kind='decision' AND d.gone=0 AND d.state<>'rejected' AND d.replaced_by IS NULL AND w.why_by='none' AND " + access.row(who, "d"), who.member)},
                "changed": changed[:6], "changed_more": max(0, len(changed) - 6)}


def waiting(store: Store, who: Actor) -> dict[str, list[dict[str, Any]]]:
    """'확인할 것' 에 나갈 할 일: 제안과, 에이전트가 다 했거나 막혔다고 한 내 일."""
    now = today()
    with store.read() as db:
        return {"proposed": [_full(r, now) for r in sorted(_rows(db, who, "t.state='proposed'"), key=lambda r: r["id"])],
                "claims": [{**_full(r, now), "proof": _proof(db, r["claim_id"])} for r in _rows(db, who, _OPEN + " AND t.owner=?", who.member) if r["claim"]]}

