"""여러 컴퓨터가 함께 쓰는 공통 작업(C-번호)으로 가는 기록. 팀 서버에 켠 프로젝트에서만 돈다.

나가는 것은 에이전트나 사람이 요점으로 적은 글과, 세션의 기록에서 규칙으로 뽑은 업무 요약(auto.py)이다. 대화, 돌린 명령과 그 출력, 파일 본문은 보내지 않는다.
  - work_note 로 적은 것 (켠 뒤에 시작한 작업만. 그 전의 작업은 사람이 `team send T-번호` 로 나갈 글을 보고 정한다)
  - 서버에 닿지 못한 record_save. 도구들은 실패한 저장을 저절로 다시 부르지 않으므로, 훅이 받아 보관함에 둔다
  - 사용자가 '결정: …' 으로 친 글, 확인 명령의 결과, '이 기록은 사용자가 친 글에 글자 그대로 있다' 는 표시
보관함(outbox)의 것은 서버가 받았다고 답할 때까지 지우지 않는다. 보내기 번호(key)가 같으면 서버는 한 번만 저장한다.
서버가 받지 않겠다고 하면(구성원에서 빠졌거나 끝난 작업) 버리지 않고 멈춰 두고, 사용자에게 까닭을 알린다.
"""
from __future__ import annotations

import json
import re
import secrets as _rand
from collections.abc import Callable
from typing import Any

from . import auto, team
from .redact import clip
from .store import Project, Refused, cli_name, now, short_time

SHOWN = 3                              # 세션을 열 때 보여 줄 최근 세션 요약
KINDS = {"progress": "progress", "next": "next", "failed": "tried", "decision": "decision", "blocked": "blocked", "done": "done"}
TEXT, WHY, LINES = 2000, 500, 40       # 서버의 한도 (team-server/team_knowledge/works.py)
_ID = re.compile(r'\\*"id\\*"\s*:\s*\\*"([RD]-\d{1,9})\\*"')
_WORK = re.compile(r'\\*"id\\*"\s*:\s*\\*"C-(\d{1,9})\\*"')
_FENCE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")


def since(prj: Project) -> str:
    """공통 기록을 켠 때. 옛 서버이거나, 이 판으로 다시 켜지 않은 프로젝트면 빈 글이고 아무것도 보내지 않는다."""
    t = team.on(prj)
    return str(t.get("works") or "") if t else ""


def _open(prj: Project, sid: str | None) -> bool:
    """기록을 끈 세션의 것은 나가지 않는다."""
    s = prj.one("SELECT private FROM sessions WHERE id=?", sid) if sid else None
    return not (s and s["private"])


def shared(prj: Project, r: Any) -> bool:
    start = since(prj)
    return bool(start and (r["share"] or r["created"] >= start) and _open(prj, r["session"]) and _open(prj, r["holder"]))


def brief_text(text: str, hide: Callable[[str], str], most: int = TEXT) -> str:
    """붙여 넣은 코드나 출력은 빼고, 가리고, 서버의 한도에 맞춘다."""
    lines = _FENCE.sub("(붙인 글은 보내지 않음)", hide(text)).splitlines()
    return clip("\n".join(lines[:LINES - 1] + (["…"] if len(lines) >= LINES else [])), most)


def _put(prj: Project, path: str, body: dict[str, Any], kind: str, task: int | None = None, sid: str | None = None, note: int | None = None, held: str = "") -> None:
    t = team.on(prj)
    assert t
    prj.add("outbox", t=now(), url=t["url"], path=path, body=json.dumps(body, ensure_ascii=False), kind=kind, task=task, session=sid, note=note, held=int(bool(held)), problem=held or None)


def _call(prj: Project, items: list[dict[str, Any]], app: str, key: str = "", at: str = "", **more: Any) -> dict[str, Any]:
    t = team.on(prj)
    assert t
    return {"key": key or _rand.token_hex(16), "at": at or now(), "app": app, "repo": t["key"], "call": {"project": str(t["name"]), "items": items}, **more}


