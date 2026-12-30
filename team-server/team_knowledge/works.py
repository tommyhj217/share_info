"""공통 작업(C-번호)과 기록(R-번호). 어느 컴퓨터의 어느 AI 에서든 프로젝트를 골라 적고 이어받는다.

- 에이전트가 정리한 요점만 받는다. 대화, 명령의 출력, 파일 본문은 받지 않는다.
- 적은 것은 처음에 본인만 본다. 본인이 웹에서 공개하거나 그 프로젝트의 '저절로 공개' 를 켜 두면 구성원에게 '확인 전' 으로 보인다. 확정은 사람이 웹에서만 한다.
- 이어받는 글은 셋으로 나눈다: 사람이 확정한 것(confirmed) · 프로그램이 확인한 것(checked) · 참고할 기록(notes, 확인 전). 서로 섞어 주지 않는다.
- 누구의 말인지도 나눈다. 에이전트가 '사용자가 말했다' 고 적어도 맞춰 보기 전에는 '사람이 말함' 이 아니고, '시험 통과' 라고 적어도 '프로그램이 확인함' 이 아니다.
- 이유나 근거가 비면 '확인 필요' 로 두고 채우지 않는다.
- 결정과 안 된 시도는 전부터 있던 decisions 표에 넣어 찾는 곳이 둘로 갈라지지 않게 한다. 나머지는 notes 에 있다.
- 글은 고치지 않는다. 바꾸면 새 기록이 앞의 것을 잇는다(replaced_by). 지우기는 적은 본인만, 웹에서만.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from . import access, decisions, handover, tasks
from .knowledge import _forms, ref
from .store import Actor, Refused, Store, log, move, name_key, stamp, text_field
from .summarize import inside

ACTIVE_MIN = 30                                                # 이만큼 조용하면 다른 AI 가 맡을 수 있다
STATE = {"doing": "하는 중", "done": "끝", "stopped": "그만둠"}
KIND = {"progress": "한 일", "next": "남은 일", "blocked": "막힘", "check": "확인했다는 보고", "done": "다 했다고 함", "decision": "결정", "tried": "해 봤지만 안 된 것"}
ORIGIN = {"person": "사람이 말함", "claimed": "사람이 말했다고 AI가 적음", "ai": "AI가 적음"}
CHECK = {"open": "확인 전", "confirmed": "사람이 맞다고 함", "rejected": "틀림"}
NEED = "확인 필요"
PRIVATE = "나만 보임. 다른 곳에 옮겨 적지 마세요"
SAID = {"말한 것": ORIGIN["person"]}                             # 결정 화면의 이름표를 기록의 이름표와 같게
TITLE, GOAL, TEXT, WHY, MOST, LINES = 120, 1000, 2000, 500, 20, 40
_WORK = ("SELECT w.*, s.name AS project, m.name AS author, h.name AS holder_name FROM works w JOIN spaces s ON s.id=w.space JOIN members m ON m.id=w.member LEFT JOIN members h ON h.id=w.holder ")
_NOTE = "SELECT n.*, s.name AS project, m.name AS author, (SELECT x.shared FROM notes x WHERE x.id=coalesce(n.replaced_by, n.closed_by)) AS next_open FROM notes n JOIN spaces s ON s.id=n.space JOIN members m ON m.id=n.member "


class Clash(Refused):
    """전에 받은 번호인데 글이 다르다."""


def _ago(minutes: float) -> str:
    return stamp(datetime.fromisoformat(stamp()) - timedelta(minutes=minutes))


def _seen(who: Actor, t: str) -> str:
    """내 것과 공개한 것. 어느 쪽이든 사람이 더한 구성원만 본다. 작업(t='w')은 그 안에 공개한 것이 하나라도 있으면 제목까지 보인다."""
    open_ = f"{t}.shared=1 OR {t}.member={int(who.member or 0)}"
    if t == "w":
        open_ += "".join(f" OR EXISTS(SELECT 1 FROM {x} i WHERE i.work=w.id AND i.shared=1 AND i.gone=0)" for x in ("notes", "decisions", "records"))
    return f"({t}.gone=0 AND ({open_}) AND {access.can(who, t + '.space', '1')})"


def _open(db: sqlite3.Connection, who: Actor, space: int, what: str) -> int:
    """그 사람이 이 프로젝트에서 '저절로 공개' 를 켜 두었나. what 은 decisions · records · tried."""
    r = db.execute(f"SELECT {what} FROM sharing WHERE member=? AND space=?", (who.member, space)).fetchone()
    return int(r[0]) if r else 0


def _ai(r: sqlite3.Row) -> str:
    return " · ".join(x for x in (r["app"], r["client"]) if x)


# ---- 줄 하나를 내보내는 꼴
def _note(r: sqlite3.Row) -> dict[str, Any]:
    out: dict[str, Any] = {"id": f"R-{r['id']}", "kind": KIND[r["kind"]], "text": r["text"], "who_said": ORIGIN[r["origin"]], "state": CHECK[r["state"]], "basis": r["basis"] or NEED}
    if r["why"]:
        out["why"] = r["why"]
    if files := json.loads(r["files"]):
        out["files"] = files
    out |= {"by": r["author"], "ai": _ai(r) or "웹에서 직접", "at": r["at"]}
    if r["work"]:
        out["work"] = f"C-{r['work']}"
    if r["closed_by"]:
        out["state"] = "끝냈다고 함" + (f" (R-{r['closed_by']})" if r["next_open"] else "")
    if r["replaced_by"]:
        out["state"] = "바뀜" + (f" → R-{r['replaced_by']}" if r["next_open"] else "")
    if r["at"] < r["created"] and datetime.fromisoformat(r["created"]) - datetime.fromisoformat(r["at"]) > timedelta(minutes=2):
        out["received"] = r["created"]                         # 끊겼다가 늦게 온 것
    if not r["shared"]:
        out["scope"] = PRIVATE
    return out


def note_view(n: sqlite3.Row, who: Actor) -> dict[str, Any]:
    """화면에 보일 기록 한 줄. 작업 화면, 프로젝트 화면, 기록 화면, 업무 이력이 같은 꼴을 쓴다."""
    return {**_note(n), "rid": n["id"], "raw": n["kind"], "check": n["state"], "own": n["member"] == who.member, "shared": bool(n["shared"]), "old": bool(n["replaced_by"] or n["closed_by"] or n["state"] == "rejected"), "masked": n["masked"], "cid": n["work"] or 0,
            "pid": n["space"], "project": n["project"]}


def _decided(v: dict[str, Any]) -> dict[str, Any]:
    """결정과 안 된 시도도 같은 이름의 칸으로."""
    return {"id": v["id"], "kind": KIND[v["kind"]], "text": v["what"], "who_said": SAID.get(v["what_by"], v["what_by"]), "state": v["state"], "why": v["why"] or NEED, "why_said": SAID.get(v["why_by"], v["why_by"]), "basis": v["basis"] or NEED,
            "files": v["files"], "by": v["by"], "ai": v["ai"], "at": v["at"], **({"work": f"C-{v['work']}"} if v["work"] else {}), **({} if v["scope"] == "팀" else {"scope": PRIVATE})}


def _told_here(v: dict[str, Any]) -> bool:
    """이어 줄 결정인가. 공개한 것과, 내가 (세션 요약에서가 아니라) 직접 적은 것."""
    return bool(v["scope"] == "팀" or v["ai"])


def _held(r: sqlite3.Row) -> bool:
    return bool(r["holder"] and r["held"] and r["held"] > _ago(ACTIVE_MIN))


def _head(r: sqlite3.Row) -> dict[str, Any]:
    out: dict[str, Any] = {"id": f"C-{r['id']}", "title": r["title"], "goal": r["goal"] or NEED, "state": STATE[r["state"]] + (" (에이전트가 다 했다고 함, 사람 확인 전)" if r["claimed"] and r["state"] == "doing" else ""),
                           "project": r["project"], "started_by": r["author"], "last": r["last"]}
    if _held(r):
        out["working_now"] = f"{r['holder_name']} · {r['holder_ai']} (마지막 {r['held']})"
    return out


# ---- 찾기
def _one(db: sqlite3.Connection, who: Actor, cid: int, write: bool = False) -> sqlite3.Row:
    r = db.execute(_WORK + f"WHERE w.id=? AND {_seen(who, 'w')}", (cid,)).fetchone()
    if not r:
        raise Refused(f"C-{cid} 가 없습니다.")
    if write:
        access.need(db, who, r["space"], new=True)
    return r  # type: ignore[no-any-return]


def _note_row(db: sqlite3.Connection, who: Actor, rid: int, write: bool = False) -> sqlite3.Row:
    r = db.execute(_NOTE + f"WHERE n.id=? AND {_seen(who, 'n')}", (rid,)).fetchone()
    if not r:
        raise Refused(f"R-{rid} 가 없습니다.")
    if write:
        access.need(db, who, r["space"], new=True)
    return r  # type: ignore[no-any-return]


def _notes(db: sqlite3.Connection, who: Actor, where: str, *args: Any, limit: int = 1000) -> list[sqlite3.Row]:
    return db.execute(_NOTE + f"WHERE {_seen(who, 'n')} AND {where} ORDER BY n.at DESC, n.id DESC LIMIT ?", (*args, limit)).fetchall()


LIVE = "n.replaced_by IS NULL AND n.closed_by IS NULL AND n.state<>'rejected'"


def _proofs(db: sqlite3.Connection, who: Actor, where: str, *args: Any, limit: int = 5) -> list[dict[str, Any]]:
    """share-info 가 그 컴퓨터에서 직접 돌린 확인. 에이전트가 적은 글에서는 만들어지지 않는다."""
    out = []
    for v in db.execute(f"SELECT p.*, s.name AS project, m.name AS author FROM proofs p JOIN spaces s ON s.id=p.space JOIN members m ON m.id=p.member WHERE {access.can(who, 'p.space', '1')} AND (p.member={int(who.member or 0)} OR EXISTS(SELECT 1 FROM works w WHERE w.id=p.work AND {_seen(who, 'w')})) AND {where} ORDER BY p.at DESC, p.id DESC LIMIT ?", (*args, limit)):
        j = tasks._judge(v)
        out.append({"work": f"C-{v['work']}", "project": v["project"], "pid": v["space"], "passed": j["good"], "result": j["head"], "checks": j["lines"], "by": v["author"], "ai": v["client"], "at": v["at"], "commit": v["commit_id"]})
    return out


# ---- 프로젝트 목록과 한 장
def projects(store: Store, who: Actor, query: str = "") -> dict[str, Any]:
    got = access.listing(store, who, query)
    with store.read() as db:
        items = []
        for p in got:
            r = db.execute(f"SELECT count(*) AS n, max(w.last) AS last FROM works w WHERE w.space=? AND w.state='doing' AND {_seen(who, 'w')}", (p["id"],)).fetchone()
            last = db.execute(f"SELECT max(n.created) FROM notes n WHERE n.space=? AND {_seen(who, 'n')}", (p["id"],)).fetchone()[0]
            items.append({"id": f"P-{p['id']}", "name": p["name"], "role": access.ROLES[p["role"]] if p["added"] else "전의 글만 봄 (구성원 아님)", "active_works": r["n"], "last_record": max(filter(None, (r["last"], last)), default="")})
    return {"total": len(items), "items": sorted(items, key=lambda x: x["last_record"], reverse=True)[:50]}


HOW = {"confirmed": "사람이 웹에서 확정한 것입니다.", "checked": "share-info 가 코드가 있는 컴퓨터에서 직접 돌린 확인입니다. 그 뒤 코드가 바뀌었을 수 있으니 이어 하기 전에 다시 돌리세요.",
       "notes": "에이전트들이 적은 참고 자료이고 확인 전입니다. 사실로 단정하지 말고, 이 컴퓨터의 코드와 맞는지 보세요."}


def _brief(db: sqlite3.Connection, store: Store, who: Actor, space: int, work: int = 0, most: int = 10) -> dict[str, Any]:
    """이어받을 글. 확정된 것, 프로그램이 확인한 것, 참고할 기록을 따로 담는다."""
    mine = "AND n.work=?" if work else "AND (? OR 1)"
    got = [v for kind in ("decision", "tried") for v in decisions.rows(store, who, space, kind=kind)[0] if _told_here(v) and (not work or v["work"] == work)]
    sure, open_ = [v for v in got if v["state"] == "확정"], [v for v in got if v["state"] != "확정"]
    notes = [_note(r) for r in _notes(db, who, f"n.space=? {mine} AND n.kind IN ('next','blocked') AND {LIVE}", space, work, limit=most * 2)]
    done = [_note(r) for r in _notes(db, who, f"n.space=? {mine} AND n.kind IN ('progress','check','done') AND {LIVE}", space, work, limit=most * 2 if work else most)]
    known = [{"id": f"K-{r['id']}", "topic": r["topic"], "summary": r["summary"]} for r in db.execute(
        f"SELECT e.id, e.topic, v.summary FROM entries e JOIN revisions v ON v.entry=e.id AND v.n=e.confirmed WHERE e.space=? AND {access.row(who, 'e')} AND e.sensitive=0 ORDER BY v.created DESC LIMIT ?", (space, most))] if not work else []
    return {"confirmed": {"about": HOW["confirmed"], "decisions": [_decided(v) for v in sure[:most]], **({"knowledge": known} if known else {})},
            "checked": {"about": HOW["checked"], "results": _proofs(db, who, "p.space=?" + (" AND p.work=?" if work else " AND (? OR 1)"), space, work)},
            "notes": {"about": HOW["notes"], "remaining": notes, "did": done, "decisions": [_decided(v) for v in open_ if v["kind"] == "decision"][:most], "did_not_work": [_decided(v) for v in got if v["kind"] == "tried" and v["state"] != "확정"][:most]}}


def open_project(store: Store, who: Actor, project: str, create: bool = False) -> dict[str, Any]:
    made = False
    if create:
        with store.write() as db:
            if not access.find(db, who, project):
                project, made = f"P-{access.create(db, who, project)}", True
    with store.read() as db:
        s = access.named(db, who, project)
        role = db.execute("SELECT role, added FROM reach WHERE space=? AND member=?", (s["id"], who.member)).fetchone()
        out: dict[str, Any] = {"id": f"P-{s['id']}", "name": s["name"], "role": access.ROLES[role["role"]] if role["added"] else "전의 글만 봄 (구성원 아님)",
                               "works": [_head(r) for r in db.execute(_WORK + f"WHERE w.space=? AND w.state='doing' AND {_seen(who, 'w')} ORDER BY w.last DESC LIMIT 10", (s["id"],))]}
        out |= _brief(db, store, who, s["id"])
        hands = [handover.brief(h) for h in db.execute(handover._ROW + f"WHERE h.space=? AND h.status='open' AND {handover._seen(who)} ORDER BY h.id DESC LIMIT 5", (s["id"],))]
        if hands:
            out["notes"]["handovers"] = hands
    from . import timeline
    if recent := timeline.brief(store, who, s["id"]):
        out["notes"]["recent_sessions"] = recent
    if made:
        out["message"] = "새 프로젝트를 만들었습니다. 지금은 이 사용자만 봅니다. 함께 볼 사람은 사용자가 웹의 '프로젝트' 화면에서 더합니다."
    return out


def open_work(store: Store, who: Actor, project: str, work: str = "", title: str = "", goal: str = "", take_over: bool = False) -> dict[str, Any]:
    """있는 작업을 이어받거나 새로 시작한다. 하던 AI 가 아직 움직이면 읽기만 하고, 사용자가 넘겨받으라고 할 때만 가져온다."""
    if bool(work.strip()) == bool(title.strip()):
        raise Refused("이어받으려면 work 에 C-번호를, 새로 시작하려면 title 을 적어 주세요. 둘 중 하나만 적습니다.")
    said = ""
    with store.write() as db:
        s = access.named(db, who, project)
        if title.strip():
            access.need(db, who, s["id"], new=True)
            cid, new = _make(db, who, s["id"], title, goal)
            said = "새 작업을 시작했습니다." if new else "같은 제목의 하는 중인 작업이 있어 그것을 열었습니다."
        else:
            cid = ref(work, "C")
        r = _one(db, who, cid)
        if r["space"] != s["id"]:
            raise Refused(f"C-{cid} 가 없습니다.")
        role = db.execute("SELECT role FROM reach WHERE space=? AND member=?", (s["id"], who.member)).fetchone()["role"]
        if role == "read" or who.read_only:
            said = "읽기만 할 수 있어 맡지는 않았습니다."
        elif r["state"] != "doing":
            said = f"이 작업은 '{STATE[r['state']]}' 입니다. 다시 하려면 사용자가 웹에서 다시 열어야 합니다."
        elif _held(r) and not _mine(who, r) and not take_over:
            said = f"지금 {r['holder_name']} 님의 {r['holder_ai']} 가 하고 있어 맡지 않고 읽기만 했습니다. 사용자가 넘겨받으라고 하면 take_over=true 로 다시 부르세요."
        else:
            was = f"{r['holder_name']} · {r['holder_ai']}" if _held(r) and not _mine(who, r) else ""
            _hold(db, who, r)
            said += (" " if said else "") + ("이제 이 AI 가 맡습니다." + (f" ({was} 에게서 넘겨받음)" if was else ""))
        r = _one(db, who, cid)
    with store.read() as db:
        return {**_head(r), "message": said, **_brief(db, store, who, r["space"], cid)}


def _make(db: sqlite3.Connection, who: Actor, space: int, title: str, goal: str, at: str = "") -> tuple[int, bool]:
    """at 은 PC 가 보낼 때만. 그때는 읽어 볼 사람이 없으므로 남이 시작한 같은 제목의 작업에 저절로 잇지 않는다."""
    title, a = text_field("제목(title)", title, TITLE, one_line=True)
    goal, b = text_field("목표(goal)", goal, GOAL, empty=True)
    for r in db.execute(f"SELECT w.id, w.title, w.member FROM works w WHERE w.space=? AND w.state='doing' AND {_seen(who, 'w')}", (space,)):
        if name_key(r["title"]) == name_key(title) and (not at or r["member"] == who.member):
            return int(r["id"]), False
    t = at or stamp()
    cid = db.execute("INSERT INTO works(space,title,goal,member,client,app,created,last,masked,shared) VALUES(?,?,?,?,?,?,?,?,?,?)", (space, title, goal, who.member, who.client, who.app, stamp(), t, a + b, _open(db, who, space, "records"))).lastrowid
    assert cid
    log(db, who, "work_new", "work", cid)
    return cid, True


def _me(who: Actor) -> str:
    return " · ".join(x for x in (who.app, who.client) if x) or "웹"


def _mine(who: Actor, r: sqlite3.Row) -> bool:
    return bool(r["holder"] == who.member and r["holder_ai"] == _me(who))


def _hold(db: sqlite3.Connection, who: Actor, r: sqlite3.Row, at: str = "") -> None:
    if not _mine(who, r):
        log(db, who, "work_take", "work", r["id"], note=f"{r['holder_name']} · {r['holder_ai']} 다음" if r["holder"] else "")
    db.execute("UPDATE works SET holder=?, holder_ai=?, held=? WHERE id=?", (who.member, _me(who), max(at or stamp(), r["held"] or "")) + (r["id"],))


# ---- 적기
def _clean(i: int, x: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """받은 것 하나를 가리고 다듬는다. 무엇이 잘못됐는지는 몇 번째인지로 알린다."""
    at = f"{i}번째 기록의 "
    if x["kind"] not in KIND:
        raise Refused(at + "kind 를 알 수 없습니다.")
    if len(x["text"].splitlines()) > LINES or len(re.findall(r"(?m)^\s*(?:```|~~~)", x["text"])) > 2:
        raise Refused(at + f"글이 너무 깁니다. 파일 본문이나 명령의 출력을 붙이지 말고 요점만 {LINES}줄 안으로 적어 주세요.")
    out, hits = {**x}, 0
    for k, label, most, empty in (("text", "글(text)", TEXT, False), ("why", "이유(why)", WHY, True), ("basis", "근거(basis)", WHY, True), ("topic", "주제(topic)", 80, True)):
        out[k], n = text_field(at + label, x.get(k, ""), most, one_line=k != "text", empty=empty)
        hits += n
    files = [f for f in dict.fromkeys(text_field("파일", f, 1000, one_line=True, empty=True)[0].replace("\\", "/").removeprefix("./") for f in x.get("files", []))]
    if bad := [f for f in files if not inside(f)]:
        raise Refused(at + f"파일은 저장소 안의 경로로만 적습니다 ({len(bad)}개가 아님).")
    out["files"] = files
    return out, hits


def _digest(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def once(db: sqlite3.Connection, who: Actor, key: str, what: str) -> dict[str, Any] | None:
    """전에 받은 보내기 번호면 그때의 답. 번호는 같은데 글이 다르면 덮지 않고 거절한다."""
    r = db.execute("SELECT hash, result FROM sends WHERE member=? AND key=?", (who.member, key)).fetchone()
    if not r:
        return None
    if r["hash"] != what:
        raise Clash("같은 보내기 번호(key)로 다른 글이 왔습니다. 저장하지 않았습니다. 새 글이면 새 번호를 쓰세요.")
    return {**json.loads(r["result"]), "again": True, "message": "이미 받은 것이라 새로 적지 않았습니다."}


def keep(db: sqlite3.Connection, who: Actor, key: str, what: str, result: dict[str, Any]) -> None:
    db.execute("INSERT INTO sends(member,key,hash,result,created) VALUES(?,?,?,?,?)", (who.member, key, what, json.dumps(result, ensure_ascii=False), stamp()))


def save(store: Store, who: Actor, project: str, items: list[dict[str, Any]], work: str = "", key: str = "", release: bool = False, at: str = "", space: int = 0, title: str = "", goal: str = "") -> dict[str, Any]:
    """요점 여러 개를 한 번에. 모두 저장되거나 하나도 저장되지 않는다."""
    if not items or len(items) > MOST:
        raise Refused(f"기록은 한 번에 1개부터 {MOST}개까지 적습니다.")
    ready = [_clean(i, x) for i, x in enumerate(items, 1)]
    now = stamp()
    with store.write() as db:
        sid = space or access.named(db, who, project)["id"]
        access.need(db, who, sid, new=True)                    # 전에 받은 번호의 답도 지금 볼 수 있는 사람에게만
        what = _digest(sid, work.strip().upper(), title, [x for x, _ in ready], release)
        if key and (old := once(db, who, key, what)):
            return old
        cid = ref(work, "C") if work.strip() else _make(db, who, sid, title, goal, min(at, now) if at else "")[0] if title.strip() else 0
        w = _one(db, who, cid, write=True) if cid else None
        if w and w["space"] != sid:
            raise Refused(f"C-{cid} 가 없습니다.")
        if w and w["state"] != "doing":
            raise Refused(f"C-{cid} 는 '{STATE[w['state']]}' 이라 새로 적지 않습니다. 이어서 하려면 사용자가 웹에서 다시 열거나 새 작업으로 시작하세요.")
        saved, need, kept = [], 0, 0
        for i, (x, hits) in enumerate(ready, 1):
            t = min(x.get("at") or at or now, now)             # 시계가 앞선 컴퓨터가 보낸 것은 받은 때로
            got = _decision(db, who, sid, cid, x, t) if x["kind"] in ("decision", "tried") else _add(db, who, sid, cid, x, t, hits, i)
            need += got.pop("need", 0)
            kept += got.pop("kept", 0)
            saved.append(got)
        out: dict[str, Any] = {"project": f"P-{sid}", **({"work": f"C-{cid}"} if cid else {}), "saved": saved, "masked": sum(h for _, h in ready)}
        said = ["적었습니다. 이 프로젝트의 구성원에게 '확인 전' 으로 보입니다." if _open(db, who, sid, "records") else "적었습니다. 지금은 이 사용자만 봅니다. 함께 볼 것은 사용자가 웹에서 공개합니다."]
        if any(x.get("replaces") for x, _ in ready):
            said.append("전에 공개한 것을 바꾼 글은 그대로 공개되어 있습니다.")
        if kept:
            said.append(f"다른 사람의 기록 {kept}개는 바꾸거나 끝내지 않았습니다. 아직 공개하지 않은 글로는 동료의 기록을 바꾸지 않습니다.")
        if need:
            said.append(f"이유나 근거가 빈 {need}개는 '{NEED}' 로 두었습니다. 아는 것이면 채우고, 모르면 그대로 두세요.")
        if out["masked"]:
            said.append(f"비밀값이나 개인정보로 보이는 {out['masked']}곳을 가렸습니다.")
        if w:
            if _held(w) and not _mine(who, w):
                said.append(f"이 작업은 지금 {w['holder_name']} 님의 {w['holder_ai']} 가 맡고 있습니다. 함께 고치고 있지 않은지 사용자에게 알리세요.")
            elif release or any(x["kind"] == "done" for x, _ in ready):
                db.execute("UPDATE works SET holder=NULL, holder_ai='', held=NULL WHERE id=?", (cid,))
                said.append("이제 다른 AI 가 바로 이어받을 수 있습니다.")
            elif not at or at > _ago(ACTIVE_MIN):              # 끊겼다가 늦게 온 옛 기록으로 맡은 쪽을 바꾸지 않는다
                _hold(db, who, w, at)
            db.execute("UPDATE works SET last=max(last,?) WHERE id=?", (min(at or now, now), cid))
        out["message"] = " ".join(said)
        if key:
            keep(db, who, key, what, out)
        return out


def _add(db: sqlite3.Connection, who: Actor, space: int, work: int, x: dict[str, Any], at: str, hits: int, i: int) -> dict[str, Any]:
    if x["kind"] == "done" and not work:
        raise Refused(f"{i}번째 기록: 다 했다는 것은 어느 작업인지 work 를 적어야 합니다.")
    origin = "person" if who.person else "claimed" if x.get("by") == "user" else "ai"
    again = db.execute("SELECT id FROM notes WHERE space=? AND work IS ? AND member=? AND kind=? AND text=? AND why=? AND gone=0 AND replaced_by IS NULL AND (kind NOT IN ('progress','check','done') OR at>?) ORDER BY id DESC LIMIT 1",
                       (space, work or None, who.member, x["kind"], x["text"], x["why"], stamp(datetime.fromisoformat(at) - timedelta(days=1)))).fetchone()
    if again and not x.get("replaces") and not x.get("closes"):                                                  # 두 길로 오거나 다시 보낸 것
        return {"id": f"R-{again['id']}", "kind": KIND[x["kind"]], "changed": False}
    old = None
    if x.get("replaces"):
        old = _note_row(db, who, ref(x["replaces"], "R"), write=True)
        if old["space"] != space or old["kind"] != x["kind"]:
            raise Refused(f"{i}번째 기록: 같은 프로젝트의 같은 종류만 바꿀 수 있습니다.")
        if old["replaced_by"] or old["closed_by"]:
            raise Refused(f"{i}번째 기록: R-{old['id']} 는 그새 R-{old['replaced_by'] or old['closed_by']} 로 바뀌었거나 끝났습니다. 다시 읽고 적어 주세요.")
        if old["state"] == "confirmed":
            raise Refused(f"{i}번째 기록: R-{old['id']} 는 사람이 맞다고 한 것이라 에이전트가 바꾸지 않습니다. 새 기록으로 적고 사용자에게 알리세요.")
        if old["at"] > at:
            raise Refused(f"{i}번째 기록: R-{old['id']} 가 이 글보다 나중 것이라 바꾸지 않습니다.")
    shared = _open(db, who, space, "records")
    kept = 0
    if old and old["member"] == who.member:                    # 내 글을 바꾼 것은 앞의 글처럼 보인다. 공개한 글이 말없이 사라지지 않게
        shared = max(shared, old["shared"])
    elif old and not shared:                                   # 나만 보는 글로 동료의 글을 가리지 않는다. 따로 남긴다
        old, kept = None, 1
    rid = db.execute("INSERT INTO notes(space,work,kind,text,why,basis,files,origin,member,via,client,app,at,created,masked,shared,gone) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
                     (space, work or None, x["kind"], x["text"], x["why"], x["basis"], json.dumps(x["files"], ensure_ascii=False), origin, who.member, who.via, who.client, who.app, at, stamp(), hits, shared)).lastrowid
    assert rid
    move(db, who, "note", "note", rid, {"gone": 1}, {"gone": 0})
    if old:
        move(db, who, "note_change", "note", old["id"], {"replaced_by": None}, {"replaced_by": rid}, note=f"R-{rid} 로" if shared else "")
    for c in x.get("closes", []):
        o = _note_row(db, who, ref(c, "R"), write=True)
        if o["space"] != space or o["kind"] not in ("next", "blocked"):
            raise Refused(f"{i}번째 기록: closes 에는 이 프로젝트의 남은 일이나 막힘만 적습니다.")
        if o["member"] != who.member and not shared:
            kept += 1
        elif not o["closed_by"] and not o["replaced_by"]:      # 이미 끝난 것은 그대로 둔다
            move(db, who, "note_close", "note", o["id"], {"closed_by": None}, {"closed_by": rid}, note=f"R-{rid} 로" if shared else "")
    if x["kind"] == "done" and (shared or db.execute("SELECT 1 FROM works WHERE id=? AND member=?", (work, who.member)).fetchone()):
        db.execute("UPDATE works SET claimed=? WHERE id=?", (rid, work))
    return {"id": f"R-{rid}", "kind": KIND[x["kind"]], "changed": True, "kept": kept, "need": int(not x["basis"] and x["kind"] in ("progress", "check", "done", "blocked"))}


def _decision(db: sqlite3.Connection, who: Actor, space: int, work: int, x: dict[str, Any], at: str) -> dict[str, Any]:
    """결정과 안 된 시도. 전부터 있던 표에 넣으므로 찾기, 확정, 이유 고치기, 되돌리기, 지우기가 그대로 된다."""
    said = x.get("by") == "user"
    for r in db.execute("SELECT d.id, d.what, w.why FROM decisions d JOIN reasons w ON w.id=d.reason WHERE d.space=? AND d.work IS ? AND d.member=? AND d.kind=? AND d.gone=0 AND d.replaced_by IS NULL", (space, work or None, who.member, x["kind"])):
        if decisions._norm(r["what"]) == decisions._norm(x["text"]) and decisions._norm(r["why"]) == decisions._norm(x["why"]):
            return {"id": f"D-{r['id']}", "kind": KIND[x["kind"]], "changed": False}
    if x.get("closes"):
        raise Refused("closes 는 한 일을 적을 때만 씁니다.")
    old = None
    if x.get("replaces"):
        old = decisions._one(db, who, ref(x["replaces"], "D"), write=True)
        if old["space"] != space or old["kind"] != x["kind"] or old["member"] != who.member or old["state"] == "confirmed":
            raise Refused(f"D-{old['id']} 는 바꾸지 않았습니다. 이 사용자의 확인 전 결정만 이렇게 바꿉니다. 새 결정으로 적으면 사람이 웹에서 어느 것이 바뀐 것인지 고릅니다.")
        if old["replaced_by"] or old["decided"] > at:
            raise Refused(f"D-{old['id']} 는 그새 바뀌었거나 이 글보다 나중 것입니다. 다시 읽고 적어 주세요.")
    rec = _shelf(db, who, space)
    why = db.execute("INSERT INTO reasons(why,why_by,claimed,member,created,record) VALUES(?,?,?,?,?,?)", (x["why"], "inferred" if x["why"] else "none", int(said and bool(x["why"])), who.member, stamp(), rec)).lastrowid
    did = db.execute("INSERT INTO decisions(space,record,member,topic,what,what_by,claimed,reason,alternatives,files,k,decided,created,shared,kind,work,basis,client,app) VALUES(?,?,?,?,?,'inferred',?,?,'[]',?,0,?,?,?,?,?,?,?,?)",
                     (space, rec, who.member, x["topic"] or x["text"][:80], x["text"], int(said), why, json.dumps(x["files"], ensure_ascii=False), at, stamp(), max(_open(db, who, space, "tried" if x["kind"] == "tried" else "decisions"), old["shared"] if old else 0), x["kind"], work or None, x["basis"], who.client, who.app)).lastrowid
    assert did
    db.execute("UPDATE reasons SET decision=? WHERE id=?", (did, why))
    log(db, who, "note", "decision", did)
    if old:
        move(db, who, "replace", "decision", old["id"], {"replaced_by": None}, {"replaced_by": did}, note=f"D-{did} 로 바뀜")
    return {"id": f"D-{did}", "kind": KIND[x["kind"]], "changed": True, "need": int(not x["why"] or not x["basis"])}


def _shelf(db: sqlite3.Connection, who: Actor, space: int) -> int:
    """decisions 는 어느 세션 요약에서 나왔는지를 꼭 적게 되어 있다. 직접 적은 것은 사람 × 프로젝트마다 하나 있는 빈 줄에 건다. 이 줄은 어디에도 보이지 않는다."""
    r = db.execute("SELECT id FROM records WHERE member=? AND session='mcp' AND after=?", (who.member, space)).fetchone()
    return int(r["id"]) if r else db.execute("INSERT INTO records(space,member,client,session,after,upto,tool,started,ended,cut,partial,goal,done,failed,remaining,dropped,created,gone) VALUES(?,?,'','mcp',?,0,'','','',0,0,'','[]','[]','[]',0,?,1)",
                                              (space, who.member, space, stamp())).lastrowid  # type: ignore[return-value]


def prove(store: Store, who: Actor, space_key: str, work: int, key: str, at: str, commit: str, dirty: bool | None, items: list[dict[str, Any]], cautions: list[str]) -> dict[str, Any]:
    """share-info 가 직접 돌린 확인을 공통 작업에 붙인다. 고치지도 지우지도 못한다. 작업의 상태는 바꾸지 않는다."""
    with store.write() as db:
        space = decisions.space_of(db, who, space_key, new=True)
        r = _one(db, who, work, write=True)
        if r["space"] != space:
            raise Refused(f"C-{work} 가 없습니다.")
        what = _digest(space, work, at, commit, dirty, items, cautions)
        if old := once(db, who, key, what):
            return old
        db.execute("INSERT INTO proofs(work,space,member,client,at,created,commit_id,dirty,items,cautions) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (work, space, who.member, who.client, at, stamp(), commit, None if dirty is None else int(dirty), json.dumps(items, ensure_ascii=False), json.dumps(cautions, ensure_ascii=False)))
        log(db, who, "proof", "work", work)
        out = {"work": f"C-{work}"}
        keep(db, who, key, what, out)
        return out


def said(store: Store, who: Actor, space_key: str, ids: list[dict[str, Any]]) -> dict[str, Any]:
    """PC 가 '내가 친 글에 글자 그대로 있다' 고 맞춰 본 결과만 받는다. 문장은 받지 않는다. 본인이 적은 것에만, 올리는 쪽으로만."""
    n = 0
    with store.write() as db:
        space = decisions.space_of(db, who, space_key, new=True)
        for x in ids:
            if m := re.fullmatch(r"R-(\d{1,9})", x["id"]):
                r = db.execute("SELECT id FROM notes WHERE id=? AND space=? AND member=? AND via='mcp' AND origin='claimed' AND gone=0", (int(m[1]), space, who.member)).fetchone()
                if r and x["what"]:
                    n += bool(move(db, who, "said", "note", r["id"], {"origin": "claimed"}, {"origin": "person"}))
            elif m := re.fullmatch(r"D-(\d{1,9})", x["id"]):
                d = db.execute("SELECT * FROM decisions WHERE id=? AND space=? AND member=? AND client<>'' AND gone=0", (int(m[1]), space, who.member)).fetchone()
                if d and x["what"] and d["claimed"]:
                    n += bool(move(db, who, "said", "decision", d["id"], {"what_by": d["what_by"], "claimed": 1}, {"what_by": "said", "claimed": 0}))
                w = db.execute("SELECT * FROM reasons WHERE id=?", (d["reason"],)).fetchone() if d else None
                if w and x["why"] and w["claimed"]:
                    db.execute("UPDATE reasons SET why_by='said', claimed=0 WHERE id=?", (w["id"],))
                    log(db, who, "said", "decision", d["id"], note="이유")
                    n += 1
    return {"matched": n}


# ---- 찾기
def find(store: Store, who: Actor, project: str, query: str = "", kind: str = "", file: str = "", id: str = "", include_old: bool = False, limit: int = 20, offset: int = 0) -> dict[str, Any]:
    with store.read() as db:
        s = access.named(db, who, project)
        if id.strip():
            return _whole(db, store, who, s["id"], id)
        rows = [] if kind in ("decision", "tried") else [_note(r) for r in _notes(db, who, "n.space=?" + ("" if include_old else f" AND {LIVE}") + (" AND n.kind=?" if kind else " AND ?=''"), s["id"], kind)]
    for k in ("decision", "tried"):
        if kind in ("", k):
            rows += [_decided(v) for v in decisions.rows(store, who, s["id"], changed=include_old, kind=k)[0] if _told_here(v)]
    if not kind:
        from . import timeline
        rows += [_told(x) for x in timeline.brief(store, who, s["id"], 1000)]
    f = file.strip().replace("\\", "/").removeprefix("./").casefold().rstrip("/")
    words = [w for w in map(name_key, query.split()) if w][:12]
    got = [r for r in rows if (not f or any((g := x.casefold()) == f or g.endswith("/" + f) or g.startswith(f + "/") for x in r.get("files", [])))
           and all(any(x in name_key(" ".join([r["text"], r.get("why", ""), r["basis"], *r.get("files", [])])) for x in _forms(w)) for w in words)]
    got.sort(key=lambda r: r["at"], reverse=True)
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"total": len(got), "items": [{**r, "text": r["text"] if len(r["text"]) <= 200 else r["text"][:199] + "…"} for r in got[offset:offset + limit]]}
    if offset + limit < len(got):
        out["next_offset"] = offset + limit
    return out


def _told(x: dict[str, Any]) -> dict[str, Any]:
    """세션 요약을 기록과 같은 칸으로. 자세한 것은 id 로 읽는다."""
    parts = [x["title"], *(f"{k}: " + "; ".join(x[f]) for k, f in (("한 일", "did"), ("정한 것", "decisions"), ("막힘", "blocked"), ("남은 일", "remaining"), ("안 된 것", "did_not_work"), ("확인", "checks"), ("커밋", "commits")) if f in x)]
    return {"id": x["id"], "kind": x["kind"], "text": " / ".join(p for p in parts if p), "who_said": "세션에서 저절로 모음", "state": x["state"], "basis": x["how"], "files": x.get("files", []), "by": x["by"], "ai": x["ai"], "at": x["at"],
            **({"work": x["work"]} if "work" in x else {}), **({"scope": x["scope"]} if "scope" in x else {})}


def _whole(db: sqlite3.Connection, store: Store, who: Actor, space: int, id: str) -> dict[str, Any]:
    letter = id.strip()[:1].upper()
    if letter == "C":
        r = _one(db, who, ref(id, "C"))
        if r["space"] != space:
            raise Refused(f"C-{r['id']} 가 없습니다.")
        return {**_head(r), **_brief(db, store, who, space, r["id"], 30)}
    if letter == "D":
        d = decisions._one(db, who, ref(id, "D"))
        if d["space"] != space:
            raise Refused(f"D-{d['id']} 가 없습니다.")
        return {**_decided(decisions._view(d, who.member)), "changes": history(db, "decision", d["id"])}
    if letter == "S":
        from . import timeline
        got = [x for x in timeline.brief(store, who, space, 1000) if x["id"] == f"S-{ref(id, 'S')}"]
        if not got:
            raise Refused(f"S-{ref(id, 'S')} 가 없습니다.")
        return got[0]
    r = _note_row(db, who, ref(id, "R"))
    if r["space"] != space:
        raise Refused(f"R-{r['id']} 가 없습니다.")
    before = [_note(x) for x in _notes(db, who, "n.replaced_by=?", r["id"])]
    return {**_note(r), "changes": history(db, "note", r["id"]), **({"before": before} if before else {})}


def history(db: sqlite3.Connection, kind: str, target: int) -> list[dict[str, str]]:
    from .web import ACTIONS
    return [{"at": c["ts"], "what": ACTIONS.get(c["action"], c["action"]) + (f" ({c['note']})" if c["note"] else ""), "by": c["who"] + (f" · {c['app'] or c['client']}" if c["via"] == "mcp" else " (웹)")}
            for c in db.execute("SELECT c.*, m.name AS who FROM changes c JOIN members m ON m.id=c.member WHERE c.kind=? AND c.target=? ORDER BY c.seq", (kind, target))]


# ---- 사람이 웹에서 하는 것
def _person(who: Actor) -> None:
    if not who.person:
        raise Refused("확인하고 고치고 지우는 것은 사람이 웹 화면에서만 합니다.")


def note_page(store: Store, who: Actor, rid: int) -> dict[str, Any]:
    """기록 하나. 작업에 잇지 않은 것도 여기서 본다. 앞뒤로 바뀐 글도 함께."""
    with store.read() as db:
        r = _note_row(db, who, rid)
        role = db.execute("SELECT role FROM reach WHERE space=? AND member=?", (r["space"], who.member)).fetchone()["role"]
        w = db.execute(_WORK + f"WHERE w.id=? AND {_seen(who, 'w')}", (r["work"],)).fetchone() if r["work"] else None
        chain, at = [], rid
        while p := db.execute(_NOTE + f"WHERE n.replaced_by=? AND {_seen(who, 'n')}", (at,)).fetchone():
            chain.append(note_view(p, who))
            at = p["id"]
        return {**note_view(r, who), "can": role != "read", "title": w["title"] if w else "", "before": chain}


def judge(store: Store, who: Actor, rid: int, state: str) -> tuple[int, int]:
    """돌려주는 것은 그 기록이 든 작업(없으면 0)과 프로젝트."""
    _person(who)
    if state not in CHECK:
        raise Refused("맞는지 틀린지 골라 주세요.")
    with store.write() as db:
        r = _note_row(db, who, rid, write=True)
        if r["state"] != state:
            move(db, who, {"confirmed": "note_ok", "rejected": "note_no", "open": "reopen"}[state], "note", rid, {"state": r["state"]}, {"state": state})
        return int(r["work"] or 0), int(r["space"])


def erase(store: Store, who: Actor, rid: int) -> tuple[int, int]:
    """적은 본인이 글을 지운다. 되돌릴 수 없고, 지웠다는 기록만 남는다."""
    _person(who)
    with store.write() as db:
        r = _note_row(db, who, rid, write=True)
        if r["member"] != who.member:
            raise Refused("기록은 적은 본인만 지울 수 있습니다.")
        db.execute("UPDATE notes SET text='', why='', basis='', files='[]', gone=1 WHERE id=?", (rid,))
        db.execute("UPDATE works SET claimed=NULL WHERE claimed=?", (rid,))
        log(db, who, "discard", "note", rid)
        return int(r["work"] or 0), int(r["space"])


def set_state(store: Store, who: Actor, cid: int, state: str) -> None:
    """끝, 그만둠, 다시 열기. 에이전트의 '다 했다' 는 보고만으로는 바뀌지 않는다."""
    _person(who)
    if state not in STATE:
        raise Refused("상태를 골라 주세요.")
    with store.write() as db:
        r = _one(db, who, cid, write=True)
        if r["state"] != state or r["claimed"]:
            move(db, who, "work_state", "work", cid, {"state": r["state"], "claimed": r["claimed"]}, {"state": state, "claimed": None}, note=STATE[state])
            db.execute("UPDATE works SET holder=NULL, holder_ai='', held=NULL, last=? WHERE id=?", (stamp(), cid))


def write(store: Store, who: Actor, cid: int, kind: str, text: str, why: str = "") -> None:
    _person(who)
    with store.read() as db:
        space = _one(db, who, cid)["space"]
    save(store, who, "", [{"kind": kind, "text": text, "why": why, "basis": "", "files": []}], work=f"C-{cid}", space=space, release=True) if kind in ("progress", "next", "blocked") else _nope()


def _nope() -> None:
    raise Refused("종류를 골라 주세요.")


def listing(store: Store, who: Actor, space: int) -> list[dict[str, Any]]:
    with store.read() as db:
        return [{**_head(r), "cid": r["id"], "raw": r["state"], "claimed": bool(r["claimed"]), "gone": False} for r in db.execute(_WORK + f"WHERE w.space=? AND {_seen(who, 'w')} ORDER BY w.state='doing' DESC, w.last DESC LIMIT 50", (space,))]


def page(store: Store, who: Actor, cid: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, cid)
        role = db.execute("SELECT role FROM reach WHERE space=? AND member=?", (r["space"], who.member)).fetchone()["role"]
        got = [v for kind in ("decision", "tried") for v in decisions.rows(store, who, r["space"], changed=True, kind=kind)[0] if v["work"] == cid]
        notes = [note_view(n, who) for n in _notes(db, who, "n.work=?", cid)]
        return {**_head(r), "cid": cid, "raw": r["state"], "claimed": bool(r["claimed"]), "pid": r["space"], "author_ai": _ai(r), "can": role != "read", "proofs": _proofs(db, who, "p.work=?", cid, limit=20),
                "sessions": [x for x in decisions.records(store, who, None, 500, space=r["space"]) if x["work"] == cid and not x["gone"]],
                "sure": [v for v in got if v["state"] == "확정"], "open": [v for v in got if v["state"] != "확정"], "notes": notes}


def waiting(store: Store, who: Actor) -> list[dict[str, Any]]:
    """에이전트가 다 했다고 한 공통 작업."""
    with store.read() as db:
        return [{**_head(r), "cid": r["id"]} for r in db.execute(_WORK + f"WHERE w.state='doing' AND w.claimed IS NOT NULL AND {_seen(who, 'w')} ORDER BY w.last DESC LIMIT 20")]
