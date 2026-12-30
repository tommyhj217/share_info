"""업무 이력: 세션 요약 · 기록 · 결정 · 안 된 시도 · 돌린 확인을 시간순 한 줄로. 읽기만 한다.

- 여러 표를 여기 한 곳에서 모은다. 어느 화면에서든 같은 것이 같은 꼴로 보이고, 작업에 잇지 않은 기록도 빠지지 않는다.
- 권한은 저마다의 표를 읽는 조건(decisions._seen, decisions.seen_record, works._seen, access.can)을 그대로 쓴다. 볼 수 없는 것은 건수에도 들어가지 않는다.
- 세션 요약에서 나온 결정은 그 요약 안에 함께 보인다. 종류를 '결정' 으로 고르면 따로 나온다.
(한 읽기 모델에 종류별 줄을 모아 거르는 구성은 AtriMem 의 활동 화면을 참고했다. 코드는 새로 썼다.)
"""
from __future__ import annotations

from typing import Any

from . import access, decisions, works
from .knowledge import _forms
from .store import Actor, Store, name_key

KINDS = {"session": "세션 요약", "note": "기록", "decision": "결정", "tried": "안 된 것", "proof": "돌린 확인"}
MOST = 5000                                                    # 종류마다 최근 것부터 이만큼까지 읽는다
RESULT = {"pass": "통과", "fail": "실패", "unknown": "결과 모름"}


def _session(r: dict[str, Any]) -> dict[str, Any]:
    body = [r["goal"], *r["done"], *r["failed"], *r["remaining"], *r["blocked"], *r["files"], *(c["id"] + " " + c["title"] for c in r["commits"]), *(c["name"] for c in r["checks"]),
            *(" ".join([d["what"], d["why"], d["topic"]]) for d in (*r["decisions"], *r["tried"]))]
    return {"kind": "session", "at": r["ended"], "href": f"/s/{r['id']}", "project": r["project"], "pid": r["pid"], "by": r["author"], "body": body, "blocked": bool(r["blocked"]), "next": bool(r["remaining"]), "x": r}


def rows(store: Store, who: Actor, space: int = 0, kind: str = "", most: int = MOST) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with store.read() as db:
        shown = set()
        if kind in ("", "session"):
            got = decisions.records(store, who, None, most, space=space)
            shown = {r["id"] for r in got}
            out += [_session(r) for r in got if not r["gone"]]
        if kind in ("", "note"):
            for r in db.execute(works._NOTE + f"WHERE {works._seen(who, 'n')} AND (?=0 OR n.space=?) ORDER BY n.at DESC, n.id DESC LIMIT ?", (space, space, most)):
                x = works.note_view(r, who)
                out.append({"kind": "note", "at": r["at"], "href": f"/n/{r['id']}", "project": r["project"], "pid": r["space"], "by": r["author"], "body": [r["text"], r["why"], r["basis"], *x.get("files", [])],
                            "blocked": r["kind"] == "blocked" and not x["old"], "next": r["kind"] == "next" and not x["old"], "x": x})
        for k in ("decision", "tried"):
            if kind not in ("", k):
                continue
            for r in db.execute(decisions._rows(who) + f"WHERE {decisions._seen(who)} AND d.kind=? AND (?=0 OR d.space=?) ORDER BY d.decided DESC, d.id DESC LIMIT ?", (k, space, space, most)):
                if not kind and r["record"] in shown:
                    continue
                v = decisions._view(r, who.member)
                out.append({"kind": k, "at": r["decided"], "href": f"/d/{r['id']}", "project": r["project"], "pid": r["space"], "by": r["author"],
                            "body": [v["topic"], v["what"], v["why"], v["basis"], *v["files"], *(a["what"] + " " + a["why"] for a in v["alternatives"])], "blocked": False, "next": False, "x": v})
        if kind in ("", "proof"):
            for p in works._proofs(db, who, "(?=0 OR p.space=?)", space, space, limit=most):
                out.append({"kind": "proof", "at": p["at"], "href": f"/c/{p['work'][2:]}", "project": p["project"], "pid": p["pid"], "by": p["by"], "body": [p["result"], *p["checks"], p["commit"]], "blocked": False, "next": False, "x": p})
    return sorted(out, key=lambda x: (x["at"], x["href"]), reverse=True)


