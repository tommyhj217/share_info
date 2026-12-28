"""지식: 올리기(제안) · 찾기 · 읽기, 그리고 사람의 승인 · 거절.

한 공간(공통 · 분야 하나 · 프로젝트 하나)에서 한 주제에는 글이 하나다. 고치면 새 글이 아니라 그 글의 다음 판이 된다.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from .store import Actor, Refused, Store, move, name_key, stamp, text_field

KINDS = {"common": "공통", "field": "분야", "project": "프로젝트"}
TOPIC, SUMMARY, BODY = 80, 160, 40_000
_PARTICLE = "은는이가을를의에도로와과만"
_PARTICLES = ("에서", "으로", "에게", "까지", "부터", "이나", "하고", "처럼", "보다")
_ROW = ("SELECT e.id, e.topic, e.confirmed, e.proposed, s.kind, s.name AS space, r.*, m.name AS author FROM entries e JOIN spaces s ON s.id=e.space "
        "JOIN revisions r ON r.entry=e.id JOIN members m ON m.id=r.member ")


def ref(v: object, letter: str = "K") -> int:
    m = re.fullmatch(rf"\s*{letter}?-?(\d{{1,9}})\s*", str(v), re.I)
    if not m:
        raise Refused(f"번호를 읽지 못했습니다. 예: {letter}-3")
    return int(m[1])


def place(kind: str, space: str) -> str:
    return KINDS[kind] if kind == "common" else f"{KINDS[kind]}:{space}"


def brief(r: sqlite3.Row) -> dict[str, Any]:
    """목록에 나가는 꼴. 본문은 넣지 않는다."""
    return {"id": f"K-{r['id']}", "where": place(r["kind"], r["space"]), "topic": r["topic"], "summary": r["summary"],
            "state": "확정" if r["n"] == r["confirmed"] else "제안(확인 전)", "by": r["author"], "updated": r["created"][:10]}


def _space(db: sqlite3.Connection, kind: str, name: str, make: bool) -> int | None:
    if kind not in KINDS:
        raise Refused("scope 는 common, field, project 중 하나입니다.")
    if kind == "common" and name.strip():
        raise Refused("공통(common) 지식에는 분야나 프로젝트 이름을 적지 않습니다.")
    if kind != "common" and not name.strip():
        raise Refused(f"{KINDS[kind]} 이름(name)을 적어 주세요.")
    name = "공통" if kind == "common" else text_field(f"{KINDS[kind]} 이름", name, 40, one_line=True)[0]
    row = db.execute("SELECT id FROM spaces WHERE kind=? AND name_key=?", (kind, name_key(name))).fetchone()
    if row:
        return int(row["id"])
    return db.execute("INSERT INTO spaces(kind,name,name_key) VALUES(?,?,?)", (kind, name, name_key(name))).lastrowid if make else None


def _similar(db: sqlite3.Connection, eid: int, topic: str) -> list[dict[str, str]]:
    """이름이 비슷한 다른 주제. 같은 이야기가 두 글로 갈라지지 않게 알려만 준다."""
    def pairs(s: str) -> set[str]:
        k = name_key(s)
        return {k[i:i + 2] for i in range(len(k) - 1)} or {k}
    mine, out = pairs(topic), []
    for r in db.execute("SELECT e.id, e.topic, s.kind, s.name FROM entries e JOIN spaces s ON s.id=e.space WHERE e.id<>? AND coalesce(e.confirmed,e.proposed) IS NOT NULL", (eid,)):
        its = pairs(r["topic"])
        score = len(mine & its) / min(len(mine), len(its)) * (0.5 + 0.5 * min(len(mine), len(its)) / max(len(mine), len(its)))
        if score >= 0.5:
            out.append((score, {"id": f"K-{r['id']}", "where": place(r["kind"], r["name"]), "topic": r["topic"]}))
    return [x for _, x in sorted(out, key=lambda t: -t[0])[:3]]


def propose(store: Store, who: Actor, scope: str, topic: str, summary: str, body: str, name: str = "", tags: list[str] | None = None, source: str = "",
            base_revision: int | None = None) -> dict[str, Any]:
    """에이전트가 올린다. 언제나 제안으로만 들어가고, 이미 확정된 글은 사람이 승인할 때까지 그대로다."""
    assert who.member
    hits = 0

    def take(*a: Any, **k: Any) -> str:
        nonlocal hits
        out, n = text_field(*a, **k)
        hits += n
        return out
    topic = take("주제(topic)", topic, TOPIC, one_line=True)
    summary = take("한 줄 요약(summary)", summary, SUMMARY, one_line=True)
    body = take("본문(body)", body, BODY)
    source = take("근거(source)", source, 300, one_line=True, empty=True)
    if len(tags or []) > 8:
        raise Refused("태그는 8개까지 됩니다.")
    tag_text = ", ".join(dict.fromkeys(take("태그", t, 30, one_line=True).replace(",", " ") for t in tags or []))
    with store.write() as db:
        sid = _space(db, scope, name, make=True)
        e = db.execute("SELECT * FROM entries WHERE space=? AND topic_key=?", (sid, name_key(topic))).fetchone()
        old = {"confirmed": e["confirmed"], "proposed": e["proposed"]} if e else {"confirmed": None, "proposed": None}
        head = old["proposed"] or old["confirmed"]
        if head:
            r = db.execute("SELECT * FROM revisions WHERE entry=? AND n=?", (e["id"], head)).fetchone()
            if (r["summary"], r["body"], r["tags"], r["source"]) == (summary, body, tag_text, source):
                return {"id": f"K-{e['id']}", "revision": head, "state": "확정" if head == old["confirmed"] else "제안(확인 전)", "changed": False,
                        "message": "이미 같은 내용이 있어 새로 올리지 않았습니다."}
            if base_revision != head:
                raise Refused(f"이 주제에는 이미 글이 있습니다: K-{e['id']} (최신 {head}판, {'확인 전 제안' if old['proposed'] else '확정'}). 한 주제에는 글 하나입니다. "
                              f"knowledge_read 로 K-{e['id']} 의 {head}판을 읽고(제안이면 proposal=true) 내용을 합친 뒤 base_revision={head} 으로 다시 올리세요.")
        elif base_revision is not None:
            raise Refused("고칠 글이 없습니다. 새 주제면 base_revision 을 빼고 올리세요.")
        eid = e["id"] if e else db.execute("INSERT INTO entries(space,topic,topic_key) VALUES(?,?,?)", (sid, topic, name_key(topic))).lastrowid
        topic = e["topic"] if e else topic
        n = db.execute("SELECT coalesce(max(n),0)+1 FROM revisions WHERE entry=?", (eid,)).fetchone()[0]
        search = "\x1f".join(map(name_key, (topic, tag_text, summary, body)))
        db.execute("INSERT INTO revisions(entry,n,base,summary,body,tags,source,member,client,created,masked,search) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (eid, n, head, summary, body, tag_text, source, who.member, who.client, stamp(), hits, search))
        move(db, who, "propose", "entry", eid, {"proposed": n}, note=f"{n}판")
        out: dict[str, Any] = {"id": f"K-{eid}", "revision": n, "state": "제안(확인 전)", "changed": True, "masked": hits,
                               "message": "제안으로 올렸습니다. 사람이 웹 화면에서 승인해야 확정됩니다. 승인은 사용자에게 맡기세요."
                                          + (f" 비밀값이나 개인정보로 보이는 {hits}곳을 가리고 저장했습니다." if hits else "")}
        if near := _similar(db, eid, topic):
            out["similar_topics"] = near
        return out


def _forms(word: str) -> list[str]:
    """'절차를' 로도 '절차' 를 찾게, 조사로 보이는 끝을 뗀 꼴을 더한다."""
    out = [word]
    if word and "가" <= word[-1] <= "힣":
        if len(word) >= 4 and word.endswith(_PARTICLES):
            out.append(word[:-2])
        elif len(word) >= 3 and word[-1] in _PARTICLE:
            out.append(word[:-1])
    return out


def search(store: Store, query: str = "", scope: str = "", name: str = "", include_proposals: bool = False, limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """한 줄 요약만 준다. 낱말이 모두 든 글을 먼저, 없으면 절반 넘게 든 글을 '일부만 맞음' 으로 준다."""
    words = list(dict.fromkeys(w for w in map(name_key, query.split()) if w))[:12]
    with store.read() as db:
        where, args = "1=1", []
        if scope:
            if scope == "common" or name.strip():
                where, args = "e.space=?", [_space(db, scope, name, make=False) or 0]
            elif scope in KINDS:
                where, args = "s.kind=?", [scope]
            else:
                raise Refused("scope 는 common, field, project 중 하나입니다.")
        elif name.strip():
            raise Refused("이름(name)을 적을 때는 scope 를 field 나 project 로 함께 적어 주세요.")
        rows = db.execute(_ROW + f"WHERE {where} AND (r.n=e.confirmed OR r.n=e.proposed) ORDER BY r.created DESC, e.id DESC", args).fetchall()
        spaces = [place(r["kind"], r["name"]) for r in db.execute(
            "SELECT DISTINCT s.kind, s.name FROM spaces s JOIN entries e ON e.space=s.id WHERE coalesce(e.confirmed,e.proposed) IS NOT NULL ORDER BY s.kind, s.name")]
    full: list[tuple[float, sqlite3.Row]] = []
    part: list[tuple[float, sqlite3.Row]] = []
    for r in rows:
        score, hit = 0.0, 0
        parts = r["search"].split("\x1f")
        for w in words:
            got = max((weight * (1.0 if i == 0 else 0.9) for i, form in enumerate(_forms(w)) for weight, text in zip((6, 4, 3, 1), parts, strict=True) if form in text), default=0.0)
            score, hit = score + got, hit + (got > 0)
        if hit == len(words):
            full.append((score, r))
        elif hit * 2 >= len(words):
            part.append((score, r))

    def is_ok(r: sqlite3.Row) -> bool:
        return include_proposals or r["n"] == r["confirmed"]
    good = [x for x in full if is_ok(x[1])]
    partial = not good and bool(good := [x for x in part if is_ok(x[1])])
    good.sort(key=lambda x: -x[0])
    limit, offset = max(1, min(limit, 50)), max(0, offset)
    out: dict[str, Any] = {"total": len(good), "items": [brief(r) for _, r in good[offset:offset + limit]]}
    if partial:
        out["note"] = "낱말이 모두 든 글은 없어 일부만 맞는 글입니다."
    if offset + limit < len(good):
        out["next_offset"] = offset + limit
    waiting = 0 if include_proposals else sum(not is_ok(r) for _, r in full)
    if waiting:
        out["proposals_not_shown"] = waiting
    if not words:
        out["spaces"] = spaces
    return out


def read(store: Store, entry: int, proposal: bool = False, revision: int | None = None) -> dict[str, Any]:
    with store.read() as db:
        e = db.execute("SELECT * FROM entries WHERE id=?", (entry,)).fetchone()
        if not e:
            raise Refused(f"K-{entry} 가 없습니다.")
        n = revision or (e["proposed"] if proposal else e["confirmed"])
        if not n:
            last = db.execute("SELECT action, note FROM changes WHERE kind='entry' AND target=? ORDER BY seq DESC LIMIT 1", (entry,)).fetchone()
            if proposal:
                raise Refused(f"K-{entry} 에는 확인을 기다리는 제안이 없습니다." + (f" 사람이 거절했습니다. 이유: {last['note'] or '적지 않음'}" if last["action"] == "reject" else ""))
            raise Refused(f"K-{entry} 에는 확정된 글이 없습니다." + (" 확인 전 제안은 proposal=true 로 읽을 수 있습니다." if e["proposed"] else
                          f" 사람이 제안을 거절했습니다. 이유: {last['note'] or '적지 않음'}" if last["action"] == "reject" else ""))
        r = db.execute(_ROW + "WHERE e.id=? AND r.n=?", (entry, n)).fetchone()
        if not r:
            raise Refused(f"K-{entry} 에 {n}판이 없습니다.")
        state = "확정" if n == e["confirmed"] else "제안(확인 전)" if n == e["proposed"] else "지난 판"
        out = {**brief(r), "state": state, "revision": n, "tags": r["tags"], "source": r["source"] or "적지 않음", "body": r["body"], "masked": r["masked"]}
        if e["proposed"] and n != e["proposed"]:
            out["proposal_waiting"] = f"이 글을 고치자는 제안({e['proposed']}판)이 확인을 기다립니다. proposal=true 로 읽습니다."
        return out


# ---- 사람만 (웹 화면에서만 부른다)
def decide(store: Store, who: Actor, entry: int, revision: int, ok: bool, reason: str = "") -> int:
    """화면에서 본 판만 승인하거나 거절한다. 그새 제안이 바뀌었으면 다시 보게 한다."""
    if who.via != "web" or who.member is None:
        raise Refused("승인은 사람이 웹 화면에서만 할 수 있습니다.")
    reason = text_field("이유", reason, 300, one_line=True, empty=True)[0]
    with store.write() as db:
        e = db.execute("SELECT * FROM entries WHERE id=?", (entry,)).fetchone()
        if not e:
            raise Refused(f"K-{entry} 가 없습니다.")
        if e["proposed"] != revision:
            raise Refused("보고 계신 동안 제안이 바뀌었거나 이미 처리됐습니다. 지금 내용을 다시 확인해 주세요.")
        if ok:
            return move(db, who, "approve", "entry", entry, {"confirmed": revision, "proposed": None}, note=reason or f"{revision}판")
        return move(db, who, "reject", "entry", entry, {"proposed": None}, note=reason)


def waiting(store: Store) -> list[dict[str, Any]]:
    with store.read() as db:
        return [{**brief(r), "client": r["client"], "masked": r["masked"], "source": r["source"], "edit": r["confirmed"] is not None, "eid": r["id"]}
                for r in db.execute(_ROW + "WHERE r.n=e.proposed ORDER BY r.created")]


def page(store: Store, entry: int) -> dict[str, Any]:
    """웹 화면 한 장에 필요한 것 전부."""
    with store.read() as db:
        revs = [dict(r) for r in db.execute(_ROW + "WHERE e.id=? ORDER BY r.n DESC", (entry,))]
        if not revs:
            raise Refused(f"K-{entry} 가 없습니다.")
        by = {r["n"]: r for r in revs}
        top = revs[0]
        return {"id": entry, "topic": top["topic"], "where": place(top["kind"], top["space"]), "revs": revs, "confirmed": by.get(top["confirmed"]), "proposed": by.get(top["proposed"]),
                "similar": _similar(db, entry, top["topic"])}
