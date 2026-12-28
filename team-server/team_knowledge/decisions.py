"""자동으로 모은 세션 요약과 결정.

- 모은 것은 처음에 본인만 본다. 본인이 웹에서 고르거나, 그 프로젝트의 자동 공유를 켜 둔 때만 팀에 보인다.
- 팀에 보여도 '확인 전' 이고, 사람이 웹에서 확인해야 확정이다.
- 남의 공유하지 않은 것은 목록 · 찾기 · 건수 · 변경 기록 어디에도 나오지 않는다. 번호로 물어도 없는 것과 같은 답을 준다.
- 똑같은 결정만 저절로 묶어 보인다. 비슷한 것은 후보로만 내고 사람이 고른다.
- 바뀐 결정은 지우지 않는다. 옛것에 새것의 번호를 단다.
- 세션의 대화는 저장하지 않는다. 본인이 한 말의 문장도 저장하지 않고, 말한 것이라는 표시와 몇 번째 요청인지만 남긴다.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from typing import Any

from .store import Actor, Refused, Store, log, move, name_key, stamp, state_of, text_field

WHAT_BY = {"said": "말한 것", "agreed": "동의함", "inferred": "AI 추정"}
WHY_BY = {"said": "말한 것", "inferred": "AI 추정", "none": "이유 미확인"}
STATE = {"open": "확인 전", "confirmed": "확정", "rejected": "틀림"}
_ROW = ("SELECT d.*, s.name AS project, f.name AS field, m.name AS author, w.why, w.why_by, r.tool, r.started, n.shared AS new_shared, n.member AS new_member FROM decisions d "
        "JOIN spaces s ON s.id=d.space LEFT JOIN spaces f ON f.id=s.field JOIN members m ON m.id=d.member JOIN reasons w ON w.id=d.reason JOIN records r ON r.id=d.record "
        "LEFT JOIN decisions n ON n.id=d.replaced_by ")
_SEEN = "d.gone=0 AND (d.shared=1 OR d.member=?)"


def _norm(s: str) -> str:
    """똑같은 글인지 견주는 꼴. 띄어쓰기, 대소문자, 문장 부호 차이만 봐준다."""
    return re.sub(r"[\s.,;:!?'\"`“”‘’()\[\]{}…·]+", "", unicodedata.normalize("NFKC", s).casefold())


# ---- 프로젝트
def register(store: Store, who: Actor, key: str, name: str, join: bool = False) -> dict[str, Any]:
    """저장소 주소의 지문(key)으로 같은 프로젝트를 가린다. 이름만 같으면 짐작하지 않고 묻는다."""
    assert who.member
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise Refused("프로젝트를 가리는 값이 맞지 않습니다.")
    name = text_field("프로젝트 이름", name, 40, one_line=True)[0]
    with store.write() as db:
        r = db.execute("SELECT s.id, s.name FROM repos p JOIN spaces s ON s.id=p.space WHERE p.key=?", (key,)).fetchone()
        if r:
            return {"name": r["name"], "same_name": False}
        s = db.execute("SELECT id, name FROM spaces WHERE kind='project' AND name_key=?", (name_key(name),)).fetchone()
        if s and not join and db.execute("SELECT 1 FROM repos WHERE space=?", (s["id"],)).fetchone():
            return {"name": s["name"], "same_name": True}
        sid = s["id"] if s else db.execute("INSERT INTO spaces(kind,name,name_key) VALUES('project',?,?)", (name, name_key(name))).lastrowid
        db.execute("INSERT INTO repos(key,space,member,created) VALUES(?,?,?,?)", (key, sid, who.member, stamp()))
        log(db, who, "repo_add", "server", 0, note=s["name"] if s else name)
        return {"name": s["name"] if s else name, "same_name": False}


def space_of(db: sqlite3.Connection, key: str) -> int:
    r = db.execute("SELECT space FROM repos WHERE key=?", (key,)).fetchone()
    if not r:
        raise Refused("서버에 등록하지 않은 프로젝트입니다. 저장소에서 `share-info team on` 을 다시 실행하세요.")
    return int(r["space"])


def set_field(store: Store, who: Actor, project: int, name: str) -> None:
    """프로젝트가 어느 분야인지. 분야로 찾을 때 쓴다."""
    if not who.person:
        raise Refused("분야는 사람이 웹 화면에서만 정합니다.")
    name = text_field("분야 이름", name, 40, one_line=True, empty=True)[0]
    with store.write() as db:
        s = db.execute("SELECT name FROM spaces WHERE id=? AND kind='project'", (project,)).fetchone()
        if not s:
            raise Refused("그런 프로젝트가 없습니다.")
        f = None
        if name:
            r = db.execute("SELECT id FROM spaces WHERE kind='field' AND name_key=?", (name_key(name),)).fetchone()
            f = r["id"] if r else db.execute("INSERT INTO spaces(kind,name,name_key) VALUES('field',?,?)", (name, name_key(name))).lastrowid
        db.execute("UPDATE spaces SET field=? WHERE id=?", (f, project))
        log(db, who, "field_set", "server", 0, note=f"{s['name']} → {name or '없음'}")


def set_auto(store: Store, who: Actor, project: int, decisions: bool, records: bool) -> None:
    """내 것의 자동 공유. 켠 뒤에 모인 것부터 적용한다. 지난 것과 다른 사람 것은 그대로다."""
    if not who.person:
        raise Refused("자동 공유는 사람이 웹 화면에서만 켭니다.")
    with store.write() as db:
        s = db.execute("SELECT name FROM spaces WHERE id=? AND kind='project'", (project,)).fetchone()
        if not s:
            raise Refused("그런 프로젝트가 없습니다.")
        db.execute("INSERT INTO sharing(member,space,decisions,records) VALUES(?,?,?,?) ON CONFLICT(member,space) DO UPDATE SET decisions=excluded.decisions, records=excluded.records",
                   (who.member, project, int(decisions), int(records)))
        log(db, who, "auto_share", "server", 0, note=f"{s['name']}: 결정 {'켬' if decisions else '끔'}, 요약 {'켬' if records else '끔'}")


def projects(store: Store, who: Actor) -> list[dict[str, Any]]:
    """내가 기록을 보내는 프로젝트와 자동 공유 상태."""
    with store.read() as db:
        return [dict(r) for r in db.execute(
            "SELECT s.id, s.name, coalesce(f.name,'') AS field, coalesce(a.decisions,0) AS decisions, coalesce(a.records,0) AS records FROM spaces s LEFT JOIN spaces f ON f.id=s.field "
            "LEFT JOIN sharing a ON a.space=s.id AND a.member=:m WHERE s.kind='project' AND (EXISTS(SELECT 1 FROM repos p WHERE p.space=s.id AND p.member=:m) "
            "OR EXISTS(SELECT 1 FROM records r WHERE r.space=s.id AND r.member=:m)) ORDER BY s.name", {"m": who.member})]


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
        space = space_of(db, p["project"])
        if r := db.execute("SELECT id, upto FROM records WHERE member=? AND session=? AND after=?", (who.member, p["session"], p["after"])).fetchone():
            return {"record": r["id"], "upto": r["upto"], "decisions": [], "again": True}
        auto = db.execute("SELECT decisions, records FROM sharing WHERE member=? AND space=?", (who.member, space)).fetchone() or {"decisions": 0, "records": 0}
        rid = db.execute("INSERT INTO records(space,member,client,session,after,upto,tool,started,ended,cut,partial,goal,done,failed,remaining,dropped,created,shared) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (space, who.member, who.client, p["session"], p["after"], p["upto"], p["tool"], p["started"], p["ended"], int(p["cut"]), int(p["partial"]), got["goal"],
                          *(json.dumps(got[k], ensure_ascii=False) for k in ("done", "failed", "remaining")), got["dropped"], stamp(), auto["records"])).lastrowid
        assert rid
        log(db, who, "collect", "record", rid, note="자동 공유" if auto["records"] else "")
        out = []
        for d in got["decisions"]:
            why = db.execute("INSERT INTO reasons(why,why_by,member,created) VALUES(?,?,?,?)", (d["why"], d["why_by"], who.member, stamp())).lastrowid
            did = db.execute("INSERT INTO decisions(space,record,member,topic,what,what_by,reason,alternatives,files,k,decided,created,shared) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (space, rid, who.member, d["topic"], d["what"], d["what_by"], why, json.dumps(d["alternatives"], ensure_ascii=False), json.dumps(d["files"], ensure_ascii=False),
                              d["k"], d["t"] or p["ended"], stamp(), auto["decisions"])).lastrowid
            assert did
            db.execute("UPDATE reasons SET decision=? WHERE id=?", (did, why))
            log(db, who, "collect", "decision", did, note="자동 공유" if auto["decisions"] else "")
            out.append({"id": did, "line": d.get("line", 0), "said_line": d.get("said_line", 0), "why_line": d.get("why_line", 0)})
        return {"record": rid, "upto": p["upto"], "decisions": out, "again": False}


# ---- 보기
def _view(r: sqlite3.Row, me: int | None) -> dict[str, Any]:
    return {"id": f"D-{r['id']}", "did": r["id"], "project": r["project"], "field": r["field"] or "", "topic": r["topic"], "what": r["what"], "what_by": WHAT_BY[r["what_by"]],
            "why": r["why"], "why_by": WHY_BY[r["why_by"]], "alternatives": [{"what": a["what"], "why": a["why"], "why_by": WHY_BY[a["why_by"]]} for a in json.loads(r["alternatives"])],
            "files": json.loads(r["files"]), "by": r["author"], "decided": r["decided"][:10], "evidence": f"{r['author']} 의 {r['tool']} 세션, {r['k']}번째 요청" if r["k"] else f"{r['author']} 의 {r['tool']} 세션",
            "state": "바뀜" if r["replaced_by"] else STATE[r["state"]], "scope": "팀" if r["shared"] else "나만 보임",
            "replaced_by": f"D-{r['replaced_by']}" if r["replaced_by"] and (r["new_shared"] or r["new_member"] == me) else ""}


def _same_key(v: dict[str, Any]) -> tuple[Any, ...]:
    """결정과 이유와 버린 대안이 모두 똑같은가. 이유가 다르면 묶지 않는다 (한쪽 이유가 가려진다)."""
    return (v["project"], _norm(v["what"]), _norm(v["why"]), tuple(sorted((_norm(a["what"]), _norm(a["why"])) for a in v["alternatives"])))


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


def rows(store: Store, who: Actor, project: int = 0, changed: bool = False) -> tuple[list[dict[str, Any]], set[tuple[int, int]]]:
    with store.read() as db:
        got = [_view(r, who.member) for r in db.execute(
            _ROW + f"WHERE {_SEEN} AND d.state<>'rejected' AND (?=0 OR d.space=?) AND (? OR d.replaced_by IS NULL) ORDER BY d.state='confirmed' DESC, d.decided DESC, d.id DESC",
            (who.member, project, project, changed))]
        return got, {(p["a"], p["b"]) for p in db.execute("SELECT a, b FROM pairs WHERE verdict='same'")}


def search(store: Store, who: Actor, query: str = "", project: str = "", field: str = "", file: str = "", include_changed: bool = False, limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """'왜 이렇게 했지' 를 찾는 곳. 낱말이 모두 든 것을 먼저, 없으면 절반 넘게 든 것을 준다."""
    from .knowledge import _forms
    got, same = rows(store, who, changed=include_changed)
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


def for_agent(v: dict[str, Any]) -> dict[str, Any]:
    """에이전트에게 나가는 꼴. 누가 정했는지를 글에 붙여 떼어 읽지 못하게 한다."""
    out = {"id": v["id"], "project": v["project"], "topic": v["topic"], "decision": f"[{v['what_by']}] {v['what']}", "why": f"[{v['why_by']}] {v['why']}".strip(), "state": v["state"],
           "files": v["files"], "by": v["by"], "decided": v["decided"]}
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
        space = space_of(db, key)
    got, same = rows(store, who, space)
    return {"at": stamp(), "items": [for_agent(v) for v in group(got, same)[:2000]]}


def _one(db: sqlite3.Connection, who: Actor, did: int) -> sqlite3.Row:
    r = db.execute(_ROW + f"WHERE d.id=? AND {_SEEN}", (did, who.member)).fetchone()
    if not r:
        raise Refused(f"D-{did} 가 없습니다.")
    return r  # type: ignore[no-any-return]


def read(store: Store, who: Actor, did: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, did)
        v = _view(r, who.member)
        old = [_view(x, who.member) for x in db.execute(_ROW + f"WHERE d.replaced_by=? AND {_SEEN} ORDER BY d.id DESC", (did, who.member))]
        return {**for_agent(v), "evidence": v["evidence"], "before": [{"id": o["id"], "decision": f"[{o['what_by']}] {o['what']}", "why": f"[{o['why_by']}] {o['why']}".strip(), "decided": o["decided"]} for o in old]}


def page(store: Store, who: Actor, did: int) -> dict[str, Any]:
    with store.read() as db:
        r = _one(db, who, did)
        chain, at, seen = [], [did], {did}
        while at:                                                  # 이 결정이 바꾼 옛 결정들
            n = at.pop()
            for x in db.execute(_ROW + f"WHERE d.replaced_by=? AND {_SEEN} ORDER BY d.id DESC", (n, who.member)):
                if x["id"] not in seen:
                    seen.add(x["id"])
                    at.append(x["id"])
                    chain.append(_view(x, who.member))
        why = [dict(x) for x in db.execute("SELECT w.*, m.name AS who FROM reasons w JOIN members m ON m.id=w.member WHERE w.decision=? ORDER BY w.id DESC", (did,))]
    all_rows, same = rows(store, who, r["space"])
    me = next((g for g in group(all_rows, same) if g["did"] == did or any(a["id"] == f"D-{did}" for a in g["also"])), None)
    twins = [] if not me else [x for x in [{"id": me["id"], "by": me["by"], "decided": me["decided"], "why": me["why"], "why_by": me["why_by"]}, *me["also"]] if x["id"] != f"D-{did}"]
    return {**_view(r, who.member), "mine": r["member"] == who.member, "record": r["record"], "raw_state": r["state"], "before": chain, "reasons": why, "twins": twins,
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
        judged = {(p["a"], p["b"]) for p in db.execute("SELECT a, b FROM pairs")}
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
        x, y = _one(db, who, a), _one(db, who, b)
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
    table = {"decision": "decisions", "record": "records"}[kind]
    r = db.execute(f"SELECT * FROM {table} WHERE id=? AND member=? AND gone=0", (target, who.member)).fetchone()
    if not r:
        raise Refused("내 기록에 그런 것이 없습니다. 공유하고 거두고 지우는 것은 본인만 합니다.")
    return r  # type: ignore[no-any-return]


def share(store: Store, who: Actor, kind: str, targets: list[int], on: bool) -> int:
    if not who.person:
        raise Refused("공유는 사람이 웹 화면에서만 합니다.")
    n = 0
    with store.write() as db:
        for t in dict.fromkeys(targets):
            if _mine(db, who, kind, t)["shared"] != int(on):
                move(db, who, "share" if on else "unshare", kind, t, state_of(db, kind, t, ("shared",)), {"shared": int(on)})
                n += 1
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
            db.execute("UPDATE records SET goal='', done='[]', failed='[]', remaining='[]', gone=1 WHERE id=?", (target,))
        else:
            db.execute("UPDATE reasons SET why='' WHERE decision=?", (target,))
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
        r = _one(db, who, did)
        if r["state"] != state:
            move(db, who, {"confirmed": "confirm", "rejected": "wrong", "open": "reopen"}[state], "decision", did, {"state": r["state"]}, {"state": state})


def set_why(store: Store, who: Actor, did: int, why: str) -> None:
    """정한 본인이 이유를 적거나 고친다. 앞의 이유도 남는다."""
    if not who.person:
        raise Refused("이유는 사람이 웹 화면에서만 적습니다.")
    why = text_field("이유", why, 500, one_line=True)[0]
    with store.write() as db:
        r = _mine(db, who, "decision", did)
        rid = db.execute("INSERT INTO reasons(decision,why,why_by,member,created) VALUES(?,?,'said',?,?)", (did, why, who.member, stamp())).lastrowid
        move(db, who, "why", "decision", did, {"reason": r["reason"]}, {"reason": rid})


def records(store: Store, who: Actor, mine: bool = True, limit: int = 50, before: int = 0) -> list[dict[str, Any]]:
    """세션 요약과 거기서 나온 결정. mine 이면 내 것, 아니면 팀에 공유된 것."""
    where = "r.member=:m" if mine else "r.shared=1"
    with store.read() as db:
        got = [_record(r) for r in db.execute(
            "SELECT r.*, s.name AS project, m.name AS author FROM records r JOIN spaces s ON s.id=r.space JOIN members m ON m.id=r.member "
            f"WHERE {where} AND (:b=0 OR r.id<:b) AND (r.gone=0 OR EXISTS(SELECT 1 FROM decisions d WHERE d.record=r.id AND d.gone=0)) ORDER BY r.id DESC LIMIT :n",
            {"m": who.member, "b": before, "n": limit})]
        for r in got:
            r["decisions"] = [{**_view(d, who.member), "shared": d["shared"]} for d in db.execute(_ROW + f"WHERE d.record=? AND {_SEEN} ORDER BY d.id", (r["id"], who.member))]
        return got


def _record(r: sqlite3.Row) -> dict[str, Any]:
    return {**{k: r[k] for k in ("id", "project", "author", "tool", "started", "ended", "cut", "partial", "goal", "dropped", "shared", "gone")}, **{k: json.loads(r[k]) for k in ("done", "failed", "remaining")}}


def may_undo(db: sqlite3.Connection, who: Actor, c: sqlite3.Row) -> bool:
    """공유와 이유는 본인만, 나머지는 볼 수 있는 사람이 되돌린다. 지운 것은 되돌리지 않는다."""
    table = {"decision": "decisions", "record": "records"}.get(c["kind"])
    if not table:
        return True
    r = db.execute(f"SELECT member, shared, gone FROM {table} WHERE id=?", (c["target"],)).fetchone()
    return not r["gone"] and (r["member"] == who.member or r["shared"] and not {"shared", "reason"} & set(json.loads(c["after"] or "{}")))


def visible(db: sqlite3.Connection, who: int | None, kind: str, target: int) -> bool:
    """변경 기록 한 줄을 이 사람에게 보여도 되나."""
    if kind == "memo":
        return False                                                # 메모는 되돌릴 것이 없다
    table = {"decision": "decisions", "record": "records"}.get(kind)
    return not table or bool(db.execute(f"SELECT 1 FROM {table} WHERE id=? AND (member=? OR shared=1 AND gone=0)", (target, who)).fetchone())


def waiting(store: Store, who: Actor) -> dict[str, int]:
    """첫 화면에 보일 수."""
    with store.read() as db:
        one = lambda q: db.execute(q, (who.member,)).fetchone()[0]  # noqa: E731
        return {"open": db.execute("SELECT count(*) FROM decisions WHERE shared=1 AND gone=0 AND state='open' AND replaced_by IS NULL").fetchone()[0],
                "mine": one("SELECT count(*) FROM decisions WHERE member=? AND shared=0 AND gone=0"), "records": one("SELECT count(*) FROM records WHERE member=? AND shared=0 AND gone=0")}

