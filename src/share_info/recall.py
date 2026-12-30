"""남은 채팅 이력에서 '어떻게 정했었나' 를 찾고, 새 요청에 이어질 이력을 골라 준다. 이 컴퓨터 안에서만 돈다.

채팅은 '사용자가 친 글 하나와 그에 이어진 답' 을 한 대목으로 나눈다. 무엇에 답한 말인지 알 수 있게 바로 앞의 AI 답도 붙인다.
사람의 말, 에이전트의 말, 프로그램이 본 것을 섞지 않고 줄마다 표시한다. 원래 문장은 어디로도 보내지 않는다.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

from . import auto, common, knowledge, team
from .events import copilot_answers
from .redact import clip
from .store import Project, Refused, cli_name, short_time
from .work import tool_ko

NEAR = 0.5
# 사용자의 글에서 무엇을 정하는 말. 찾은 대목을 앞에 두는 데만 쓰고, 결정이라고 단정하지 않는다
_CHOSE = re.compile(r"하자|합시다|(?:으로|로)\s*(?:해|하고|가자|갑시다|정하|바꾸|바꿔)|쓰자|쓰지\s*말|말고|대신|정했|결정|채택|골랐|고르자|선택|유지하|빼자|넣자|두자|\b(?:let'?s|go with|instead|decided?|we(?:'ll| will) use|don'?t use)\b", re.I)
_YES = re.compile(r"\s*(?:응|어|네|넵|예|그래|좋|맞|오케이|그걸|그렇게|ㅇㅇ|ㅇㅋ|\d+번|ok|okay|yes|sure|yep)", re.I)
_STOP = set("그리고 그러면 이것 저것 그것 이거 저거 그거 지금 다시 먼저 해줘 해주세요 주세요 부탁 확인 수정 추가 작업 코드 파일 기능 문제 부분 내용 관련 대해 어떻게 무엇 있는 없는 하는 해서 하고 같은 이번 계속 진행 전에 우리 the and for with this that from into please can you make add fix use run test file code what how".split())


# ---- 채팅을 대목으로
def _turns(prj: Project, s: Any) -> list[dict[str, Any]]:
    late = copilot_answers(s["transcript"]) if s["tool"].startswith("copilot") and s["transcript"] else []
    out: list[dict[str, Any]] = []
    turn: dict[str, Any] = {}

    def new(t: str, mine: str, kind: str) -> dict[str, Any]:
        before = next((x["answer"] for x in reversed(out) if x["answer"]), "")
        out.append({"t": t, "s": s, "mine": mine, "kind": kind, "before": before, "answer": "", "asked": [], "commits": [], "files": {}, "typed": None})
        return out[-1]
    for e in prj.all("SELECT * FROM events WHERE session=? ORDER BY n", s["id"]):
        d, k = json.loads(e["data"]), e["kind"]
        if k == "prompt":
            turn = new(e["t"], d.get("text") or "", "program" if d.get("by") == "program" else "person")
        elif k == "decided":
            turn = new(e["t"], f"결정: {d['topic']} = {d['what']}" + (f" 이유: {d['why']}" if d.get("why") else ""), "person")
            turn["typed"] = d
        elif k in ("stop", "ask", "made", "edit"):
            turn = turn or new(e["t"], "", "none")
            if k == "stop" and not d.get("error"):
                turn["answer"] = "\n".join(filter(None, (turn["answer"], d.get("text") or "")))
            elif k == "ask":
                turn["asked"] += d.get("asked") or []
            elif k == "made":
                turn["commits"] += d["commits"]
            elif k == "edit" and d.get("ok") is not False:
                turn["files"].update(dict.fromkeys(d.get("files") or []))
    for i, x in enumerate(out):                                    # Copilot 의 답은 대화 파일에만 있다
        if late and not x["answer"]:
            until = out[i + 1]["t"] if i + 1 < len(out) else "~"
            x["answer"] = "\n".join(text for t, text in late if x["t"] <= t < until)
            if i + 1 < len(out):
                out[i + 1]["before"] = x["answer"] or x["before"]
    return out


def _made(x: dict[str, Any]) -> list[dict[str, str]]:
    return auto.extract(x["answer"])["decision"]


def _chosen(x: dict[str, Any]) -> bool:
    return bool(x["typed"] or _made(x) or any(q.get("by") in ("pick", "own") for q in x["asked"]) or x["kind"] == "person" and _CHOSE.search(x["mine"]))


def _score(x: dict[str, Any], words: list[str]) -> float:
    asked = " ".join(f"{q['q']} {q.get('a') or ''} {' '.join(q.get('options') or [])}" for q in x["asked"])
    own = f"{x['mine']} {asked} {' '.join(c['title'] for c in x['commits'])} {' '.join(x['files'])} " + " ".join(f"{d['text']} {d['why']}" for d in _made(x))
    # 앞의 AI 답은 사용자가 그것을 두고 짧게 답하거나 골랐을 때만 이 대목의 것으로 본다
    near = x["before"] if _YES.match(x["mine"]) or len(x["mine"]) < 80 and _CHOSE.search(x["mine"]) else ""
    return max(knowledge.match(words, own), knowledge.match(words, f"{own} {near}") * 0.9, knowledge.match(words, f"{own} {x['answer']}") * 0.8)


def _show(n: int, x: dict[str, Any], full: bool) -> str:
    s, long = x["s"], 4000 if full else 400
    say = lambda text, most: " ".join(clip(text, most).split()) if not full else clip(text, most).replace("\n", "\n    ")  # noqa: E731
    out = [f"[{n}] {short_time(x['t'])} {tool_ko(s['tool'])} · 세션 {s['id'].split(':', 1)[-1][:8]}" + (f" · T-{s['task']}" if s["task"] else "")]
    if x["before"] and (full or len(x["mine"]) < 80 or _CHOSE.search(x["mine"])):
        out.append(f"  앞서 한 말 [에이전트]: {say(x['before'], long)}")
    if x["mine"]:
        out.append(f"  {'사용자가 친 글 [사람]' if x['kind'] == 'person' else '프로그램이나 에이전트가 넣은 글'}: {say(x['mine'], long)}")
    for q in x["asked"]:
        who = {"pick": "보기에서 고름 [사람]", "own": "직접 적음 [사람]"}.get(str(q.get("by")), "누가 답했는지 모름")
        out.append(f"  물음 [에이전트]: {say(q['q'], 300)}" + (f" (보기: {say(' / '.join(q['options']), 400)})" if q.get("options") else "") + f"\n  답: {say(q.get('a') or '(없음)', 400)} ({who})")
    made = _made(x)
    for d in made:
        out.append(f"  정한 것 [에이전트가 적음]: {say(d['text'], 400)}. 이유: {say(d['why'], 400) or '적혀 있지 않음'}")
    if x["answer"] and (full or not made):
        out.append(f"  답 [에이전트]: {say(x['answer'], long)}")
    if x["commits"]:
        out.append("  커밋 [코드]: " + "; ".join(f"{c['id'][:9]} {c['title']}" for c in x["commits"]))
    if x["files"]:
        out.append(f"  고친 파일 [코드]: {', '.join(list(x['files'])[:6])}")
    return "\n".join(out)


def why(prj: Project, query: str, most: int = 8, full: bool = False, every: bool = False) -> str:
    """이 프로젝트의 채팅 이력에서 정한 대목을 오래된 것부터."""
    query = query.strip()
    m = re.fullmatch(r"[dD]-?(\d+)", query)
    when: set[str] = set()
    head: list[str] = []
    if m:
        q = prj.all("SELECT * FROM quotes WHERE decision=? ORDER BY t", f"D-{m[1]}")
        d = next((json.loads(r["data"]) for r in prj.all("SELECT data FROM team WHERE id=?", f"D-{m[1]}")), None)
        if not d and not q:
            raise Refused(f"D-{m[1]} 를 이 컴퓨터에 받아 둔 것에서 찾지 못했습니다. `{cli_name()} sync` 로 새로 받거나, 낱말로 찾으세요.")
        when = {r["t"] for r in q}
        if d:
            head = ["지금의 결정 [팀 서버]", team.line(d)]
            query = re.sub(r"\[[^\]]*\]", " ", f"{d['topic']} {d['decision']}")
    words = list(dict.fromkeys(w for w in knowledge.WORD.findall(knowledge.flat(query)) if len(w) > 1 or w.isdigit()))
    if m:
        words = [w for w in words if w not in _STOP][:8]
    if not words and not when:
        raise Refused("찾을 낱말을 두 글자 넘게 적어 주세요. 예: why 저장 방식")
    found: list[tuple[bool, float, dict[str, Any]]] = []
    for s in prj.all("SELECT * FROM sessions WHERE private=0 ORDER BY last"):
        for x in _turns(prj, s):
            hit = 2.0 if x["t"] in when else _score(x, words) if words else 0
            if hit >= NEAR:
                found.append((_chosen(x), hit, x))
    if any(hit >= 0.8 for _, hit, _ in found):
        found = [f for f in found if f[1] >= 0.6]                  # 낱말이 다 맞는 대목이 있으면 일부만 맞는 것은 뺀다
    best = sorted(found, key=lambda f: (f[0], f[1], f[2]["t"]), reverse=True)
    if any(f[0] for f in best) and not every:
        best = [f for f in best if f[0]]                           # 정한 대목이 있으면 그것만. 나머지는 수만 알린다
    shown = sorted((x for _, _, x in best[:most]), key=lambda x: x["t"])
    notes = []
    for r in prj.all("SELECT n.*, k.title FROM live_notes n JOIN tasks k ON k.id=n.task WHERE n.kind IN ('decision','failed') ORDER BY n.id"):
        if words and knowledge.match(words, f"{r['title']} {r['text']}") >= NEAR:
            notes.append("- " + knowledge.note_line(prj, r, title=r["title"]))
    for r in prj.all("SELECT * FROM knowledge WHERE state IN ('confirmed','retired') ORDER BY id"):
        if words and knowledge.match(words, f"{r['topic']} {r['text']}") >= NEAR:
            notes.append(f"- {short_time(r['t'])} {knowledge.line(prj, r)}" + (f" (그 뒤 {short_time(r['decided'])} 에 다른 것으로 바뀜)" if r["state"] == "retired" else ""))
    if not m and team.on(prj):
        head = [x for x in (team.line(d) for d in team.known(prj) if knowledge.match(words, f"{d['topic']} {d['decision']} {d['why']}") >= 0.6)][:5]
        head = ["지금 남아 있는 결정 [팀 서버]", *head] if head else []
    days = int(prj.config()["retention_days"])
    kept = f"채팅 이력은 이 컴퓨터에 {days}일 동안만 남습니다." if days > 0 else "채팅 이력은 이 컴퓨터에만 있습니다."
    if not shown and not notes and not head:
        return f"찾지 못했습니다. 낱말을 줄이거나 바꿔 보세요. {kept}"
    out = head + (["", "이 컴퓨터에 적어 둔 것"] + notes[-10:] if notes else [])
    if shown:
        out += ["", "채팅에서 정한 대목 (오래된 것부터)" if _chosen(shown[0]) else "정한 말은 찾지 못했고, 이 낱말이 나온 대목입니다 (오래된 것부터)"] + [_show(i, x, full) for i, x in enumerate(shown, 1)]
    elif head or notes:
        out += ["", "이 낱말이 나온 채팅은 이 컴퓨터에 남아 있지 않습니다. 다른 컴퓨터에서 정했거나 보관 기간이 지났을 수 있습니다."]
    if len(found) > len(shown):
        out.append(f"\n그 밖에 이 낱말이 나온 대목 {len(found) - len(shown)}개." + (" 더 보려면 `--all`, 줄이지 않고 보려면 `--full`." if not every else ""))
    return "\n".join([*out, "", kept]).strip()


# ---- 새 요청에 이어 주기
def related(prj: Project, sid: str, text: str, most: int = 4, room: int = 2000) -> str:
    """사용자의 요청과 이어질 이력. 낱말 둘 넘게 겹치거나, 드문 낱말(파일 이름 따위)이 겹칠 때만. 한 세션에서 같은 것은 한 번만."""
    want = {w for w in knowledge.WORD.findall(knowledge.flat(text[:3000])) if len(w) > 1 and w not in _STOP and not w.isdigit()}
    if not want:
        return ""
    told = [json.loads(e["data"])["ids"] for e in prj.all("SELECT data FROM events WHERE session=? AND kind='recalled'", sid)]
    if len(told) >= 3:
        return ""
    seen = {x for ids in told for x in ids} | team.shown(prj, sid)
    pool: list[tuple[str, str, str]] = []                          # (번호, 견줄 글, 보여 줄 줄)
    for d in team.received(prj):
        pool.append((d["id"], json.dumps(d, ensure_ascii=False), team.line(d) + " [팀 서버]"))
    here = set()
    for x in common.sessions(prj):
        here.add(common.mine(prj).get(x["id"]))
        pool.append((x["id"], json.dumps({k: v for k, v in x.items() if k not in ("how", "state", "by", "ai", "kind")}, ensure_ascii=False), common.session_line(x)))
    for s in prj.all("SELECT * FROM sessions WHERE private=0 AND id<>? ORDER BY last DESC LIMIT 30", sid):
        if s["id"] not in here and (d := auto.draft(prj, s, 0)):
            line = auto.line(s, d)
            pool.append((f"세션 {s['id'].split(':', 1)[-1][:8]}", line + " " + " ".join(d["files"]), f"- 세션 {s['id'].split(':', 1)[-1][:8]} ({tool_ko(s['tool'])}, {short_time(s['last'])}, 이 컴퓨터의 기록): {line}"))
    for r in prj.all("SELECT n.*, k.title FROM live_notes n JOIN tasks k ON k.id=n.task WHERE (n.session IS NULL OR n.session<>?) ORDER BY n.id DESC LIMIT 300", sid):
        pool.append((f"N-{r['id']}", f"{r['title']} {r['text']} {r['files']}", "- " + knowledge.note_line(prj, r, title=r["title"])))
    for r in prj.all("SELECT * FROM knowledge WHERE state='proposed'"):       # 확정된 것은 세션을 열 때 이미 다 준다
        pool.append((f"K-{r['id']}", f"{r['topic']} {r['text']}", "- " + knowledge.line(prj, r)))
    hits = {i: {w for w in want if knowledge.match([w], body) >= 0.9} for i, (_, body, _) in enumerate(pool)}
    often = Counter(w for h in hits.values() for w in h)
    rare = lambda w: often[w] <= max(3, len(pool) // 5)  # noqa: E731
    score = {i: sum(1.0 if rare(w) else 0.4 for w in h) + (1 if any(len(w) >= 6 and w.isascii() and rare(w) for w in h) else 0) for i, h in hits.items()}
    out, ids = [], []
    for i in sorted(score, key=lambda i: (-score[i], i)):
        key, _, line = pool[i]
        if score[i] < 1.8 or len(ids) == most:
            break
        line = clip(line, 700)
        if key in seen or len(line) > room:
            continue
        room -= len(line)
        out.append(line)
        ids.append(key)
    if not ids:
        return ""
    prj.log("recalled", {"ids": ids}, session=sid)
    return (f"이 요청과 이어질 수 있는 전의 기록입니다 (이 프로젝트의 것만, 낱말이 겹치는 것을 고름). {team.HEAD} 사람이 확정했다고 적히지 않은 것은 확인 전이니 사실로 쓰지 마세요.\n"
            + "\n".join(out) + f"\n어떻게 정했었는지 채팅에서 찾기: `{cli_name()} why 낱말`")
