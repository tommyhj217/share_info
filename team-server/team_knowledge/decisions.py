"""자동으로 모은 세션 요약과 결정.

- 모은 것은 처음에 본인만 본다. 본인이 웹에서 고르거나, 그 프로젝트의 자동 공유를 켜 둔 때만 팀에 보인다.
- 팀에 보여도 '확인 전' 이고, 사람이 웹에서 확인해야 확정이다.
- 남의 공유하지 않은 것은 목록 · 찾기 · 건수 · 변경 기록 어디에도 나오지 않는다. 번호로 물어도 없는 것과 같은 답을 준다.
- 똑같은 결정만 저절로 묶어 보인다. 비슷한 것은 후보로만 내고 사람이 고른다.
- 본인이 나중에 자기 말로 바꾼 결정과 더한 이유는 그 결정에 바로 넣는다. 번호는 그대로이고 바꾸기 전 내용은 이력으로 남는다. 되돌리기는 본인만 한다.
- 그 밖에 바뀐 결정은 사람이 고른다. 옛것을 지우지 않고 새것의 번호를 단다.
- 대화에서 말한 지식(kind='fact')도 같은 표에 둔다. 이유와 대안이 없고, 늘 본인만 본다. 팀에는 본인이 '팀 지식으로 올리기' 를 누를 때만 제안으로 간다.
- 해 봤지만 안 된 것(kind='tried')도 같은 표에 둔다. 이어진 파일이 있는 것만이고, 본인이 공유하면 같은 파일을 여는 팀원의 에이전트에게 간다.
- 세션의 대화는 저장하지 않는다. 본인이 한 말의 문장도 저장하지 않고, 말한 것이라는 표시와 몇 번째 요청인지만 남긴다.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Any

from . import access
from .store import Actor, Refused, Store, log, move, name_key, stamp, state_of, text_field
from .summarize import Known, attempt, cover
from .usage import summaries

WHAT_BY = {"said": "말한 것", "agreed": "동의함", "inferred": "AI 추정"}
CLAIMED = "사람이 말했다고 AI가 적음"                                # 에이전트가 MCP 로 적었고, 친 글과 아직 맞춰 보지 못한 것
WHY_BY = {"said": "말한 것", "inferred": "AI 추정", "none": "이유 미확인"}
PROOF = {"check": "그때 확인이 실패한 기록이 있음", "said": "본인이 말함", "note": "작업 메모에 적힘", "ai": "AI 의 답에 적힘", "": ""}
STATE = {"open": "확인 전", "confirmed": "확정", "rejected": "틀림"}
CHECK = {"open": "확인 전", "confirmed": "사람이 맞다고 함", "rejected": "틀림"}      # 세션 요약
ORIGIN = {"ai": "서버가 대화를 AI 로 요약함", "auto": "PC 가 세션의 기록에서 규칙으로 뽑음 (AI 요약 아님)"}
# 처음 내용은 decisions 에, 바뀐 내용은 wordings 에 있다. 이름이 겹치면 앞의 칸이 쓰인다
def _rows(who: Actor) -> str:
    return ("SELECT coalesce(x.what,d.what) AS what, coalesce(x.what_by,d.what_by) AS what_by, coalesce(x.alternatives,d.alternatives) AS alternatives, coalesce(x.files,d.files) AS files, "
            "coalesce(x.k,d.k) AS k, coalesce(x.decided,d.decided) AS decided, d.*, s.name AS project, f.name AS field, m.name AS author, w.why, w.why_by, w.claimed AS why_claimed, r.tool, r.started, " + _seen(who, "n") + " AS new_seen FROM decisions d "
            "JOIN spaces s ON s.id=d.space LEFT JOIN spaces f ON f.id=s.field JOIN members m ON m.id=d.member JOIN reasons w ON w.id=d.reason LEFT JOIN wordings x ON x.id=d.wording JOIN records r ON r.id=coalesce(x.record,d.record) "
            "LEFT JOIN decisions n ON n.id=d.replaced_by ")


def _seen(who: Actor, t: str = "d") -> str:
    """공유한 것과 내 것. 어느 쪽이든 그 프로젝트를 볼 수 있을 때만이고, 구성원에서 제거되면 내 것도 막힌다."""
    return f"({t}.gone=0 AND ({t}.shared=1 OR {t}.member={int(who.member or 0)}) AND {access.row(who, t)})"


def _norm(s: str) -> str:
    """똑같은 글인지 견주는 꼴. 띄어쓰기, 대소문자, 문장 부호 차이만 봐준다."""
    return re.sub(r"[\s.,;:!?'\"`“”‘’()\[\]{}…·]+", "", unicodedata.normalize("NFKC", s).casefold())


# ---- 프로젝트
def register(store: Store, who: Actor, key: str, name: str, join: bool = False) -> dict[str, Any]:
    """저장소 주소의 지문(key)으로 같은 프로젝트를 가린다. 이름만 같으면 짐작하지 않고 묻는다. 처음 등록하면 등록한 사람만 보는 새 프로젝트가 된다."""
    assert who.member
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise Refused("프로젝트를 가리는 값이 맞지 않습니다.")
    name = text_field("프로젝트 이름", name, 40, one_line=True)[0]
    with store.write() as db:
        r = db.execute("SELECT s.id, s.name, s.summary FROM repos p JOIN spaces s ON s.id=p.space WHERE p.key=?", (key,)).fetchone()
        if r:
            if not access.seen(db, who, r["id"]):
                raise Refused("이 저장소를 서버의 프로젝트에 잇지 못했습니다. 팀에서 쓰는 프로젝트라면 관리하는 사람에게 웹의 '프로젝트' 화면에서 구성원으로 더해 달라고 한 뒤 다시 실행하세요.")
            return {"id": f"P-{r['id']}", "name": r["name"], "same_name": False, "summary": bool(r["summary"]) and summaries(), "auto": True}
        s = access.find(db, who, name)
        if s and not join and db.execute("SELECT 1 FROM repos WHERE space=?", (s["id"],)).fetchone():
            return {"name": s["name"], "same_name": True}
        sid = s["id"] if s else access.create(db, who, name)
        access.need(db, who, sid)
        db.execute("INSERT INTO repos(key,space,member,created) VALUES(?,?,?,?)", (key, sid, who.member, stamp()))
        log(db, who, "repo_add", "server", 0, note=s["name"] if s else name)
        return {"id": f"P-{sid}", "name": s["name"] if s else name, "same_name": False, "summary": bool(s and s["summary"]) and summaries(), "auto": True}


def space_of(db: sqlite3.Connection, who: Actor, key: str, new: bool = False) -> int:
    """저장소의 프로젝트. 볼 수 없으면 등록하지 않은 것과 같은 답을 준다. new 면 새 기록을 더할 수 있는지도 본다."""
    r = db.execute(f"SELECT p.space FROM repos p WHERE p.key=? AND {access.can(who, 'p.space')}", (key,)).fetchone()
    if r and new:
        access.need(db, who, r["space"], new=True)
    if not r:
        raise Refused("서버에 등록하지 않았거나 볼 수 없는 프로젝트입니다. 구성원인지 웹의 '프로젝트' 에서 보고, 처음이면 저장소에서 `share-info team on` 을 다시 실행하세요.")
    return int(r["space"])


def set_field(store: Store, who: Actor, project: int, name: str) -> None:
    """프로젝트가 어느 분야인지. 분야로 찾을 때 쓴다."""
    if not who.person:
        raise Refused("분야는 사람이 웹 화면에서만 정합니다.")
    name = text_field("분야 이름", name, 40, one_line=True, empty=True)[0]
    with store.write() as db:
        s = db.execute(f"SELECT name FROM spaces s WHERE id=? AND kind='project' AND {access.can(who, 's.id')}", (project,)).fetchone()
        if not s:
            raise Refused("그런 프로젝트가 없습니다.")
        access.need(db, who, project)
        f = None
        if name:
            r = db.execute("SELECT id FROM spaces WHERE kind='field' AND name_key=?", (name_key(name),)).fetchone()
            f = r["id"] if r else db.execute("INSERT INTO spaces(kind,name,name_key) VALUES('field',?,?)", (name, name_key(name))).lastrowid
        db.execute("UPDATE spaces SET field=? WHERE id=?", (f, project))
        log(db, who, "field_set", "project", project, note=f"{s['name']} → {name or '없음'}")


def set_auto(store: Store, who: Actor, project: int, decisions: bool, records: bool, tried: bool = False) -> None:
    """내 것의 자동 공유. 켠 뒤에 모인 것부터 적용한다. 지난 것과 다른 사람 것은 그대로다."""
    if not who.person:
        raise Refused("자동 공유는 사람이 웹 화면에서만 켭니다.")
    with store.write() as db:
        s = db.execute(f"SELECT name FROM spaces s WHERE id=? AND kind='project' AND {access.can(who, 's.id')}", (project,)).fetchone()
        if not s:
            raise Refused("그런 프로젝트가 없습니다.")
        access.need(db, who, project)
        db.execute("INSERT INTO sharing(member,space,decisions,records,tried) VALUES(?,?,?,?,?) ON CONFLICT(member,space) DO UPDATE SET decisions=excluded.decisions, records=excluded.records, tried=excluded.tried",
                   (who.member, project, int(decisions), int(records), int(tried)))
        log(db, who, "auto_share", "server", 0, note=f"{s['name']}: 결정 {'켬' if decisions else '끔'}, 요약 {'켬' if records else '끔'}, 안 된 것 {'켬' if tried else '끔'}")


def auto(store: Store, who: Actor, project: int) -> bool:
    """이 프로젝트에서 내 것이 모두 저절로 공개되나."""
    with store.read() as db:
        r = db.execute("SELECT decisions AND records AND tried FROM sharing WHERE member=? AND space=?", (who.member, project)).fetchone()
        return bool(r and r[0])


def projects(store: Store, who: Actor) -> list[dict[str, Any]]:
    """내가 기록을 보내는 프로젝트와 자동 공유 상태."""
    with store.read() as db:
        return [dict(r) for r in db.execute(
            "SELECT s.id, s.name, coalesce(f.name,'') AS field, coalesce(a.decisions,0) AS decisions, coalesce(a.records,0) AS records, coalesce(a.tried,0) AS tried FROM spaces s LEFT JOIN spaces f ON f.id=s.field "
            f"LEFT JOIN sharing a ON a.space=s.id AND a.member=:m WHERE s.kind='project' AND {access.can(who, 's.id')} AND (EXISTS(SELECT 1 FROM repos p WHERE p.space=s.id AND p.member=:m) "
            "OR EXISTS(SELECT 1 FROM records r WHERE r.space=s.id AND r.member=:m AND r.session<>'mcp')) ORDER BY s.name", {"m": who.member})]


# ---- 모으기
def had(store: Store, who: Actor, session: str, after: int) -> dict[str, Any] | None:
    """이미 받은 부분이면 그 답. 답이 가는 길에 끊겨 다시 보낸 것을 두 번 요약하지 않는다."""
    with store.read() as db:
        r = db.execute("SELECT id, upto FROM records WHERE member=? AND session=? AND after=?", (who.member, session, after)).fetchone()
        return {"record": r["id"], "upto": r["upto"], "decisions": [], "again": True} if r else None


def collect(store: Store, who: Actor, p: dict[str, Any], got: dict[str, Any]) -> dict[str, Any]:
    """요약과 결정만 저장한다. p 에서 쓰는 것은 세션의 겉모습(도구, 시각, 어디까지)뿐이고 대화 줄은 여기에 오지 않는다."""
    assert who.member
    with store.write() as db:
        space = space_of(db, who, p["project"], new=True)
        if r := db.execute("SELECT id, upto FROM records WHERE member=? AND session=? AND after=?", (who.member, p["session"], p["after"])).fetchone():
            return {"record": r["id"], "upto": r["upto"], "decisions": [], "again": True}
        auto = db.execute("SELECT decisions, records, tried FROM sharing WHERE member=? AND space=?", (who.member, space)).fetchone() or {"decisions": 0, "records": 0, "tried": 0}
        work = p.get("work") or None
        if work and not db.execute("SELECT 1 FROM works WHERE id=? AND space=? AND gone=0", (work, space)).fetchone():
            work = None                                            # 다른 프로젝트의 작업에는 잇지 않는다
        rid = db.execute("INSERT INTO records(space,member,client,session,after,upto,tool,started,ended,cut,partial,goal,done,failed,remaining,dropped,created,shared,origin,app,work,blocked,commits,checks,files,masked) "
                         "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (space, who.member, who.client, p["session"], p["after"], p["upto"], p["tool"], p["started"], p["ended"], int(p["cut"]), int(p["partial"]), got["goal"],
                          *(json.dumps(got[k], ensure_ascii=False) for k in ("done", "failed", "remaining")), got["dropped"], stamp(), auto["records"], p.get("origin", "ai"), who.app, work,
                          *(json.dumps(got.get(k, []), ensure_ascii=False) for k in ("blocked", "commits", "checks", "files")), got.get("masked", 0))).lastrowid
        assert rid
        log(db, who, "collect", "record", rid, note="자동 공유" if auto["records"] else "")
        out, names, unplaced = [], {}, list(got.get("unplaced", []))

        def add(d: dict[str, Any], kind: str = "decision") -> None:
            shared = {"decision": auto["decisions"], "tried": auto["tried"]}.get(kind, 0)
            why = db.execute("INSERT INTO reasons(why,why_by,member,created,record) VALUES(?,?,?,?,?)", (d["why"], d["why_by"], who.member, stamp(), rid)).lastrowid
            did = db.execute("INSERT INTO decisions(space,record,member,topic,what,what_by,reason,alternatives,files,k,decided,created,shared,kind,proof) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (space, rid, who.member, d["topic"], d["what"], d["what_by"], why, json.dumps(d["alternatives"], ensure_ascii=False), json.dumps(d["files"], ensure_ascii=False),
                              d["k"], d["t"] or p["ended"], stamp(), shared, kind, d.get("proof", ""))).lastrowid
            assert did
            db.execute("UPDATE reasons SET decision=? WHERE id=?", (did, why))
            if work:
                db.execute("UPDATE decisions SET work=? WHERE id=?", (work, did))
            log(db, who, "collect", "decision", did, note="자동 공유" if shared else "")
            names[d.get("name") or ""] = did
            if kind != "tried":
                out.append(_where(did, d))
        def change(d: dict[str, Any], kind: str = "decision") -> None:
            did = names.get(d["of"]) or (int(d["of"][2:]) if re.fullmatch(r"D-\d+", d["of"]) else 0)
            live = _live(db, who, space, d["t"], kind)             # 모델이 답하는 동안 바뀌었을 수 있어 여기서 다시 본다
            old = next((r for r in live if r["id"] == did), None)
            if old:
                hit = [_revise(db, who, rid, r, d) for r in live if _norm(r["what"]) == _norm(old["what"])]      # 똑같아서 한 줄로 보이던 내 결정들은 함께 바뀐다
                if any(hit):
                    out.append({**_where(did, d), "changed": True})
            elif d["what"]:
                add(d, kind)
            else:
                unplaced.append({"why": d["why"], "near": []})

        if p.get("origin") == "auto":                              # 에이전트가 MCP 로도 적은 것, 앞의 세션에서 이미 모은 것은 다시 만들지 않는다
            old = [(r["kind"], _norm(r["what"]), _norm(r["why"])) for kind in ("decision", "tried") for r in _live(db, who, space, kind=kind)]
            got = {**got, **{k: [d for d in got.get(k, []) if not any(x == kind and w == _norm(d["what"]) and (not d["why"] or y == _norm(d["why"])) for x, w, y in old)] for k, kind in (("decisions", "decision"), ("tried", "tried"))}}
        for d in got["decisions"]:
            add(d)
        for d in got.get("changes", []):
            change(d)
        unplaced = [{**x, "near": [n for i in x["near"] if (n := f"D-{names[i]}" if i in names else i)[0] == "D"]} for x in unplaced]
        names.clear()
        for d in got.get("facts", []):
            add(d, "fact")
        for d in got.get("fact_changes", []):
            change(d, "fact")
        for d in got.get("tried", []):
            add(d, "tried")
        db.execute("UPDATE records SET unplaced=? WHERE id=?", (json.dumps(unplaced, ensure_ascii=False), rid))
        return {"record": rid, "upto": p["upto"], "decisions": out, "again": False}


def _live(db: sqlite3.Connection, who: Actor, space: int, until: str = "", kind: str = "decision") -> list[sqlite3.Row]:
    """대화로 바꿀 수 있는 결정: 본인 것이고, 지금 살아 있고, 그 말보다 나중에 정한 것이 아닌 것. 팀원의 결정은 넣지 않는다."""
    return [r for r in db.execute(_rows(who) + "WHERE d.kind=? AND d.member=? AND d.space=? AND d.gone=0 AND d.replaced_by IS NULL AND d.state<>'rejected' ORDER BY d.id", (kind, who.member, space)) if not until or r["decided"] <= until]


def own(store: Store, who: Actor, key: str, session: str, kind: str = "decision") -> list[Known]:
    """요약할 때 모델에게 함께 보일 내 결정. 똑같은 것은 하나만."""
    with store.read() as db:
        here = {r["id"] for r in db.execute("SELECT id FROM records WHERE member=? AND session=?", (who.member, session))}
        out: dict[str, Known] = {}
        for r in _live(db, who, space_of(db, who, key), kind=kind):
            out.setdefault(_norm(r["what"]), Known(f"D-{r['id']}", r["topic"], r["what"], r["why"], r["what_by"], r["decided"], r["record"] in here))
        return list(out.values())


def nearest(have: list[Known], said: str, most: int = 80) -> list[Known]:
    """모델에게 보일 만큼만. 대화의 낱말이 든 것, 최근 것 차례로."""
    return sorted(have, key=lambda k: (k.here, cover(f"{k.topic} {k.what}", said), k.t), reverse=True)[:most] if len(have) > most else have


def _revise(db: sqlite3.Connection, who: Actor, rid: int, old: sqlite3.Row, d: dict[str, Any]) -> bool:
    """본인 말로 확인된 것을 기존 결정에 넣는다. 바꾸기 전 내용과 이유는 그대로 남고, 변경 하나로 되돌릴 수 있다."""
    assert who.member
    before = {"wording": old["wording"], "reason": old["reason"], "state": old["state"]}
    to: dict[str, Any] = {}
    why, new = d["why"], bool(d["what"]) and _norm(d["what"]) != _norm(old["what"])
    if new or d["what"] and old["what_by"] != "said":
        files = list(dict.fromkeys([*json.loads(old["files"]), *d["files"]]))[:20]
        to["wording"] = db.execute("INSERT INTO wordings(decision,record,what,what_by,alternatives,files,k,decided,created) VALUES(?,?,?,?,?,?,?,?,?)",
                                   (old["id"], rid, d["what"], d["what_by"], json.dumps(d["alternatives"], ensure_ascii=False) if new else old["alternatives"], json.dumps(files, ensure_ascii=False), d["k"], d["t"], stamp())).lastrowid
    if not new and why and old["why_by"] == "said" and not d["swap"]:
        why = old["why"] if _norm(why) in _norm(old["why"]) else why if _norm(old["why"]) in _norm(why) else f"{old['why']}, {why}"
        why = why if len(why) <= 500 else d["why"]
    if new or why and (old["why_by"] != "said" or _norm(why) != _norm(old["why"])):      # 새 내용에 옛 이유를 붙여 두지 않는다
        to["reason"] = db.execute("INSERT INTO reasons(decision,why,why_by,member,created,record) VALUES(?,?,?,?,?,?)", (old["id"], why, d["why_by"], who.member, stamp(), rid)).lastrowid
    if not to:
        return False
    if old["state"] == "confirmed":                                # 사람이 확인한 것은 바꾸기 전 내용이다
        to["state"] = "open"
    move(db, who, "revise" if new else "why_said", "decision", old["id"], before, to)
    return True


def _past(db: sqlite3.Connection, r: sqlite3.Row, me: int | None) -> list[dict[str, Any]]:
    """바꾸기 전의 내용과 이유, 나중 것부터. 변경 기록을 처음부터 따라가며 만든다. 남에게는 공유한 동안의 것만 보인다."""
    did = r["id"]
    log_rows = [(json.loads(c["before"]), json.loads(c["after"]), c["ts"]) for c in db.execute("SELECT before, after, ts FROM changes WHERE kind='decision' AND target=? AND after IS NOT NULL ORDER BY seq", (did,))]
    first = next((b["shared"] for b, _, _ in log_rows if "shared" in b), r["shared"])
    now = {"wording": None, "reason": db.execute("SELECT min(id) FROM reasons WHERE decision=?", (did,)).fetchone()[0], "shared": first}
    seen: dict[tuple[Any, Any], tuple[bool, str]] = {}
    for b, a, ts in [*log_rows, ({}, {}, "")]:
        at = (now["wording"], now["reason"])
        seen[at] = (bool(now["shared"]) or seen.pop(at, (False, ""))[0], ts)
        now |= {k: a[k] for k in ("wording", "reason", "shared") if k in a}
    seen.pop((r["wording"], r["reason"]), None)
    out = []
    for (w, y), (shown, ts) in reversed(seen.items()):
        if not shown and r["member"] != me:
            continue
        x = db.execute("SELECT what, what_by, decided FROM wordings WHERE id=?", (w,)).fetchone() if w else db.execute("SELECT what, what_by, decided FROM decisions WHERE id=?", (did,)).fetchone()
        why = db.execute("SELECT why, why_by FROM reasons WHERE id=?", (y,)).fetchone()
        out.append({"id": f"D-{did}", "what": x["what"], "what_by": WHAT_BY[x["what_by"]], "why": why["why"], "why_by": WHY_BY[why["why_by"]], "decided": x["decided"][:10], "until": ts})
    return out


def _where(did: int, d: dict[str, Any]) -> dict[str, Any]:
    return {"id": did, "line": d.get("line", 0), "said_line": d.get("said_line", 0), "why_line": d.get("why_line", 0)}


# ---- 보기
def _view(r: sqlite3.Row, me: int | None) -> dict[str, Any]:
    return {"id": f"D-{r['id']}", "did": r["id"], "project": r["project"], "field": r["field"] or "", "topic": r["topic"], "what": r["what"], "what_by": CLAIMED if r["claimed"] else WHAT_BY[r["what_by"]],
            "why": r["why"], "why_by": CLAIMED if r["why_claimed"] else WHY_BY[r["why_by"]], "basis": r["basis"], "ai": " · ".join(x for x in (r["app"], r["client"]) if x), "at": r["decided"], "work": r["work"] or 0,
            "alternatives": [{"what": a["what"], "why": a["why"], "why_by": WHY_BY[a["why_by"]]} for a in json.loads(r["alternatives"])],
            "files": json.loads(r["files"]), "by": r["author"], "decided": r["decided"][:10], "evidence": (f"{r['author']} 의 {r['app'] or r['client']} 가 적음. 근거: {r['basis'] or '확인 필요'}") if r["client"] else f"{r['author']} 의 {r['tool']} 세션, {r['k']}번째 요청" if r["k"] else f"{r['author']} 의 {r['tool']} 세션",
            "state": "바뀜" if r["replaced_by"] else STATE[r["state"]], "scope": "팀" if r["shared"] else "나만 보임",
            "kind": r["kind"], "entry": r["entry"], "proof": PROOF[r["proof"]],
            "replaced_by": f"D-{r['replaced_by']}" if r["replaced_by"] and r["new_seen"] else ""}


def _same_key(v: dict[str, Any]) -> tuple[Any, ...]:
    """결정과 이유와 버린 대안이 모두 똑같은가. 이유가 다르면 묶지 않는다 (한쪽 이유가 가려진다)."""
    return (v["project"], _norm(v["what"]), _norm(v["why"]), tuple(sorted((_norm(a["what"]), _norm(a["why"])) for a in v["alternatives"])), tuple(sorted(v["files"])) if v["kind"] == "tried" else ())


def group(rows: list[dict[str, Any]], same: set[tuple[int, int]] | None = None) -> list[dict[str, Any]]:
    """똑같은 것과 사람이 같다고 한 것을 한 줄로. 볼 수 있는 것만 받아서 묶으므로 남의 것이 새지 않는다."""
    head: dict[int, int] = {}
    seen: dict[tuple[Any, ...], int] = {}

    def top(i: int) -> int:
        while head.get(i, i) != i:
            i = head[i]
        return i
    for v in rows:
        head[v["did"]] = v["did"]
        if v["state"] != "바뀜":                                   # 바뀐 것은 지금 결정과 한 줄이 되지 않는다
            head[v["did"]] = top(seen.setdefault(_same_key(v), v["did"]))
    live = {v["did"] for v in rows if v["state"] != "바뀜"}
    for a, b in sorted(same or ()):
        if a in live and b in live:
            x, y = top(a), top(b)
            head[max(x, y)] = min(x, y)
    out: dict[int, dict[str, Any]] = {}
    for v in rows:
        t = top(v["did"])
        if t in out:
            out[t]["also"].append({"id": v["id"], "by": v["by"], "decided": v["decided"], "why": v["why"], "why_by": v["why_by"]})
        else:
            out[t] = {**v, "also": []}
    return list(out.values())


def _judged(db: sqlite3.Connection, where: str = "") -> set[tuple[int, int]]:
    """사람이 견준 짝. 그 뒤에 어느 한쪽의 내용이 바뀌었으면 다시 물어야 하므로 뺀다."""
    return {(p["a"], p["b"]) for p in db.execute(f"SELECT a, b FROM pairs {where or 'WHERE 1'} AND NOT EXISTS(SELECT 1 FROM decisions d JOIN wordings x ON x.id=d.wording WHERE d.id IN (pairs.a,pairs.b) AND x.created>pairs.created)")}


def rows(store: Store, who: Actor, project: int = 0, changed: bool = False, kind: str = "decision") -> tuple[list[dict[str, Any]], set[tuple[int, int]]]:
    with store.read() as db:
        got = [_view(r, who.member) for r in db.execute(
            _rows(who) + f"WHERE {_seen(who)} AND d.kind=? AND d.state<>'rejected' AND (?=0 OR d.space=?) AND (? OR d.replaced_by IS NULL) ORDER BY d.state='confirmed' DESC, coalesce(x.decided,d.decided) DESC, d.id DESC",
            (kind, project, project, changed))]
        return got, _judged(db, "WHERE verdict='same'")


def search(store: Store, who: Actor, query: str = "", project: str = "", field: str = "", file: str = "", include_changed: bool = False, limit: int = 20, offset: int = 0, kind: str = "decision") -> dict[str, Any]:
    """'왜 이렇게 했지' 를 찾는 곳. 낱말이 모두 든 것을 먼저, 없으면 절반 넘게 든 것을 준다."""
    from .knowledge import _forms
    got, same = rows(store, who, changed=include_changed, kind=kind)
    f = file.strip().replace("\\", "/").removeprefix("./").casefold()
    got = [v for v in got if (not project.strip() or name_key(v["project"]) == name_key(project)) and (not field.strip() or name_key(v["field"]) == name_key(field))
           and (not f or any(x.casefold() == f or x.casefold().endswith("/" + f) or x.casefold().startswith(f.rstrip("/") + "/") for x in v["files"]))]
    words = list(dict.fromkeys(w for w in map(name_key, query.split()) if w))[:12]
    full, part = [], []
    for v in got:
        body = name_key(" ".join([v["topic"], v["what"], v["why"], v["project"], v["field"], *v["files"], *(a["what"] + a["why"] for a in v["alternatives"])]))
        hit = sum(any(x in body for x in _forms(w)) for w in words)
        (full if hit == len(words) else part if hit * 2 >= len(words) else []).append(v)
    items = group(full or part, same)
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"total": len(items), "items": items[offset:offset + limit]}
    if part and not full:
        out["note"] = "낱말이 모두 든 결정은 없어 일부만 맞는 것입니다."
    if offset + limit < len(items):
        out["next_offset"] = offset + limit
    return out


def made(v: dict[str, Any]) -> dict[str, Any]:
    """에이전트가 MCP 로 적은 것이면 어느 AI 가, 언제, 무엇을 보고."""
    return {"ai": v["ai"], "at": v["at"], "basis": v["basis"] or "확인 필요"} if v["ai"] else {}


def for_agent(v: dict[str, Any]) -> dict[str, Any]:
    """에이전트에게 나가는 꼴. 누가 정했는지를 글에 붙여 떼어 읽지 못하게 한다."""
    if v["kind"] == "fact":
        return {"id": v["id"], "kind": "fact", "project": v["project"], "topic": v["topic"], "decision": f"[{v['what_by']}] {v['what']}", "why": "", "state": v["state"], "files": [], "by": v["by"], "decided": v["decided"],
                "scope": "나만 보임. 다른 곳에 옮겨 적지 마세요"} | ({"team_knowledge": f"K-{v['entry']}"} if v["entry"] else {})
    if v["kind"] == "tried":
        return {"id": v["id"], "kind": "tried", "project": v["project"], "did_not_work": v["what"], "why": v["why"], "proof": v["proof"] or v["basis"] or "확인 필요", "state": v["state"], "files": v["files"], "by": v["by"], "decided": v["decided"]} | made(v) | (
            {"scope": "나만 보임. 다른 곳에 옮겨 적지 마세요"} if v["scope"] != "팀" else {}) | ({"also": [f"{a['id']} {a['by']} {a['decided']}" for a in v["also"]]} if v.get("also") else {})
    out = {"id": v["id"], "project": v["project"], "topic": v["topic"], "decision": f"[{v['what_by']}] {v['what']}", "why": f"[{v['why_by']}] {v['why']}".strip(), "state": v["state"],
           "files": v["files"], "by": v["by"], "decided": v["decided"]} | made(v)
    if v["alternatives"]:
        out["rejected"] = [f"{a['what']}: [{a['why_by']}] {a['why']}".strip() for a in v["alternatives"]]
    if v["scope"] != "팀":
        out["scope"] = "나만 보임. 다른 곳에 옮겨 적지 마세요"
    if v["replaced_by"]:
        out["replaced_by"] = v["replaced_by"]
    if v.get("also"):
        out["also"] = [f"{a['id']} {a['by']} {a['decided']}" + ("" if _norm(a["why"]) == _norm(v["why"]) else f" 이유 [{a['why_by']}] {a['why']}") for a in v["also"]]
    return out


def cached(store: Store, who: Actor, key: str) -> dict[str, Any]:
    """PC 가 받아 두고 세션 시작과 파일을 열 때 보여 줄 목록. 늘 전부를 새로 준다 (공유를 거둔 것이 남지 않게)."""
    with store.read() as db:
        space = space_of(db, who, key)
        s = db.execute("SELECT name, summary FROM spaces WHERE id=?", (space,)).fetchone()
    got, same = rows(store, who, space)
    return {"at": stamp(), "id": f"P-{space}", "name": s["name"], "summary": bool(s["summary"]) and summaries(), "auto": True, "items": [for_agent(v) for v in [*group(got, same)[:2000], *rows(store, who, space, kind="fact")[0][:500]]],
            "tried": [for_agent(v) for v in group([v for v in rows(store, who, space, kind="tried")[0] if v["scope"] == "팀"])[:500]]}      # 본인이 공유한 것만. 전의 PC 도구가 결정으로 읽지 않게 따로 준다


def facts(store: Store, who: Actor, query: str = "", limit: int = 200) -> list[dict[str, Any]]:
    """대화에서 모은 내 지식. 낱말을 주면 절반 넘게 든 것만."""
    from .knowledge import _forms
    words = [w for w in map(name_key, query.split()) if w][:12]
    got = [(sum(any(x in name_key(v["topic"] + v["what"] + v["project"]) for x in _forms(w)) for w in words), v) for v in rows(store, who, kind="fact")[0]]
    return [v for n, v in sorted(got, key=lambda x: -x[0]) if n * 2 >= len(words)][:limit]


def lift(store: Store, who: Actor, did: int, common: bool = False) -> int:
    """내 지식을 팀 지식의 제안으로 올린다. 확정은 늘 하던 대로 '확인할 것' 에서 사람이 한다."""
    from . import knowledge
    if not who.person:
        raise Refused("팀 지식으로 올리기는 사람이 웹 화면에서만 합니다.")
    with store.write() as db:
        _mine(db, who, "decision", did)
        r = _one(db, who, did)
        if r["kind"] != "fact":
            raise Refused("대화에서 모은 지식만 이렇게 올립니다. 결정은 '팀에 공유' 를 써 주세요.")
        old = db.execute("SELECT * FROM entries WHERE id=?", (r["entry"],)).fetchone() if r["entry"] else None
        space = old["space"] if old else knowledge.space_id(db, who, "common", "", True) if common else r["space"]
        assert space
        access.need(db, who, space, new=True)
        e = old or knowledge.find(db, space, r["topic"])
        if e and e["sensitive"]:
            raise Refused(f"같은 주제의 민감한 글 K-{e['id']} 가 있습니다. 그 글을 보고 직접 고칠지 정해 주세요.")
        e = e or knowledge.create(db, space, r["topic"])
        head = db.execute("SELECT * FROM revisions WHERE entry=? AND n=?", (e["id"], e["proposed"] or e["confirmed"])).fetchone()
        what, body = r["what"], r["what"]
        if head:                                                   # 팀의 글을 통째로 덮지 않는다. 전에 올린 내 문장만 바꾸거나 끝에 덧붙인다
            if what in head["body"]:
                raise Refused(f"K-{e['id']} 에 이미 같은 내용이 있습니다.")
            mine = next((x for p in _past(db, r, who.member) if head["body"].count(x := p["what"]) == 1), "") if old else ""
            body = head["body"].replace(mine, what) if mine else head["body"] + "\n\n" + what
        summary = body if "\n" not in body and len(body) <= knowledge.SUMMARY else head["summary"] if head else what[: knowledge.SUMMARY - 1] + "…"
        body, hits = text_field("본문", body, knowledge.BODY)
        knowledge.add_revision(db, who, e, summary, body, head["tags"] if head else "", f"{r['author']} 가 대화에서 말함 ({r['decided'][:10]})", hits)
        db.execute("UPDATE decisions SET entry=? WHERE id=?", (e["id"], did))
        log(db, who, "lift", "decision", did, note=f"K-{e['id']}")
        return int(e["id"])


def _one(db: sqlite3.Connection, who: Actor, did: int, write: bool = False) -> sqlite3.Row:
    r = db.execute(_rows(who) + f"WHERE d.id=? AND {_seen(who)}", (did,)).fetchone()
    if not r:
        raise Refused(f"D-{did} 가 없습니다.")
    if write:
        access.need(db, who, r["space"])
    return r  # type: ignore[no-any-return]


def read(store: Store, who: Actor, did: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, did)
        v = _view(r, who.member)
        old = [*_past(db, r, who.member), *(_view(x, who.member) for x in db.execute(_rows(who) + f"WHERE d.replaced_by=? AND {_seen(who)} ORDER BY d.id DESC", (did,)))]
        return {**for_agent(v), "evidence": v["evidence"], "before": [{"id": o["id"], "decision": f"[{o['what_by']}] {o['what']}", "why": f"[{o['why_by']}] {o['why']}".strip(), "decided": o["decided"]} for o in old]}


def page(store: Store, who: Actor, did: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, did)
        chain, at, seen = [], [did], {did}
        while at:                                                  # 이 결정이 바꾼 옛 결정들
            n = at.pop()
            for x in db.execute(_rows(who) + f"WHERE d.replaced_by=? AND {_seen(who)} ORDER BY d.id DESC", (n,)):
                if x["id"] not in seen:
                    seen.add(x["id"])
                    at.append(x["id"])
                    chain.append(_view(x, who.member))
        past = _past(db, r, who.member)
        source = r["record"] if db.execute(f"SELECT 1 FROM records r WHERE r.id=? AND r.gone=0 AND {seen_record(who)}", (r["record"],)).fetchone() else 0
    all_rows, same = rows(store, who, r["space"], kind="tried" if r["kind"] == "tried" else "decision")
    me = next((g for g in group(all_rows, same) if g["did"] == did or any(a["id"] == f"D-{did}" for a in g["also"])), None)
    twins = [] if not me else [x for x in [{"id": me["id"], "by": me["by"], "decided": me["decided"], "why": me["why"], "why_by": me["why_by"]}, *me["also"]] if x["id"] != f"D-{did}"]
    return {**_view(r, who.member), "mine": r["member"] == who.member, "record": r["record"], "source": source, "raw_state": r["state"], "before": chain, "past": past, "twins": twins,
            "near": candidates(store, who, did)}


# ---- 견주기: 비슷하거나 다를 수 있는 짝
def _pairs(s: str) -> set[str]:
    k = _norm(s)
    return {k[i:i + 2] for i in range(len(k) - 1)} or {k}


def _like(x: set[str], y: set[str]) -> float:
    return 2 * len(x & y) / (len(x) + len(y))


def candidates(store: Store, who: Actor, only: int = 0) -> list[dict[str, Any]]:
    """코드가 고른 후보일 뿐이다. 같은지, 서로 다른지, 바뀐 것인지는 사람이 정한다. only 를 주면 그 결정이 든 짝만."""
    got, same = rows(store, who)
    got = group(got, same)
    with store.read() as db:
        judged = _judged(db)
    prep = [(v, {v["did"], *(int(a["id"][2:]) for a in v["also"])}, _pairs(v["topic"]), _pairs(v["topic"] + v["what"]), set(v["files"])) for v in got]
    mine = [x for x in prep if only in x[1]]
    out = []
    for i, (a, a_ids, a_topic, a_all, a_files) in enumerate(prep if not only else mine):
        for b, b_ids, b_topic, b_all, b_files in prep[i + 1:] if not only else prep:
            if a is b or a["project"] != b["project"]:
                continue
            files, topic = a_files & b_files, _like(a_topic, b_topic)
            if not (topic >= 0.6 or files and max(topic, _like(a_all, b_all)) >= 0.3) or any((min(x, y), max(x, y)) in judged for x in a_ids for y in b_ids):
                continue
            old, new = sorted((a, b), key=lambda v: (v["decided"], v["did"]))
            out.append({"a": old, "b": new, "score": topic + bool(files), "because": f"같은 파일: {min(files)}" if files else "주제가 비슷함"})
    return sorted(out, key=lambda p: -p["score"])[:200]


def judge(store: Store, who: Actor, a: int, b: int, verdict: str) -> None:
    """a 는 앞의 결정, b 는 나중 결정. verdict: same · different · replaces (b 가 a 를 바꿈)"""
    if not who.person:
        raise Refused("견주기는 사람이 웹 화면에서만 합니다.")
    if verdict not in ("same", "different", "replaces") or a == b:
        raise Refused("같은 결정인지, 다른 결정인지, 바뀐 것인지 골라 주세요.")
    with store.write() as db:
        x, y = _one(db, who, a, write=True), _one(db, who, b, write=True)
        if x["kind"] != "decision" or y["kind"] != "decision":
            raise Refused("결정끼리만 견줍니다.")
        if x["space"] != y["space"]:
            raise Refused("서로 다른 프로젝트의 결정입니다.")
        if verdict == "replaces":
            if x["replaced_by"] or y["replaced_by"] or y["state"] == "rejected":
                raise Refused("이미 바뀌었거나 틀렸다고 한 결정입니다. 화면을 새로 고쳐 주세요.")
            if x["shared"] and not y["shared"]:
                raise Refused(f"팀에 보이는 D-{a} 를 나만 보이는 D-{b} 로 바꿀 수 없습니다. D-{b} 를 먼저 공유해 주세요.")
            move(db, who, "replace", "decision", a, {"replaced_by": None}, {"replaced_by": b}, note=f"D-{b} 로 바뀜" if y["shared"] else "")
            return
        lo, hi = min(a, b), max(a, b)
        db.execute("INSERT INTO pairs(a,b,verdict,member,created) VALUES(?,?,?,?,?) ON CONFLICT(a,b) DO UPDATE SET verdict=excluded.verdict, member=excluded.member, created=excluded.created",
                   (lo, hi, verdict, who.member, stamp()))
        both = x["shared"] and y["shared"]
        log(db, who, "pair_" + verdict, "decision", hi, note=f"D-{lo} 와" if both else "")


# ---- 사람이 정하는 것
def _mine(db: sqlite3.Connection, who: Actor, kind: str, target: int) -> sqlite3.Row:
    table = {"decision": "decisions", "record": "records", "note": "notes"}[kind]
    r = db.execute(f"SELECT * FROM {table} o WHERE id=? AND member=? AND gone=0 AND {access.can(who, 'o.space', '1') if kind == 'note' else access.row(who, 'o')}", (target, who.member)).fetchone()
    if not r:
        raise Refused("내 기록에 그런 것이 없습니다. 공유하고 거두고 지우는 것은 본인만 합니다.")
    access.need(db, who, r["space"])
    return r  # type: ignore[no-any-return]


def share(store: Store, who: Actor, kind: str, targets: list[int], on: bool, whole: bool = False) -> int:
    """whole: 세션 요약과 함께, 그 세션에서 나온 결정과 안 된 것까지."""
    if not who.person:
        raise Refused("공유는 사람이 웹 화면에서만 합니다.")
    n = 0
    with store.write() as db:
        for t in dict.fromkeys(targets):
            r = _mine(db, who, kind, t)
            if kind == "decision" and r["kind"] == "fact":
                raise Refused("대화에서 모은 지식은 '팀 지식으로 올리기' 로 나눕니다.")
            if r["shared"] != int(on):
                move(db, who, "share" if on else "unshare", kind, t, state_of(db, kind, t, ("shared",)), {"shared": int(on)})
                n += 1
            if whole and kind == "record":
                for d in db.execute("SELECT id FROM decisions WHERE record=? AND member=? AND client='' AND kind IN ('decision','tried') AND gone=0 AND shared<>?", (t, who.member, int(on))).fetchall():
                    move(db, who, "share" if on else "unshare", "decision", d["id"], {"shared": int(not on)}, {"shared": int(on)}, note=f"S-{t} 와 함께")
    return n


def discard(store: Store, who: Actor, kind: str, target: int) -> None:
    """공유하지 않은 내 기록의 글을 지운다. 되돌릴 수 없다. 무엇이었는지는 변경 기록에도 남기지 않는다."""
    if not who.person:
        raise Refused("지우기는 사람이 웹 화면에서만 합니다.")
    with store.write() as db:
        r = _mine(db, who, kind, target)
        if r["shared"]:
            raise Refused("팀에 공유한 것입니다. 먼저 공유를 거둔 뒤 지워 주세요.")
        if kind == "record":
            db.execute("UPDATE records SET goal='', done='[]', failed='[]', remaining='[]', unplaced='[]', blocked='[]', commits='[]', checks='[]', files='[]', gone=1 WHERE id=?", (target,))
        else:
            db.execute("UPDATE decisions SET basis='' WHERE id=?", (target,))
            if r["kind"] == "tried" and not r["client"]:           # 세션 요약에 적힌 같은 줄도
                gone = attempt(r["what"], db.execute("SELECT why FROM reasons WHERE id=?", (r["reason"],)).fetchone()[0])
                kept = [x for x in json.loads(db.execute("SELECT failed FROM records WHERE id=?", (r["record"],)).fetchone()[0]) if x != gone]
                db.execute("UPDATE records SET failed=? WHERE id=?", (json.dumps(kept, ensure_ascii=False), r["record"]))
            db.execute("UPDATE reasons SET why='' WHERE decision=?", (target,))
            db.execute("UPDATE wordings SET what='', alternatives='[]', files='[]' WHERE decision=?", (target,))
            db.execute("UPDATE decisions SET topic='', what='', alternatives='[]', files='[]', gone=1 WHERE id=?", (target,))
            db.execute("DELETE FROM pairs WHERE a=? OR b=?", (target, target))
            db.execute("UPDATE decisions SET replaced_by=NULL WHERE replaced_by=?", (target,))
        log(db, who, "discard", kind, target)


def decide(store: Store, who: Actor, did: int, state: str) -> None:
    if not who.person:
        raise Refused("확인은 사람이 웹 화면에서만 합니다.")
    if state not in STATE:
        raise Refused("확정인지 틀림인지 골라 주세요.")
    with store.write() as db:
        r = _one(db, who, did, write=True)
        if r["kind"] == "fact" and state == "confirmed":
            raise Refused("팀 지식의 확정은 '확인할 것' 에서 합니다.")
        same = [r]
        if r["kind"] == "tried":                                   # 한 줄로 묶여 보이던 똑같은 것도 함께. 하나만 끄면 다른 하나가 계속 알린다
            at = _same_key(_view(r, who.member))
            same += [x for x in db.execute(_rows(who) + f"WHERE {_seen(who)} AND d.kind='tried' AND d.space=? AND d.id<>? ORDER BY d.id", (r["space"], did)) if _same_key(_view(x, who.member)) == at]
        for r in same:
            if r["state"] == state:
                continue
            did = r["id"]
            move(db, who, {"confirmed": "confirm", "rejected": "wrong", "open": "reopen"}[state], "decision", did, {"state": r["state"]}, {"state": state})


def set_why(store: Store, who: Actor, did: int, why: str) -> None:
    """정한 본인이 이유를 적거나 고친다. 앞의 이유도 남는다."""
    if not who.person:
        raise Refused("이유는 사람이 웹 화면에서만 적습니다.")
    why = text_field("이유", why, 500, one_line=True)[0]
    with store.write() as db:
        r = _mine(db, who, "decision", did)
        if r["kind"] != "decision":
            raise Refused("이유는 결정에만 적습니다.")
        rid = db.execute("INSERT INTO reasons(decision,why,why_by,member,created) VALUES(?,?,'said',?,?)", (did, why, who.member, stamp())).lastrowid
        move(db, who, "why", "decision", did, {"reason": r["reason"]}, {"reason": rid})


def judge_record(store: Store, who: Actor, rid: int, state: str) -> None:
    """세션 요약이 맞는지. 틀렸다고 한 것은 다음 세션에 이어 주지 않는다."""
    if not who.person:
        raise Refused("확인은 사람이 웹 화면에서만 합니다.")
    if state not in CHECK:
        raise Refused("맞는지 틀린지 골라 주세요.")
    with store.write() as db:
        r = db.execute(f"SELECT * FROM records r WHERE r.id=? AND r.gone=0 AND {seen_record(who)}", (rid,)).fetchone()
        if not r:
            raise Refused(f"세션 요약 {rid} 이(가) 없습니다.")
        access.need(db, who, r["space"])
        if r["state"] != state:
            move(db, who, {"confirmed": "note_ok", "rejected": "note_no", "open": "reopen"}[state], "record", rid, {"state": r["state"]}, {"state": state})


def seen_record(who: Actor) -> str:
    return f"(r.session<>'mcp' AND (r.shared=1 OR r.member={int(who.member or 0)}) AND {access.row(who, 'r')})"


def session(store: Store, who: Actor, rid: int) -> dict[str, Any]:
    """세션 요약 하나. 볼 수 없으면 없는 것과 같은 답."""
    got = records(store, who, None, 1, only=rid)
    if not got:
        raise Refused(f"세션 요약 {rid} 이(가) 없습니다.")
    return got[0]


def records(store: Store, who: Actor, mine: bool | None = True, limit: int = 50, before: int = 0, only: int = 0, space: int = 0) -> list[dict[str, Any]]:
    """세션 요약과 거기서 나온 결정. mine 이면 내 것, False 면 팀에 공유된 것, None 이면 볼 수 있는 것 모두."""
    where = "r.member=:m" if mine else "r.shared=1" if mine is False else seen_record(who)
    where += (f" AND r.id={int(only)}" if only else "") + (f" AND r.space={int(space)}" if space else "")
    order = "r.ended DESC, r.id DESC" if mine is None else "r.id DESC"
    with store.read() as db:
        got = [_record(r) for r in db.execute(
            "SELECT r.*, s.name AS project, m.name AS author FROM records r JOIN spaces s ON s.id=r.space JOIN members m ON m.id=r.member "
            f"WHERE {where} AND r.session<>'mcp' AND {access.row(who, 'r')} AND (:b=0 OR r.id<:b) AND (r.gone=0 OR EXISTS(SELECT 1 FROM decisions d WHERE d.record=r.id AND d.gone=0)) ORDER BY {order} LIMIT :n",
            {"m": who.member, "b": before, "n": limit})]
        for r in got:
            r["own"] = r.pop("member") == who.member
            r["decisions"] = [{**_view(d, who.member), "shared": d["shared"]} for d in db.execute(_rows(who) + f"WHERE d.record=? AND {_seen(who)} ORDER BY d.id", (r["id"],))]
            r["facts"] = [d for d in r["decisions"] if d["kind"] == "fact"]
            r["tried"] = [d for d in r["decisions"] if d["kind"] == "tried"]
            r["decisions"] = [d for d in r["decisions"] if d["kind"] == "decision"]
            shown = {attempt(d["what"], d["why"]) for d in r["tried"]}
            r["failed"] = [x for x in r["failed"] if x not in shown]              # 같은 것을 두 번 보이지 않는다
            r["changed"] = [_view(d, who.member) for d in db.execute(_rows(who) + f"WHERE d.record<>? AND {_seen(who)} AND (d.wording IN (SELECT id FROM wordings WHERE record=?) OR d.reason IN (SELECT id FROM reasons WHERE record=?)) ORDER BY d.id",
                                                                     (r["id"], r["id"], r["id"]))]
            r["unplaced"] = [x for x in r["unplaced"] if not db.execute("SELECT 1 FROM reasons WHERE why=? AND member=? AND decision IS NOT NULL", (x["why"], who.member)).fetchone()] if mine or mine is None and r["own"] else []
        return got


def _record(r: sqlite3.Row) -> dict[str, Any]:
    return {**{k: r[k] for k in ("id", "project", "author", "tool", "started", "ended", "cut", "partial", "goal", "dropped", "shared", "gone", "member", "app", "client", "work", "masked", "created")}, "pid": r["space"], "check": r["state"], "state": CHECK[r["state"]],
            "origin": r["origin"], "how": ORIGIN[r["origin"]], **{k: json.loads(r[k]) for k in ("done", "failed", "remaining", "unplaced", "blocked", "commits", "checks", "files")}}


def may_undo(db: sqlite3.Connection, who: Actor, c: sqlite3.Row) -> bool:
    """공개와 이유, 기록을 없던 것으로 하는 것은 본인만, 나머지는 볼 수 있는 사람이 되돌린다. 지운 것은 되돌리지 않는다."""
    if c["kind"] == "handover":
        return not db.execute("SELECT gone FROM handovers WHERE id=?", (c["target"],)).fetchone()["gone"]
    if c["kind"] == "note":
        r = db.execute("SELECT text, member FROM notes WHERE id=?", (c["target"],)).fetchone()
        return bool(r["text"]) and (r["member"] == who.member or not {"shared", "gone"} & set(json.loads(c["after"] or "{}")))
    table = {"decision": "decisions", "record": "records"}.get(c["kind"])
    if not table:
        return True
    r = db.execute(f"SELECT member, shared, gone FROM {table} WHERE id=?", (c["target"],)).fetchone()
    return not r["gone"] and (r["member"] == who.member or r["shared"] and not {"shared", "reason"} & set(json.loads(c["after"] or "{}")))


def waiting(store: Store, who: Actor) -> dict[str, int]:
    """첫 화면에 보일 수."""
    with store.read() as db:
        one = lambda q: db.execute(f"SELECT count(*) FROM {q}").fetchone()[0]  # noqa: E731
        d, me = f"decisions d WHERE d.gone=0 AND {access.row(who, 'd')} AND", int(who.member or 0)
        return {"open": one(f"{d} shared=1 AND kind='decision' AND state='open' AND replaced_by IS NULL"), "mine": one(f"{d} member={me} AND shared=0 AND kind='decision'"),
                "facts": one(f"{d} member={me} AND kind='fact' AND entry IS NULL AND state<>'rejected'"), "records": one(f"records r WHERE member={me} AND shared=0 AND gone=0 AND {access.row(who, 'r')}")}