# ---- 보관함에 넣기
def note(prj: Project, r: Any, nid: int, kind: str, text: str, by: str, tool: str, files: list[str], t: str = "", seen: bool = False) -> None:
    """work_note 하나. 로컬에 적는 것과 한 번에 되거나 함께 물린다."""
    if not (seen or shared(prj, r)):
        return
    hide = team.masker(prj)
    item: dict[str, Any] = {"kind": KINDS[kind], "text": brief_text(text or "마쳤다고 적음", hide), "by": "user" if by == "person" else "ai", "files": [f for f in files if hide(f) == f][:20]}
    if kind == "decision":
        item["topic"] = clip(hide(r["title"]), 80)
    _put(prj, "/api/records", _call(prj, [item], tool or "share-info", at=t, title=clip(hide(r["title"]), 120), goal=brief_text(r["goal"] or "", hide, 1000)), "note", r["id"], r["session"], nid)


def decided(prj: Project, sid: str, tool: str, topic: str, what: str, why: str, t: str = "") -> bool:
    """사용자가 '결정: …' 으로 친 것. 대화 요약이 켜져 있으면 그 길로 가므로 여기서는 보내지 않는다."""
    on = team.on(prj)
    if not on or not since(prj) or on.get("summary", True) or not _open(prj, sid):
        return False
    hide = team.masker(prj)
    item = {"kind": "decision", "text": brief_text(what, hide), "why": clip(" ".join(hide(why).split()), WHY), "topic": clip(" ".join(hide(topic).split()), 80), "by": "user"}
    _put(prj, "/api/records", _call(prj, [item], tool, at=t), "said", sid=sid)
    return True


