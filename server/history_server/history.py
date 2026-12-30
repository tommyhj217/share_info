"""쌓인 이력과 거기서 나온 항목: 받기, 보기, 찾기, 공개하기.

세션 하나를 통째로 받아 합친다(`take`). 같은 것을 몇 번 다시 보내도 결과가 같으므로, 보낸 쪽은 답을 받을 때까지 다시 보내면 된다.
사람이 웹에서 고치거나 지우거나 거둔 것은 다시 와도 되살아나지 않는다.
보이는 것은 '내 것', '구성원으로 있는 프로젝트에서 공개한 것', '팀 전체로 공개한 것' 뿐이고, 읽는 SQL 은 모두 `SEE` 를 붙인다. 바꾸는 SQL 은 구성원일 때만인 `IN` 을 붙인다.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterable
from typing import Any

from . import people, wiki
from .atrimem import search
from .people import Me
from .store import Refused, Store, later, line, log, name_key, stamp

KINDS = {"done": "한 일", "decision": "정한 것", "failed": "안 된 것", "fact": "지식", "next": "남은 일", "blocked": "막힘"}
KNOW, LEFT = ("decision", "failed", "fact"), ("next", "blocked")
CHECK = {"pass": "통과", "fail": "실패", "unknown": "결과 모름"}
TOOLS = {"claude-code": "Claude Code", "copilot-cli": "Copilot CLI", "copilot-vscode": "VS Code Copilot", "pi": "pi"}
_MEMBER = "EXISTS(SELECT 1 FROM members m WHERE m.project=x.project AND m.person=:me)"
IN = f"x.gone='' AND (x.person=:me OR x.shared<>'') AND {_MEMBER}"
SEE = f"({IN} OR x.gone='' AND x.shared<>'' AND x.wide=1)"
ITEMS = (f"SELECT x.*, {_MEMBER} AS inside, w.name AS by, s.title AS session_title, s.shared AS session_shared, s.wide AS session_wide, p.name AS project_name, p.key AS project_key FROM items x JOIN people w ON w.id=x.person JOIN sessions s ON s.id=x.session "
         f"JOIN projects p ON p.id=x.project WHERE {SEE}")
SESSIONS = f"SELECT x.*, {_MEMBER} AS inside, w.name AS by, p.name AS project_name, p.key AS project_key FROM sessions x JOIN people w ON w.id=x.person JOIN projects p ON p.id=x.project WHERE {SEE}"
MOST_ITEMS, TEXT = 300, 400
NOTHING = "그런 기록이 없습니다."


# ---- 받기
def _str(d: dict[str, Any], k: str, most: int, empty: bool = True) -> str:
    v = d.get(k, "")
    if not isinstance(v, str):
        raise Refused("보낸 내용의 모양이 맞지 않습니다.")
    return line(k, v, most, empty)


def _list(d: dict[str, Any], k: str, most: int) -> list[dict[str, Any]]:
    v = d.get(k) or []
    if not isinstance(v, list) or len(v) > most or not all(isinstance(x, dict) for x in v):
        raise Refused("보낸 내용의 모양이 맞지 않거나 너무 많습니다.")
    return v


def _files(v: Any, most: int) -> list[str]:
    if not isinstance(v, list) or len(v) > most or not all(isinstance(x, str) and len(x) <= 300 for x in v):
        raise Refused("파일 목록의 모양이 맞지 않습니다.")
    return [f for f in v if line("파일", f, 300, True) == f and f and not re.match(r"[/\\~]|[A-Za-z]:|\.\.(?:/|$)", f)]     # 저장소 기준 경로만. 가릴 것이 든 이름은 뺀다


def _time(v: Any) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?\+00:00", v):
        raise Refused("시각의 모양이 맞지 않습니다.")
    return min(v, stamp())


def _name(kind: str, text: str) -> str:
    """같은 종류의 같은 말이면 같은 것."""
    return hashlib.sha256(f"{kind}:{name_key(text)}".encode()).hexdigest()[:32]


def read(d: dict[str, Any]) -> dict[str, Any]:
    """받은 글을 저장할 모양으로. 가리고 길이를 본다. 모르는 칸(대화, 명령의 출력 따위)이 있으면 받지 않는다."""
    known = {"project", "session", "tool", "title", "started", "ended", "items", "commits", "checks", "files"}
    if set(d) - known:
        raise Refused("받지 않는 칸이 들어 있습니다. 서버는 정리한 요점만 받습니다.")
    if not re.fullmatch(r"[0-9a-f]{64}", str(d.get("session"))) or d.get("tool") not in TOOLS:
        raise Refused("보낸 내용의 모양이 맞지 않습니다.")
    items = []
    for x in _list(d, "items", MOST_ITEMS):
        if set(x) - {"kind", "text", "why", "files", "said", "why_said", "at"} or x.get("kind") not in KINDS:
            raise Refused("받지 않는 항목이 들어 있습니다.")
        text, why = _str(x, "text", TEXT, False), _str(x, "why", TEXT)
        topic = text.partition(" = ")[0] if " = " in text and x["kind"] in ("decision", "fact") else ""
        items.append({"kind": x["kind"], "topic": name_key(topic), "text": text, "why": why, "files": json.dumps(_files(x.get("files") or [], 20), ensure_ascii=False),
                      "said": int(x.get("said") is True), "why_said": int(bool(why) and x.get("why_said") is True), "at": _time(x.get("at")), "key": _name(x["kind"], text)})
    commits = [{"id": x["id"], "title": _str(x, "title", TEXT)} for x in _list(d, "commits", 50) if re.fullmatch(r"[0-9a-f]{7,40}", str(x.get("id")))]
    checks = [{"name": _str(x, "name", 80, False), "result": x["result"], "at": _time(x.get("at"))} for x in _list(d, "checks", 30) if x.get("result") in CHECK]
    return {"key": d["session"], "tool": d["tool"], "title": _str(d, "title", TEXT, False), "started": _time(d.get("started")), "ended": _time(d.get("ended")), "items": items,
            "commits": json.dumps(commits, ensure_ascii=False), "checks": json.dumps(checks, ensure_ascii=False), "files": json.dumps(_files(d.get("files") or [], 100), ensure_ascii=False)}


def take(store: Store, me: Me, d: dict[str, Any]) -> dict[str, Any]:
    s = read(d)
    with store.write() as db:
        p = people.by_key(db, me, str(d.get("project")))
        if not p:
            raise Refused(people.NONE)
        pid, now = p["id"], stamp()
        auto = now if db.execute("SELECT auto FROM members WHERE project=? AND person=?", (pid, me.id)).fetchone()["auto"] else ""
        old = db.execute("SELECT * FROM sessions WHERE project=? AND person=? AND key=?", (pid, me.id, s["key"])).fetchone()
        if old and old["gone"]:
            return {"gone": True}                              # 본인이 지운 세션은 다시 와도 되살리지 않는다
        if old:
            sid, auto = old["id"], old["shared"]               # 공개한 세션에 더해지는 것은 함께 보이고, 거둔 세션에 더해지는 것은 나만 본다
            db.execute("UPDATE sessions SET title=?, started=min(started,?), ended=max(ended,?), commits=?, files=?, checks=? WHERE id=?", (s["title"], s["started"], s["ended"], s["commits"], s["files"], s["checks"], sid))
        else:
            sid = int(db.execute("INSERT INTO sessions(project,person,key,tool,title,started,ended,commits,files,checks,shared,stored) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (pid, me.id, s["key"], s["tool"], s["title"], s["started"], s["ended"], s["commits"], s["files"], s["checks"], auto, now)).lastrowid or 0)
        have = {r["key"]: r for r in db.execute("SELECT * FROM items WHERE session=?", (sid,))}
        new = 0
        for x in s["items"]:
            if (was := have.get(x["key"])) is not None:
                if not was["gone"] and not was["edited"]:      # 뒤에 이유를 적었거나, 사용자가 같은 말을 했거나, 파일을 알게 된 것
                    db.execute("UPDATE items SET why=CASE WHEN why='' THEN ? ELSE why END, why_said=max(why_said,?), said=max(said,?), files=CASE WHEN files='[]' THEN ? ELSE files END WHERE id=?",
                               (x["why"], int(x["why_said"] and was["why"] in ("", x["why"])), x["said"], x["files"], was["id"]))
                continue
            again = db.execute("SELECT state FROM items WHERE project=? AND person=? AND key=? AND gone='' ORDER BY id DESC LIMIT 1", (pid, me.id, x["key"])).fetchone()
            state = again["state"] if again and x["kind"] in KNOW else ""      # 틀렸다고 한 것이 다른 세션에서 또 와도 틀린 것이다
            iid = int(db.execute("INSERT INTO items(project,person,session,key,kind,topic,text,why,files,said,why_said,tool,at,state,shared) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (pid, me.id, sid, x["key"], x["kind"], x["topic"], x["text"], x["why"], x["files"], x["said"], x["why_said"], s["tool"], x["at"], state, auto)).lastrowid or 0)
            have[x["key"]] = db.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
            new += 1
            if x["topic"]:
                _replace(db, me, pid, iid, x)
            if x["kind"] == "done":                            # 남은 일로 적었던 것을 같은 말로 '했다' 고 적으면 끝난 것이다
                db.execute("UPDATE items SET state='end' WHERE project=? AND person=? AND kind IN ('next','blocked') AND state='' AND gone='' AND at<=? AND key IN (?,?)", (pid, me.id, x["at"], *(_name(k, x["text"]) for k in ("next", "blocked"))))
        now_left = {x["key"] for x in s["items"]}
        for k, r in have.items():                              # 남은 일은 그 세션에서 마지막으로 적은 것이 지금 것이다
            if r["kind"] in ("next", "blocked") and k not in now_left and not r["state"] and not r["edited"] and not r["gone"]:
                db.execute("UPDATE items SET state='end' WHERE id=?", (r["id"],))
        if new or not old:
            db.execute("UPDATE sessions SET stored=? WHERE id=?", (now, sid))
            log(db, me.id, "이력 받음", f"S-{sid} +{new}")
    return {"id": f"S-{sid}", "new": new}


def _replace(db: sqlite3.Connection, me: Me, pid: int, iid: int, x: dict[str, Any]) -> None:
    """'주제 = 값' 으로 적은 것을 나중에 다시 정하면 앞의 것은 '바뀜' 이 된다. 본인의 것끼리만, AI 만 한 말로 본인이 한 말을 바꾸지 않는다."""
    rows = db.execute("SELECT id, at, said FROM items WHERE project=? AND person=? AND topic=? AND kind=? AND gone='' AND replaced IS NULL AND id<>?", (pid, me.id, x["topic"], x["kind"], iid)).fetchall()
    for r in rows:
        first, second = ((r["id"], r["said"]), (iid, x["said"])) if r["at"] <= x["at"] else ((iid, x["said"]), (r["id"], r["said"]))
        if second[1] or not first[1]:
            db.execute("UPDATE items SET replaced=? WHERE id=?", (second[0], first[0]))


# ---- 보기
def _item(r: sqlite3.Row, me: Me) -> dict[str, Any]:
    d = {**dict(r), "files": json.loads(r["files"]), "mine": r["person"] == me.id and bool(r["inside"]), "name": KINDS[r["kind"]], "ai": TOOLS[r["tool"]]}
    if not d["mine"] and not (d["session_shared"] and (d["inside"] or d["session_wide"])):
        d["session_title"] = ""                                # 항목만 공개한 세션의 제목은 보이지 않는다
    return d


def _session(r: sqlite3.Row, me: Me) -> dict[str, Any]:
    return {**dict(r), **{k: json.loads(r[k]) for k in ("commits", "files", "checks")}, "mine": r["person"] == me.id and bool(r["inside"]), "ai": TOOLS[r["tool"]], "items": []}


def _once(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """같은 사람이 같은 말을 여러 세션에서 했으면 가장 최근 것 하나만."""
    seen: set[tuple[int, int, str]] = set()
    out = []
    for r in rows:
        k = (r["project"], r["person"], r["key"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def feed(db: sqlite3.Connection, me: Me, project: int, most: int = 40, before: str = "", who: int = 0) -> list[dict[str, Any]]:
    """세션마다 거기서 나온 것. 항목만 공개된 것은 세션 없이 그 항목만 나온다."""
    rows = [_session(r, me) for r in db.execute(f"{SESSIONS} AND x.project=:p AND (:w=0 OR x.person=:w) AND (:b='' OR x.ended<:b) ORDER BY x.ended DESC LIMIT :n", {"me": me.id, "p": project, "w": who, "b": before, "n": most})]
    by = {s["id"]: s for s in rows}
    low = rows[-1]["ended"] if len(rows) == most else ""
    loose: dict[int, dict[str, Any]] = {}
    for r in db.execute(f"{ITEMS} AND x.project=:p AND (:w=0 OR x.person=:w) ORDER BY x.at, x.id", {"me": me.id, "p": project, "w": who}):
        x = _item(r, me)
        if x["session"] in by:
            by[x["session"]]["items"].append(x)
        elif not x["mine"] and not x["session_shared"] and (not before or x["at"] < before) and x["at"] >= low:
            s = loose.setdefault(x["session"], {"id": 0, "title": "", "by": x["by"], "ai": x["ai"], "ended": x["at"], "mine": False, "shared": x["shared"], "wide": 0, "items": [], "commits": [], "files": [], "checks": []})
            s["items"].append(x)
            s["ended"], s["shared"] = max(s["ended"], x["at"]), max(s["shared"], x["shared"])
    return sorted([*rows, *loose.values()], key=lambda s: s["ended"], reverse=True)


def items(db: sqlite3.Connection, me: Me, project: int, kinds: tuple[str, ...], live: bool = False, most: int = 300, who: int = 0) -> list[dict[str, Any]]:
    """지식이나 남은 일 목록. live 면 지금 쓰는 것만 (틀림, 끝남, 바뀐 것은 빼고)."""
    more = " AND x.state NOT IN ('no','end') AND x.replaced IS NULL" if live else ""
    rows = db.execute(f"{ITEMS} AND x.project=:p AND (:w=0 OR x.person=:w) AND x.kind IN ({','.join(repr(k) for k in kinds)}){more} ORDER BY x.at DESC, x.id DESC", {"me": me.id, "p": project, "w": who})
    return _once(_item(r, me) for r in rows)[:most]


def writers(db: sqlite3.Connection, me: Me, project: int) -> list[dict[str, Any]]:
    """내가 볼 수 있는 것을 남긴 사람들. 볼 것이 없는 사람은 나오지 않는다. 나간 사람도 남긴 것이 보이면 나온다."""
    return [dict(r) for r in db.execute(f"SELECT id, name FROM people WHERE id IN (SELECT x.person FROM sessions x WHERE {SEE} AND x.project=:p UNION SELECT x.person FROM items x WHERE {SEE} AND x.project=:p) ORDER BY name", {"me": me.id, "p": project})]


def left(db: sqlite3.Connection, me: Me, project: int) -> list[dict[str, Any]]:
    """아직 남은 일. 30일이 지난 것은 뺀다. 끝났는지는 사람이 정한다."""
    return [x for x in items(db, me, project, LEFT, live=True) if x["at"] > later(days=-30)]


def team(db: sqlite3.Connection, me: Me, but: int = 0, most: int = 300) -> list[dict[str, Any]]:
    """팀 전체로 공개한 지식. 어느 프로젝트에서 나왔든 이 서버에 계정이 있으면 본다."""
    rows = db.execute(f"{ITEMS} AND x.wide=1 AND x.project<>:but AND x.kind IN ('decision','failed','fact') AND x.state NOT IN ('no','end') AND x.replaced IS NULL ORDER BY x.at DESC, x.id DESC", {"me": me.id, "but": but})
    return _once(_item(r, me) for r in rows)[:most]


def session(db: sqlite3.Connection, me: Me, sid: int) -> dict[str, Any]:
    r = db.execute(f"{SESSIONS} AND x.id=:id", {"me": me.id, "id": sid}).fetchone()
    if not r:
        raise Refused(NOTHING)
    s = _session(r, me)
    s["items"] = [_item(x, me) for x in db.execute(f"{ITEMS} AND x.session=:id ORDER BY x.at, x.id", {"me": me.id, "id": sid})]
    return s


def item(db: sqlite3.Connection, me: Me, iid: int) -> dict[str, Any]:
    r = db.execute(f"{ITEMS} AND x.id=:id", {"me": me.id, "id": iid}).fetchone()
    if not r:
        raise Refused(NOTHING)
    x = _item(r, me)
    x["past"] = [dict(p) for p in db.execute("SELECT text, why, at FROM past WHERE item=? ORDER BY id DESC", (iid,))] if x["mine"] else []      # 고치기 전의 말은 공개한 적이 없을 수 있다
    x["before"] = [_item(p, me) for p in db.execute(f"{ITEMS} AND x.replaced=:id ORDER BY x.at DESC", {"me": me.id, "id": iid})]
    x["trace"] = _trace(db, x)
    x["after"] = next((_item(p, me) for p in db.execute(f"{ITEMS} AND x.id=:id", {"me": me.id, "id": x["replaced"] or 0})), None)
    return x


def _trace(db: sqlite3.Connection, x: dict[str, Any]) -> list[dict[str, Any]]:
    """누가 언제 적고, 고치고, 맞음·틀림으로 했나. 공개는 지금 것만 적는다. 거둔 적이 있다는 것은 남에게 알리지 않는다."""
    did = [dict(r) for r in db.execute("SELECT c.at, c.what, w.name AS by FROM changes c JOIN people w ON w.id=c.person WHERE c.ref=? AND c.what IN ('고침','맞음','틀림','끝남','확인 전으로') ORDER BY c.id", (f"I-{x['id']}",))]
    if x["shared"]:
        did.append({"at": x["shared"], "what": "팀 전체에 공개함" if x["wide"] else "프로젝트에 공개함", "by": x["by"]})
    return [{"at": x["at"], "what": f"{x['ai']} 가 적음", "by": x["by"]}, *sorted(did, key=lambda c: c["at"])]


def overview(db: sqlite3.Connection, me: Me) -> list[dict[str, Any]]:
    out = []
    for p in people.projects(db, me):
        a = {"me": me.id, "p": p["id"], "seen": p["looked"]}
        n = db.execute(f"SELECT count(*) AS sessions, coalesce(sum(x.person=:me AND x.shared<>''),0) AS open, coalesce(sum(x.person<>:me AND x.shared>:seen),0) AS new, max(x.ended) AS last FROM sessions x WHERE {SEE} AND x.project=:p", a).fetchone()
        lone = db.execute(f"SELECT count(*) FROM items x WHERE {SEE} AND x.project=:p AND x.person<>:me AND x.shared>:seen AND NOT EXISTS(SELECT 1 FROM sessions s WHERE s.id=x.session AND s.shared<>'')", a).fetchone()[0]
        out.append({**p, **dict(n), "new": n["new"] + lone, "last": n["last"] or "", "know": len(items(db, me, p["id"], KNOW, live=True)), "left": len(left(db, me, p["id"])), "people": len(people.members(db, p["id"])),
                    "recent": feed(db, me, p["id"], 3)[:3]})
    return sorted(out, key=lambda p: p["last"], reverse=True)


# ---- 찾기
_WORD = re.compile(r"[0-9a-z_]+|[가-힣]+")


def has(column: str, word: str) -> bool:
    """조사가 달라도 찾는다: '저장에서' 로 '저장' 을, '지름을' 로 '지름은' 을. 짧은 영어 낱말은 통째로 같을 때만."""
    word = word.lower()
    if len(word) < 3 and word.isascii():
        return word in _WORD.findall(column)
    return word in column or bool(re.fullmatch(r"[가-힣]{3,}", word)) and (word[:-1] in column or len(word) > 3 and word[:-2] in column)


def find(db: sqlite3.Connection, me: Me, q: str, project: int = 0, most: int = 30) -> list[dict[str, Any]]:
    """볼 수 있는 것 가운데 낱말이 모두 든 것. 하나도 없으면 일부만 든 것."""
    words = search.words(q)
    if not words:
        return []
    a = {"me": me.id, "p": project}
    got: list[tuple[float, str, dict[str, Any]]] = []
    part: list[tuple[float, str, dict[str, Any]]] = []

    def judge(x: dict[str, Any], cols: list[str], body: str) -> None:
        low = [search.normalize(c).lower() for c in cols]
        hit = sum(any(has(c, w) for c in low) for w in words)
        if hit:
            x["excerpt"] = search.excerpt(body, q)
            (got if hit == len(words) else part).append((search.score(low, words, has), x.get("at") or x["ended"], x))
    for x in _once(_item(r, me) for r in db.execute(f"{ITEMS} AND (:p=0 OR x.project=:p) ORDER BY x.at DESC, x.id DESC", a)):
        judge(x, [x["text"], f"{x['why']} {x['name']}", " ".join([*x["files"], x["project_name"], x["by"], x["session_title"]])], x["why"])
    for r in db.execute(f"{SESSIONS} AND (:p=0 OR x.project=:p)", a):
        s = _session(r, me)
        body = " ".join([*(f"{c['id']} {c['title']}" for c in s["commits"]), *s["files"]])
        judge(s, [s["title"], "", f"{body} {s['project_name']} {s['by']}"], body)
    return [x for _, _, x in sorted(got or part, key=lambda g: g[:2], reverse=True)[:most]]


# ---- 에이전트에게 (PC 가 받아 둔다)
def told(x: dict[str, Any]) -> dict[str, Any]:
    """누가 어떤 근거로 한 말인지 늘 함께."""
    if "kind" not in x:
        return {"id": f"S-{x['id']}", "kind": "session", "name": "이력", "text": x["title"], "project": x["project_name"], "by": x["by"], "mine": x["mine"], "ai": x["ai"], "at": x["ended"], "basis": "에이전트의 정리와 커밋", "why": "",
                "files": x["files"][:20], "commits": x["commits"]}
    basis = "사람이 맞다고 함" if x["state"] == "ok" else "사람이 말함" if x["said"] else "에이전트가 적음, 확인 전"
    return {"id": f"I-{x['id']}", "kind": x["kind"], "name": x["name"], "text": x["text"], "why": x["why"], "why_by": ("사람이 말함" if x["why_said"] else "에이전트가 적음") if x["why"] else "", "files": x["files"], "project": x["project_name"],
            "by": x["by"], "mine": x["mine"], "ai": x["ai"], "at": x["at"], "basis": basis, "team": bool(x["wide"]), "old": bool(x["replaced"]), "state": x["state"]}


def brief(store: Store, me: Me, key: str) -> dict[str, Any]:
    with store.read() as db:
        p = people.by_key(db, me, key)
        if not p:
            raise Refused(people.NONE)
        mine = {"me": me.id, "p": p["id"]}
        return {"project": {"id": p["id"], "name": p["name"]}, "items": [told(x) for x in [*items(db, me, p["id"], KNOW, live=True), *left(db, me, p["id"])]],
                "team": [told(x) for x in team(db, me, but=p["id"], most=100)], "overview": wiki.overview(db, me, p["id"]),
                "sessions": [told(_session(r, me)) for r in db.execute(f"{SESSIONS} AND x.project=:p ORDER BY x.ended DESC LIMIT 20", mine)]}


def found(store: Store, me: Me, q: str) -> dict[str, Any]:
    with store.read() as db:
        return {"items": [told(x) for x in find(db, me, q, most=20)]}


# ---- 웹에서만: 공개하기, 맞음·틀림, 고치기, 지우기. 모두 본인의 것만
def act(store: Store, me: Me, kind: str, ids: list[int], do: str, form: dict[str, str]) -> None:
    if kind not in ("s", "i") or do not in ("open", "team", "close", "delete", "ok", "no", "end", "", "edit"):
        raise Refused("모르는 요청입니다.")
    table, sign = ("sessions", "S") if kind == "s" else ("items", "I")
    with store.write() as db:
        for i in ids:
            r = db.execute(f"SELECT x.* FROM {table} x WHERE x.id=:id AND x.person=:me AND {IN}", {"id": i, "me": me.id}).fetchone()
            if not r:
                raise Refused(NOTHING)
            if do in ("open", "team", "close"):
                on, wide = "" if do == "close" else stamp(), int(do == "team")
                db.execute(f"UPDATE {table} SET shared=?, wide=? WHERE id=?", (on, wide, i))
                if kind == "s":                                # 세션을 공개하면 거기서 나온 것까지
                    db.execute("UPDATE items SET shared=?, wide=? WHERE session=? AND gone=''", (on, wide, i))
            elif do == "delete":                               # 글은 지우고, 다시 와도 받지 않도록 자리만 남긴다
                db.execute("DELETE FROM past WHERE item IN (SELECT id FROM items WHERE session=?)" if kind == "s" else "DELETE FROM past WHERE item=?", (i,))
                if kind == "s":
                    db.execute("DELETE FROM items WHERE session=?", (i,))
                    db.execute("UPDATE sessions SET gone=?, shared='', wide=0, title='', commits='[]', files='[]', checks='[]' WHERE id=?", (stamp(), i))
                else:
                    db.execute("UPDATE items SET gone=?, shared='', wide=0, text='', why='', files='[]', topic='' WHERE id=?", (stamp(), i))
                    db.execute("UPDATE items SET replaced=NULL WHERE replaced=?", (i,))
            elif kind == "s":
                raise Refused("모르는 요청입니다.")
            elif do == "edit":                                 # 본인이 고친 말이니 사람이 말한 것이다
                text, why = line("내용", form.get("text", ""), TEXT), line("이유", form.get("why", ""), TEXT, True)
                db.execute("INSERT INTO past(item,text,why,at) VALUES(?,?,?,?)", (i, r["text"], r["why"], stamp()))
                db.execute("UPDATE items SET text=?, why=?, said=?, why_said=?, edited=? WHERE id=?", (text, why, int(r["said"] or text != r["text"]), int(bool(why) and (r["why_said"] or why != r["why"])), stamp(), i))
            else:
                if (do == "end") > (r["kind"] in LEFT):
                    raise Refused("남은 일과 막힘만 끝낼 수 있습니다.")
                db.execute("UPDATE items SET state=? WHERE id=?", (do, i))
            if do in ("delete", "edit", "close"):               # 그 말이 든 위키 글을 남기지 않는다. 위키는 곧 다시 써진다
                db.execute("UPDATE wikis SET body='', sources='{}', hash='' WHERE project=?", (r["project"],))
            log(db, me.id, {"open": "공개함", "team": "팀 전체에 공개함", "close": "공개 거둠", "delete": "지움", "ok": "맞음", "no": "틀림", "end": "끝남", "": "확인 전으로", "edit": "고침"}[do], f"{sign}-{i}")