def find(store: Store, who: Actor, q: str = "", project: str = "", kind: str = "", only: str = "", mine: bool = False, limit: int = 30, offset: int = 0) -> dict[str, Any]:
    """낱말이 모두 든 것을 먼저, 하나도 없으면 절반 넘게 든 것. 프로젝트는 이름이나 P-번호이고, 볼 수 없는 이름이면 없는 이름과 같이 빈 목록이다."""
    space = 0
    if project.strip():
        with store.read() as db:
            s = access.find(db, who, project)
        if not s:
            return {"total": 0, "items": [], "note": ""}
        space = s["id"]
    offset = max(0, offset)
    plain = not (q.strip() or mine or only)
    got = rows(store, who, space, kind if kind in KINDS else "", offset + limit + 1 if plain else MOST)
    if mine:
        with store.read() as db:
            me = db.execute("SELECT name FROM members WHERE id=?", (who.member,)).fetchone()["name"]
        got = [x for x in got if x["by"] == me]
    if only in ("blocked", "next"):
        got = [x for x in got if x[only]]
    note, words = "", list(dict.fromkeys(w for w in map(name_key, q.split()) if w))[:12]
    if words:
        full, part = [], []
        for x in got:
            body = name_key(" ".join([x["project"], x["by"], *x["body"]]))
            n = sum(any(f in body for f in _forms(w)) for w in words)
            (full if n == len(words) else part if n * 2 >= len(words) else []).append(x)
        got, note = full or part, "" if full or not part else "낱말이 모두 든 것은 없어 일부만 맞는 것입니다."
    return {"total": len(got), "items": got[offset:offset + limit], "note": note, **({"next": offset + limit} if offset + limit < len(got) else {})}


def loose(store: Store, who: Actor, space: int) -> list[dict[str, Any]]:
    """공통 작업에 잇지 않고 적은 기록. work 를 빼고 적어도 저장은 되므로 여기서 보인다."""
    with store.read() as db:
        return [works.note_view(r, who) for r in works._notes(db, who, "n.space=? AND n.work IS NULL", space, limit=200)]


def brief(store: Store, who: Actor, space: int, most: int = 5) -> list[dict[str, Any]]:
    """다음 세션에 이어 줄 최근 세션 요약. 틀렸다고 한 것은 뺀다."""
    out = []
    for r in decisions.records(store, who, None, most * 4, space=space):
        if r["gone"] or r["check"] == "rejected" or not (r["goal"] or r["done"] or r["remaining"] or r["blocked"] or r["commits"]):
            continue
        x: dict[str, Any] = {"id": f"S-{r['id']}", "kind": "세션 요약", "title": r["goal"], "state": r["state"], "how": r["how"], "by": r["author"], "ai": r["app"] or r["tool"], "at": r["ended"]}
        for k, v in (("did", r["done"]), ("remaining", r["remaining"]), ("blocked", r["blocked"]), ("did_not_work", r["failed"]), ("commits", [f"{c['id'][:9]} {c['title']}".strip() for c in r["commits"]]),
                     ("checks", [f"{c['name']}: {RESULT[c['result']]}" for c in r["checks"]]), ("files", r["files"][:8])):
            if v:
                x[k] = v[:5] if k != "files" else v
        if made := [f"D-{d['did']} [{d['what_by']}] {d['what']}" + (f" / 이유 [{d['why_by']}] {d['why']}" if d["why"] else "") for d in r["decisions"] if d["state"] != "틀림"]:
            x["decisions"] = made[:5]
        if r["work"]:
            x["work"] = f"C-{r['work']}"
        if not r["shared"]:
            x["scope"] = "나만 보임. 다른 곳에 옮겨 적지 마세요"
        out.append(x)
        if len(out) == most:
            break
    return out