def missed(prj: Project, sid: str, tool: str, args: dict[str, Any], call: str, t: str = "") -> bool:
    """서버에 닿지 못한 record_save. 그 부르기의 번호를 그대로 써서, 저장은 됐는데 답만 끊긴 것이면 서버가 새로 적지 않는다."""
    items = args.get("items")
    if not since(prj) or not _open(prj, sid) or not isinstance(items, list) or not items or not all(isinstance(i, dict) for i in items) or not isinstance(args.get("project"), str):
        return False
    hide = team.masker(prj)
    clean = [{k: hide(v) if isinstance(v, str) else [hide(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v for k, v in i.items()} for i in items]
    key = call if 8 <= len(call) <= 200 else ""
    if key and prj.one("SELECT 1 FROM outbox WHERE kind='call' AND instr(body, ?)", json.dumps(key)):
        return True                                            # 훅이 두 곳에 있어 두 번 왔다
    _put(prj, "/api/records", {"key": key or _rand.token_hex(16), "at": t or now(), "app": tool, "call": {**{k: v for k, v in args.items() if k in ("project", "work", "release")}, "items": clean}}, "call", sid=sid)
    return True


def prove(prj: Project, tid: int) -> None:
    """확인 명령을 돌린 뒤. 에이전트의 말이 아니라 이 컴퓨터가 본 결과를 공통 작업에 붙인다."""
    from .evidence import gather
    r, t = prj.one("SELECT * FROM tasks WHERE id=?", tid), team.on(prj)
    if not r or not t or not shared(prj, r):
        return
    got = gather(prj, r["session"] or "", tid, team.masker(prj))
    if any(x["result"] != "none" for x in got["items"]):
        _put(prj, "/api/evidence", {"project": t["key"], "key": _rand.token_hex(16), **got}, "proof", tid)


def unsend(prj: Project, nid: int) -> bool:
    """사용자가 거둔 글이 아직 안 나갔으면 보내지 않는다."""
    return prj.db.execute("DELETE FROM outbox WHERE note=?", (nid,)).rowcount > 0


# ---- 보내기 직전과 직후 (team._post 가 부른다)
def ready(prj: Project, r: Any) -> dict[str, Any]:
    """작업의 서버 번호를 채운다. 채운 글을 먼저 적어 두어, 답이 끊겨 다시 보내도 글자가 같다."""
    body: dict[str, Any] = json.loads(r["body"])
    if r["kind"] == "auto" and r["task"] and (linked := prj.one("SELECT common FROM tasks WHERE id=?", r["task"])) and linked["common"]:
        body["work"] = linked["common"]                        # 요약을 넣을 때는 아직 서버에 없던 작업
    if r["kind"] not in ("note", "proof") or body.get("set"):
        body.pop("set", None)
        return body
    task = prj.one("SELECT * FROM tasks WHERE id=?", r["task"])
    cid = task["common"] if task else None
    if r["kind"] == "proof":
        if not cid:
            raise Refused("이 작업이 아직 서버에 없어 확인 결과를 붙일 곳이 없습니다.")
        body["work"] = cid
    elif cid:
        body["call"]["work"] = f"C-{cid}"
        body.pop("title", None)
        body.pop("goal", None)
        left, item = json.loads(task["common_open"] or "{}"), body["call"]["items"][0]      # type: ignore[index]
        if item["kind"] == "next" and left.get("next"):        # 로컬에서는 마지막에 적은 남은 일 하나만 지금 것이다
            item["replaces"] = left["next"]
        elif item["kind"] in ("progress", "done") and (ends := [left[k] for k in (("next", "blocked") if item["kind"] == "done" else ("blocked",)) if left.get(k)]):
            item["closes"] = ends
    prj.db.execute("UPDATE outbox SET body=? WHERE id=?", (json.dumps({**body, "set": True}, ensure_ascii=False), r["id"]))
    return body


def again(prj: Project, r: Any, body: dict[str, Any]) -> dict[str, Any] | None:
    """그새 다른 사람이 앞의 기록을 바꿨으면, 덮지 않고 새 기록으로 더한다."""
    if r["kind"] != "note" or not any(k in i for i in body["call"]["items"] for k in ("replaces", "closes")):
        return None
    for i in body["call"]["items"]:
        i.pop("replaces", None)
        i.pop("closes", None)
    prj.db.execute("UPDATE outbox SET body=? WHERE id=?", (json.dumps({**body, "set": True}, ensure_ascii=False), r["id"]))
    return body


def arrived(prj: Project, r: Any, body: dict[str, Any], got: dict[str, Any]) -> None:
    """서버가 받았다. 다음 기록이 이어질 번호를 적어 둔다."""
    ids = [str(x.get("id")) for x in got.get("saved") or [] if isinstance(x, dict)]
    if r["kind"] == "note":
        m, task = re.fullmatch(r"C-(\d{1,9})", str(got.get("work"))), prj.one("SELECT * FROM tasks WHERE id=?", r["task"])
        if m and task and task["common"] in (None, int(m[1])):
            left, item = json.loads(task["common_open"] or "{}"), body["call"]["items"][0]
            left = {k: v for k, v in left.items() if v not in item.get("closes", [])}
            if item["kind"] in ("next", "blocked") and ids:
                left[item["kind"]] = ids[0]
            prj.db.execute("UPDATE tasks SET common=?, common_open=? WHERE id=?", (int(m[1]), json.dumps(left), r["task"]))
    if r["kind"] == "auto" and got.get("record"):
        prj.log("stored", {"record": got["record"], "session": r["session"]})
    if r["kind"] in ("said", "call"):
        match(prj, str(r["session"] or ""), body["call"]["items"], ids)


# ---- 사용자가 친 글과 맞춰 보기
def typed(prj: Project, sid: str) -> list[str]:
    out = []
    for e in prj.all("SELECT kind, data FROM events WHERE session=? AND kind IN ('prompt','decided','ask') ORDER BY n", sid):
        d = json.loads(e["data"])
        if e["kind"] == "prompt" and d.get("by") != "program":
            out.append(str(d.get("text") or ""))
        elif e["kind"] == "decided":
            out += [str(d.get("what") or ""), str(d.get("why") or "")]
        elif e["kind"] == "ask":
            out += [str(q.get("a") or "") for q in d.get("asked") or [] if q.get("by") == "own"]
    return out


def literally(part: str, words: list[str]) -> bool:
    """part 가 사용자가 친 글에 문장째 그대로 있나. '…하자고 한 적 없다' 의 '…하자' 나, 물어본 말은 치지 않는다."""
    flat = lambda s: re.sub(r"[ \t]+", " ", s).strip()  # noqa: E731
    want = flat(" ".join(part.split())).rstrip(" .!")
    if len(want) < 4 or "[가림" in want or want.endswith("?"):
        return False
    pat = re.compile(r"(?:^|[.!?\n,;:]|(?:이유|까닭)[는은]?|왜냐하면)\s*" + r"\s+".join(map(re.escape, want.split())) + r"\s*(?:$|[.!\n,;])", re.I)
    return any(pat.search(flat(x)) for x in words)


def match(prj: Project, sid: str, items: list[Any], ids: list[str]) -> None:
    """'사용자가 말했다' 고 적은 기록 가운데 친 글에 그대로 있는 것만 알린다. 문장은 보내지 않는다."""
    t = team.on(prj)
    if not t or len(ids) != len(items) or not since(prj) or not _open(prj, sid):
        return
    words = typed(prj, sid)
    rows = []
    for i, x in zip(items, ids):
        if isinstance(i, dict) and i.get("by") == "user":
            what, why = literally(str(i.get("text") or ""), words), literally(str(i.get("why") or ""), words)
            if what or why:
                rows.append({"id": x, "what": what, "why": why})
    if rows:
        _put(prj, "/api/said", {"project": t["key"], "ids": rows}, "match", sid=sid)


# ---- 훅에서
def after(prj: Project, sid: str, tool: str, task: int | None, e: dict[str, Any], t: str) -> tuple[str, bool]:
    """팀 서버의 도구를 부른 뒤. (에이전트에게 할 말, 지금 보낼 것이 있나)."""
    use, args, text = e.get("common"), e.get("args") or {}, e.get("answer") or ""
    if not use or not since(prj):
        return "", False
    if use == "work_open":
        if e["ok"] is not False and (m := _WORK.search(text)):
            prj.log("common", {"work": int(m[1])}, session=sid, task=task, t=t)
            if task:
                link(prj, sid, task)
        return "", False
    if e["ok"] is False:
        if e.get("stopped") or re.search(r'\\*"error\\*"\s*:', text):       # 사용자가 멈췄거나, 서버가 까닭을 대고 받지 않았다
            return "", False
        if missed(prj, sid, tool, args, str(e.get("call") or ""), t):
            return "팀 서버에 닿지 못한 기록을 이 컴퓨터에 두었습니다. 연결되면 한 번만 저장됩니다. 아직 서버에 없으니 다른 AI 는 보지 못합니다. 다시 부르지 않아도 되고, 사용자에게 이 사실을 알리세요.", True
        return "", False
    ids = _ID.findall(text)
    if ids:
        prj.log("recorded", {"ids": ids}, session=sid, task=task, t=t)
        if isinstance(args.get("items"), list):
            match(prj, sid, args["items"], ids)
    return "", team.queued(prj)


def link(prj: Project, sid: str, tid: int) -> None:
    """이 세션이 연 공통 작업과 로컬 작업을 잇는다. 같은 일이 서버에 둘로 생기지 않게."""
    e = prj.one("SELECT data FROM events WHERE session=? AND kind='common' ORDER BY n DESC LIMIT 1", sid) if since(prj) else None
    if e:
        prj.db.execute("UPDATE tasks SET common=? WHERE id=? AND common IS NULL", (json.loads(e["data"])["work"], tid))


# ---- 보여 주기
def at_start(prj: Project, room: int = 1800) -> str:
    """세션을 열 때. 다른 컴퓨터의 AI 가 남긴 것을 확정된 것과 섞지 않고 준다."""
    r = prj.one("SELECT data FROM team WHERE id='brief'")
    if not r or not since(prj):
        return ""
    d = json.loads(r["data"])
    notes, out = d.get("notes") or {}, []
    for w in (d.get("works") or [])[:5]:
        out.append(f"- {w['id']} {clip(w['title'], 120)} ({w['state']})" + (f". 지금 맡은 쪽: {clip(w['working_now'], 100)}" if w.get("working_now") else ""))
    for x in ((d.get("checked") or {}).get("results") or [])[:2]:
        out.append(f"- [프로그램이 확인함] {x['work']}: {clip(x['result'], 200)} ({short_time(x['at'])})")
    for n in (notes.get("remaining") or [])[:6]:
        out.append(f"- [확인 전] {n['id']} {n['kind']}{' ' + n['work'] if n.get('work') else ''}: {clip(' '.join(n['text'].split()), 240)} ({n['who_said']}, {n['by']} · {n['ai']}, {short_time(n['at'])}, 근거 {clip(n['basis'], 80)})")
    while out and sum(map(len, out)) > room:
        out.pop()
    t, past, left = team.on(prj) or {}, [], 1800
    for x in sessions(prj)[:SHOWN]:
        s = clip(session_line(x), 600)
        if left < len(s):
            break
        left -= len(s)
        past.append(s)
    tail = "\n최근 세션에서 저절로 뽑은 요약 (에이전트의 말이라 틀릴 수 있음)\n" + "\n".join(past) + "\n" if past else ""
    return (f"\n## 여러 컴퓨터가 함께 쓰는 작업 기록 [팀 서버 {t.get('id', '')} {t.get('name', '')}]\n{team.HEAD} 이어서 하려면 팀 서버의 도구 work_open 으로 맡으세요. "
            f"{'세션이 끝나면 표지가 붙은 줄과 커밋, 확인 결과만 저절로 모입니다. ' if auto.since(prj) else ''}적지 않은 내용은 서버에 저절로 모이지 않습니다. 끝내거나 멈추거나 넘기기 전에 정한 것과 이유, 안 된 것, 확인 결과, 남은 일을 적으세요.\n" + "\n".join(out or ["- 아직 적힌 것이 없음"]) + "\n" + tail)


def sessions(prj: Project) -> list[dict[str, Any]]:
    """팀 서버에서 받아 둔 최근 세션 요약."""
    r = prj.one("SELECT data FROM team WHERE id='brief'") if since(prj) else None
    return [x for x in (json.loads(r["data"]).get("notes") or {}).get("recent_sessions") or [] if isinstance(x, dict) and x.get("id")] if r else []


def mine(prj: Project) -> dict[str, str]:
    """서버의 세션 요약 번호가 이 컴퓨터의 어느 세션인지."""
    return {f"S-{d['record']}": d["session"] for e in prj.all("SELECT data FROM events WHERE kind='stored' ORDER BY n DESC LIMIT 100") for d in (json.loads(e["data"]),)}


def session_line(x: dict[str, Any]) -> str:
    part = lambda name, k: f". {name}: " + "; ".join(clip(str(v), 180) for v in x[k][:3]) if x.get(k) else ""  # noqa: E731
    return (f"- [{x.get('state') or '확인 전'}] {x['id']} {clip(str(x.get('title') or ''), 160)}" + part("정한 것", "decisions") + part("막힘", "blocked") + part("안 된 것", "did_not_work") + part("남은 일", "remaining") + part("커밋", "commits")
            + part("확인", "checks") + f" ({x.get('by')} · {x.get('ai')}, {short_time(x.get('at'))}, 세션에서 저절로 뽑음{', 나만 보임' if x.get('scope') else ''})")


def status(prj: Project) -> list[tuple[bool, str]]:
    t = team.on(prj)
    if not t:
        return []
    out = []
    if not since(prj):
        if t.get("id"):
            out.append((False, "공통 작업 기록은 아직 켜지지 않음. 전에 켜 둔 프로젝트라 저절로 보내지 않음. 켜려면 `share-info team on` 을 한 번 더 실행"))
    else:
        out.append((True, "공통 작업 기록 켜짐. 에이전트가 적은 요점이 감"))
        if auto.since(prj):
            out.append((True, "업무 자동 요약: 켜짐. 세션이 끝나거나 커밋한 뒤 답이 끝나면 요약이 저절로 감. 처음에는 나만 봄"))
        elif not t.get("summary", True):
            out.append((True, "업무 자동 요약: 꺼짐. 에이전트가 적지 않은 것은 저절로 모이지 않음. 켜려면 `share-info team on` 을 한 번 더 실행 (서버도 새 판이어야 함)"))
    for kinds, word in (("kind<>'evidence'", "기록"), ("kind='evidence'", "확인 결과")):
        n = prj.one(f"SELECT count(*) AS n, max(problem) AS problem FROM outbox WHERE held=0 AND {kinds}")
        if n and n["n"]:
            out.append((not n["problem"], f"보낼 차례를 기다리는 {word} {n['n']}개" + (f": {n['problem']} (저절로 다시 보냄)" if n["problem"] else "")))
    held = prj.one("SELECT count(*) AS n, max(problem) AS problem FROM outbox WHERE held=1")
    if held and held["n"]:
        out.append((False, f"서버가 받지 않아 멈춰 둔 기록 {held['n']}개: {held['problem']} (다시 보내기: share-info sync, 보기: share-info team preview, 버리기: share-info team clear)"))
    return out


def waiting_text(prj: Project) -> str:
    out = []
    for r in prj.all("SELECT * FROM outbox ORDER BY id"):
        b = json.loads(r["body"])
        b.pop("set", None)
        out.append(f"[{'멈춤' if r['held'] else '기다림'}] {short_time(r['t'])} → {r['path']}" + (f" ({r['problem']})" if r["problem"] else "") + "\n" + json.dumps(b, ensure_ascii=False, indent=1))
    return "\n".join(out)


def outgoing(prj: Project, tid: int) -> tuple[str, list[Any]]:
    """켜기 전부터 있던 작업에서 나갈 글. 사람이 보고 정한다."""
    if not since(prj):
        raise Refused("이 프로젝트의 공통 작업 기록이 켜져 있지 않습니다. `share-info team on` 을 먼저 실행하세요.")
    r = prj.one("SELECT * FROM tasks WHERE id=?", tid)
    if not r:
        raise Refused(f"T-{tid} 이라는 작업이 이 프로젝트에 없습니다.")
    if shared(prj, r):
        raise Refused(f"T-{tid} 의 기록은 이미 저절로 나가고 있습니다. `{cli_name()} team status` 로 보세요.")
    if r["closed"] or r["dropped"]:
        raise Refused(f"T-{tid} 는 끝난 작업입니다. 넘길 것이 있으면 `share-info handover T-{tid} --share` 를 쓰세요.")
    hide = team.masker(prj)
    notes = [n for n in prj.all("SELECT * FROM live_notes WHERE task=? AND kind<>'done' ORDER BY id", tid) if _open(prj, n["session"])]
    text = [f"제목: {hide(r['title'])}", f"목표: {hide(r['goal'] or '') or '(없음)'}"] + [f"- {n['kind']} ({short_time(n['t'])}): {brief_text(n['text'], hide)}" for n in notes]
    return "\n".join(text), notes


def send(prj: Project, tid: int, notes: list[Any]) -> str:
    with prj.tx() as db:
        db.execute("UPDATE tasks SET share=1 WHERE id=?", (tid,))
        r = prj.one("SELECT * FROM tasks WHERE id=?", tid)
        for n in notes:
            note(prj, r, n["id"], n["kind"], n["text"], n["by"], n["tool"], list(json.loads(n["files"])), n["t"], seen=True)
    return f"T-{tid} 의 기록 {len(notes)}개를 보냅니다. 앞으로 이 작업에 적는 것도 저절로 나갑니다."


def clear(prj: Project) -> int:
    return prj.db.execute("DELETE FROM outbox").rowcount

