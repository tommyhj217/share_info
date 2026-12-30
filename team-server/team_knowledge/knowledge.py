"""지식: 올리기(제안) · 찾기 · 읽기, 그리고 사람의 승인 · 거절.

한 공간(공통 · 분야 하나 · 프로젝트 하나)에서 한 주제에는 글이 하나다. 고치면 새 글이 아니라 그 글의 다음 판이 된다.

민감한 글(sensitive)은 웹에 로그인한 사람에게만 보인다. 에이전트에게는 없는 글과 똑같이 답한다.
- 목록 · 찾기 · 건수 · 공간 이름 · 비슷한 주제에서 빠지고, 번호로 읽거나 고치려 하면 '없습니다' 라고 한다.
- 볼 수 없는 프로젝트의 글도 사람과 에이전트 모두에게 없는 글과 똑같이 답한다 (access.py).
- 에이전트가 같은 주제로 올리면 거절하지 않는다(거절하면 있다는 것이 드러난다). 새 글처럼 받아 짝(behind)으로 두고,
  사람이 그 민감한 글의 고침으로 옮기거나 거절한다.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import access
from .mask import tidy
from .store import Actor, Refused, Store, move, name_key, stamp, state_of, text_field

KINDS = {"common": "공통", "field": "분야", "project": "프로젝트"}
TOPIC, SUMMARY, BODY = 80, 160, 40_000
TWIN = "\x1f짝"                                              # 짝의 주제 열쇠에 붙인다. 받은 글에서는 제어 문자를 빼므로 겹칠 수 없다
CONTENT = ("confirmed", "proposed")
_PARTICLE = "은는이가을를의에도로와과만"
_PARTICLES = ("에서", "으로", "에게", "까지", "부터", "이나", "하고", "처럼", "보다")
_ROW = ("SELECT e.id, e.topic, e.confirmed, e.proposed, e.sensitive, e.behind, s.kind, s.name AS space, r.*, m.name AS author FROM entries e JOIN spaces s ON s.id=e.space "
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


def space_id(db: sqlite3.Connection, who: Actor, kind: str, name: str, make: bool) -> int | None:
    """있는 공간의 번호. 프로젝트는 볼 수 있는 것에서만 찾고, make 면 없을 때 새로 만든다(만든 사람만 보임)."""
    if kind not in KINDS:
        raise Refused("scope 는 common, field, project 중 하나입니다.")
    if kind == "common" and name.strip():
        raise Refused("공통(common) 지식에는 분야나 프로젝트 이름을 적지 않습니다.")
    if kind != "common" and not name.strip():
        raise Refused(f"{KINDS[kind]} 이름(name)을 적어 주세요.")
    if kind == "project":
        found = access.find(db, who, name)
        return int(found["id"]) if found else access.create(db, who, name) if make else None
    name = "공통" if kind == "common" else text_field(f"{KINDS[kind]} 이름", name, 40, one_line=True)[0]
    row = db.execute("SELECT id FROM spaces WHERE kind=? AND name_key=?", (kind, name_key(name))).fetchone()
    if row:
        return int(row["id"])
    return db.execute("INSERT INTO spaces(kind,name,name_key) VALUES(?,?,?)", (kind, name, name_key(name))).lastrowid if make else None


def _seen(who: Actor) -> str:
    """이 사람이나 에이전트에게 보이는 글만 고르는 조건."""
    return access.row(who, "e") + ("" if who.person else " AND e.sensitive=0")


def _entry(db: sqlite3.Connection, who: Actor, eid: int, write: bool = False) -> sqlite3.Row:
    e = db.execute(f"SELECT * FROM entries e WHERE id=? AND {_seen(who)}", (eid,)).fetchone()
    if not e:
        raise Refused(f"K-{eid} 가 없습니다.")
    if write:
        access.need(db, who, e["space"])
    return e  # type: ignore[no-any-return]


def _similar(db: sqlite3.Connection, who: Actor, eid: int, topic: str) -> list[dict[str, str]]:
    """이름이 비슷한 다른 주제. 같은 이야기가 두 글로 갈라지지 않게 알려만 준다."""
    def pairs(s: str) -> set[str]:
        k = name_key(s)
        return {k[i:i + 2] for i in range(len(k) - 1)} or {k}
    mine, out = pairs(topic), []
    for r in db.execute("SELECT e.id, e.topic, s.kind, s.name FROM entries e JOIN spaces s ON s.id=e.space WHERE e.id<>? AND coalesce(e.confirmed,e.proposed) IS NOT NULL "
                        f"AND {_seen(who)}", (eid,)):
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
        first = scope == "project" and space_id(db, who, scope, name, make=False) is None
        sid = space_id(db, who, scope, name, make=True)
        assert sid
        access.need(db, who, sid)
        if scope == "field" and not db.execute("SELECT 1 FROM entries WHERE space=? AND sensitive=0", (sid,)).fetchone():
            # 민감한 글만 있던 공간이면 전에 적은 이름 꼴(띄어쓰기·대소문자)이 새어 나가지 않게 지금 적은 꼴로 바꾼다
            db.execute("UPDATE spaces SET name=? WHERE id=?", (text_field("이름", name, 40, one_line=True)[0], sid))
        e = find(db, sid, topic)
        behind = None
        if e and e["sensitive"]:
            behind, e = e["id"], db.execute("SELECT * FROM entries WHERE behind=?", (e["id"],)).fetchone()
        if not e or e["members_only"]:
            access.need(db, who, sid, new=True)
        head = (e["proposed"] or e["confirmed"]) if e else None
        if head and base_revision != head and not _same(db, e["id"], head, summary, body, tag_text, source):
            raise Refused(f"이 주제에는 이미 글이 있습니다: K-{e['id']} (최신 {head}판, {'확인 전 제안' if e['proposed'] else '확정'}). 한 주제에는 글 하나입니다. "
                          f"knowledge_read 로 K-{e['id']} 의 {head}판을 읽고(제안이면 proposal=true) 내용을 합친 뒤 base_revision={head} 으로 다시 올리세요.")
        if not head and base_revision is not None:
            raise Refused("고칠 글이 없습니다. 새 주제면 base_revision 을 빼고 올리세요.")
        e = e or create(db, sid, topic, behind)
        out = _put(db, who, e, summary, body, tag_text, source, hits)
        if first:
            out["message"] += f" '{name.strip()}' 은(는) 처음 보는 이름이라 새 프로젝트(P-{sid})를 만들었고, 지금은 이 사용자만 봅니다. 함께 볼 사람은 사용자가 웹의 '프로젝트' 화면에서 더합니다. 있던 프로젝트를 뜻했다면 사용자에게 알리세요."
        return out


def find(db: sqlite3.Connection, space: int, topic: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM entries WHERE space=? AND topic_key=?", (space, name_key(topic))).fetchone()  # type: ignore[no-any-return]


def create(db: sqlite3.Connection, space: int, topic: str, behind: int | None = None) -> sqlite3.Row:
    eid = db.execute("INSERT INTO entries(space,topic,topic_key,behind) VALUES(?,?,?,?)", (space, topic, name_key(topic) + (TWIN if behind else ""), behind)).lastrowid
    return db.execute("SELECT * FROM entries WHERE id=?", (eid,)).fetchone()  # type: ignore[no-any-return]


def _same(db: sqlite3.Connection, eid: int, n: int, *text: str) -> bool:
    return tuple(db.execute("SELECT summary, body, tags, source FROM revisions WHERE entry=? AND n=?", (eid, n)).fetchone()) == text


def add_revision(db: sqlite3.Connection, who: Actor, e: sqlite3.Row, summary: str, body: str, tags: str, source: str, hits: int, action: str = "propose", batch: int | None = None,
                 author: sqlite3.Row | None = None) -> int:
    """가린 글을 다음 판으로 더하고 제안으로 올린다. 제안이 들어가는 길은 모두 여기를 지난다."""
    n: int = db.execute("SELECT coalesce(max(n),0)+1 FROM revisions WHERE entry=?", (e["id"],)).fetchone()[0]
    search = "\x1f".join(map(name_key, (e["topic"], tags, summary, body)))
    db.execute("INSERT INTO revisions(entry,n,base,summary,body,tags,source,member,client,created,masked,search,import) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (e["id"], n, e["proposed"] or e["confirmed"], summary, body, tags, source, author["member"] if author else who.member, author["client"] if author else who.client, stamp(), hits, search, batch))
    move(db, who, action, "entry", e["id"], {k: e[k] for k in CONTENT}, {"proposed": n}, note=f"{n}판")
    return n


def _put(db: sqlite3.Connection, who: Actor, e: sqlite3.Row, summary: str, body: str, tags: str, source: str, hits: int) -> dict[str, Any]:
    """에이전트에게 돌려줄 말까지."""
    head = e["proposed"] or e["confirmed"]
    if head and _same(db, e["id"], head, summary, body, tags, source):
        return {"id": f"K-{e['id']}", "revision": head, "state": "제안(확인 전)" if e["proposed"] else "확정", "changed": False,
                "message": "이미 같은 내용이 있어 새로 올리지 않았습니다."}
    n = add_revision(db, who, e, summary, body, tags, source, hits)
    out: dict[str, Any] = {"id": f"K-{e['id']}", "revision": n, "state": "제안(확인 전)", "changed": True, "masked": hits,
                           "message": "제안으로 올렸습니다. 사람이 웹 화면에서 승인해야 확정됩니다. 승인은 사용자에게 맡기세요."
                                      + (f" 비밀값이나 개인정보로 보이는 {hits}곳을 가리고 저장했습니다." if hits else "")}
    if near := _similar(db, who, e["id"], e["topic"]):
        out["similar_topics"] = near
    return out


def edit(store: Store, who: Actor, entry: int, base_revision: int, text: str, old: str | None = None, summary: str = "", source: str = "") -> dict[str, Any]:
    """있는 글의 한 대목을 바꾸거나(old 있음) 끝에 덧붙인다(old 없음). 나머지는 읽은 판 그대로 두고, 올리기와 똑같이 제안이 된다."""
    assert who.member
    with store.write() as db:
        e = _entry(db, who, entry, write=True)
        head = e["proposed"] or e["confirmed"]
        if not head:
            raise Refused(f"K-{entry} 에는 고칠 글이 없습니다. knowledge_propose 로 올리세요.")
        if base_revision != head:
            raise Refused(f"읽은 뒤에 글이 바뀌었거나 다른 판을 읽었습니다. K-{entry} 의 최신은 {head}판({'확인 전 제안, proposal=true 로 읽기' if e['proposed'] else '확정'})입니다. 다시 읽고 고치세요.")
        r = db.execute("SELECT * FROM revisions WHERE entry=? AND n=?", (entry, head)).fetchone()
        if old is None:
            if not text.strip():
                raise Refused("덧붙일 글이 비어 있습니다.")
            body = r["body"] + "\n\n" + text.strip("\r\n")
        else:
            old = tidy(old)
            if not old.strip():
                raise Refused("바꿀 대목(old_text)이 비어 있습니다. 덧붙이려면 knowledge_append 를 쓰세요.")
            found = r["body"].count(old)
            if not found:
                raise Refused(f"K-{entry} 의 {head}판에 그 대목이 없습니다. 띄어쓰기와 줄바꿈까지 읽은 그대로 적어 주세요.")
            if found > 1 or r["body"].find(old, r["body"].find(old) + 1) >= 0:
                raise Refused("그 대목이 여러 곳에 있어 어디를 바꿀지 알 수 없습니다. 앞뒤 글을 더 넣어 한 곳만 맞게 적어 주세요.")
            body = r["body"].replace(old, text)
        body, hits = text_field("본문(body)", body, BODY)           # 새로 적은 곳만이 아니라 이어진 글 전체를 가린다. 이어 붙여야 드러나는 값이 있다
        if summary.strip():
            summary, n = text_field("한 줄 요약(summary)", summary, SUMMARY, one_line=True)
            hits += n
        if source.strip():
            source, n = text_field("근거(source)", source, 300, one_line=True)
            hits += n
        return _put(db, who, e, summary.strip() or r["summary"], body, r["tags"], source.strip() or r["source"], hits)


def _forms(word: str) -> list[str]:
    """'절차를' 로도 '절차' 를 찾게, 조사로 보이는 끝을 뗀 꼴을 더한다."""
    out = [word]
    if word and "가" <= word[-1] <= "힣":
        if len(word) >= 4 and word.endswith(_PARTICLES):
            out.append(word[:-2])
        elif len(word) >= 3 and word[-1] in _PARTICLE:
            out.append(word[:-1])
    return out


def search(store: Store, who: Actor, query: str = "", scope: str = "", name: str = "", include_proposals: bool = False, limit: int = 20, offset: int = 0) -> dict[str, Any]:
    """한 줄 요약만 준다. 낱말이 모두 든 글을 먼저, 없으면 절반 넘게 든 글을 '일부만 맞음' 으로 준다."""
    words = list(dict.fromkeys(w for w in map(name_key, query.split()) if w))[:12]
    with store.read() as db:
        where, args = "1=1", []
        if scope:
            if scope == "common" or name.strip():
                where, args = "e.space=?", [space_id(db, who, scope, name, make=False) or 0]
            elif scope in KINDS:
                where, args = "s.kind=?", [scope]
            else:
                raise Refused("scope 는 common, field, project 중 하나입니다.")
        elif name.strip():
            raise Refused("이름(name)을 적을 때는 scope 를 field 나 project 로 함께 적어 주세요.")
        rows = db.execute(_ROW + f"WHERE {where} AND {_seen(who)} AND (r.n=e.confirmed OR r.n=e.proposed) ORDER BY r.created DESC, e.id DESC", args).fetchall()
        spaces = [place(r["kind"], r["name"]) for r in db.execute(
            "SELECT DISTINCT s.kind, s.name FROM spaces s JOIN entries e ON e.space=s.id WHERE coalesce(e.confirmed,e.proposed) IS NOT NULL "
            f"AND {_seen(who)} ORDER BY s.kind, s.name")]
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


def read(store: Store, who: Actor, entry: int, proposal: bool = False) -> dict[str, Any]:
    with store.read() as db:
        e = _entry(db, who, entry)
        n = e["proposed"] if proposal else e["confirmed"]
        if not n:
            last = db.execute("SELECT action, note FROM changes WHERE kind='entry' AND target=? AND action NOT IN ('hide','unhide') ORDER BY seq DESC LIMIT 1", (entry,)).fetchone()
            if proposal:
                raise Refused(f"K-{entry} 에는 확인을 기다리는 제안이 없습니다." + (f" 사람이 거절했습니다. 이유: {last['note'] or '적지 않음'}" if last["action"] == "reject" else ""))
            raise Refused(f"K-{entry} 에는 확정된 글이 없습니다." + (" 확인 전 제안은 proposal=true 로 읽을 수 있습니다." if e["proposed"] else
                          f" 사람이 제안을 거절했습니다. 이유: {last['note'] or '적지 않음'}" if last["action"] == "reject" else ""))
        r = db.execute(_ROW + "WHERE e.id=? AND r.n=?", (entry, n)).fetchone()
        out = {**brief(r), "revision": n, "tags": r["tags"], "source": r["source"] or "적지 않음", "body": r["body"], "masked": r["masked"]}
        if e["proposed"] and n != e["proposed"]:
            out["proposal_waiting"] = f"이 글을 고치자는 제안({e['proposed']}판)이 확인을 기다립니다. proposal=true 로 읽습니다."
        return out


# ---- 사람만 (웹 화면에서만 부른다)
def decide(store: Store, who: Actor, entry: int, revision: int, ok: bool, reason: str = "") -> int:
    """화면에서 본 판만 승인하거나 거절한다. 그새 제안이 바뀌었으면 다시 보게 한다."""
    if not who.person:
        raise Refused("승인은 사람이 웹 화면에서만 할 수 있습니다.")
    reason = text_field("이유", reason, 300, one_line=True, empty=True)[0]
    with store.write() as db:
        e = _waiting_one(db, who, entry, revision)
        old = {k: e[k] for k in CONTENT}
        if ok:
            return move(db, who, "approve", "entry", entry, old, {"confirmed": revision, "proposed": None}, note=reason or f"{revision}판")
        return move(db, who, "reject", "entry", entry, old, {"proposed": None}, note=reason)


def _waiting_one(db: sqlite3.Connection, who: Actor, entry: int, revision: int) -> sqlite3.Row:
    e = _entry(db, who, entry, write=True)
    if e["proposed"] != revision:
        raise Refused("보고 계신 동안 제안이 바뀌었거나 이미 처리됐습니다. 지금 내용을 다시 확인해 주세요.")
    return e


def hide(store: Store, who: Actor, kind: str, target: int, on: bool) -> int:
    """글이나 인계, 할 일을 에이전트에게 숨기거나 다시 보인다."""
    if not who.person:
        raise Refused("민감 표시는 사람이 웹 화면에서만 바꿀 수 있습니다.")
    with store.write() as db:
        from . import handover, tasks
        if kind == "entry":
            _entry(db, who, target, write=True)
        else:
            (handover._row if kind == "handover" else tasks._one)(db, who, target, write=True)
        old = state_of(db, kind, target, ("sensitive",))
        if old["sensitive"] == int(on):
            raise Refused("이미 그렇게 되어 있습니다.")
        return move(db, who, "hide" if on else "unhide", kind, target, old, {"sensitive": int(on)})


def merge(store: Store, who: Actor, entry: int, revision: int) -> int:
    """민감한 글을 모르고 올린 짝의 제안을 그 민감한 글의 제안으로 옮긴다. 확정은 거기서 따로 한다."""
    if not who.person:
        raise Refused("옮기기는 사람이 웹 화면에서만 할 수 있습니다.")
    with store.write() as db:
        e = _waiting_one(db, who, entry, revision)
        if not e["behind"]:
            raise Refused("옮길 민감한 글이 없습니다.")
        r = db.execute("SELECT * FROM revisions WHERE entry=? AND n=?", (entry, revision)).fetchone()
        main = _entry(db, who, e["behind"])
        move(db, who, "merge", "entry", entry, {k: e[k] for k in CONTENT}, {"proposed": None}, note=f"K-{main['id']} 로 옮김")
        add_revision(db, who, main, r["summary"], r["body"], r["tags"], r["source"], r["masked"], "merge", r["import"], author=r)
        return int(main["id"])


def mentions(db: sqlite3.Connection, who: Actor, text: str, but: int = 0) -> list[dict[str, Any]]:
    """글에 민감한 글의 주제나 번호가 들어 있나. 사람에게만 알린다(에이전트에게 알리면 그것으로 알아낼 수 있다)."""
    key = name_key(text)
    return [{"eid": e["id"], "topic": e["topic"]} for e in db.execute(f"SELECT id, topic, topic_key FROM entries e WHERE sensitive=1 AND id<>? AND behind IS NULL AND {_seen(who)}", (but,))
            if len(e["topic_key"]) >= 2 and e["topic_key"] in key or re.search(rf"(?i)(?<![a-z0-9])k-{e['id']}(?!\d)", text)]


def waiting(store: Store, who: Actor) -> list[dict[str, Any]]:
    with store.read() as db:
        return [{**brief(r), "client": r["client"], "import": r["import"], "masked": r["masked"], "source": r["source"], "edit": r["confirmed"] is not None, "eid": r["id"],
                 "sensitive": r["sensitive"], "behind": r["behind"]} for r in db.execute(_ROW + f"WHERE r.n=e.proposed AND {_seen(who)} ORDER BY r.created, e.id")]


def page(store: Store, who: Actor, entry: int) -> dict[str, Any]:
    """웹 화면 한 장에 필요한 것 전부."""
    with store.read() as db:
        e = _entry(db, who, entry)
        revs = [dict(r) for r in db.execute(_ROW + "WHERE e.id=? ORDER BY r.n DESC", (entry,))]
        by = {r["n"]: r for r in revs}
        now = by.get(e["proposed"]) or by.get(e["confirmed"])
        return {"id": entry, "topic": e["topic"], "where": place(revs[0]["kind"], revs[0]["space"]), "revs": revs, "confirmed": by.get(e["confirmed"]), "proposed": by.get(e["proposed"]),
                "sensitive": e["sensitive"], "behind": e["behind"], "similar": [x for x in _similar(db, who, entry, e["topic"]) if x["id"] != f"K-{e['behind']}"],
                "mentions": [] if e["sensitive"] or not now else mentions(db, who, " ".join((e["topic"], now["summary"], now["body"], now["tags"], now["source"])), e["behind"] or 0)}
