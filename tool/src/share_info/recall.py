"""남은 채팅 이력에서 '어떻게 정했었나' 를 찾고, 새 요청에 이어질 이력을 골라 준다. 이 컴퓨터 안에서만 돈다.

채팅은 '사용자가 친 글 하나와 그에 이어진 답' 을 한 대목으로 나눈다. 무엇에 답한 말인지 알 수 있게 바로 앞의 AI 답도 붙인다.
사람의 말, 에이전트의 말, 프로그램이 본 것을 섞지 않고 줄마다 표시한다. 원래 문장은 어디로도 보내지 않는다.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from typing import Any

from . import auto, link
from .events import copilot_answers
from .redact import clip
from .store import Project, Refused, cli_name, short_time

NEAR = 0.5
WORD = re.compile(r"[0-9a-z_]+|[가-힣]+")
TOOLS = {"claude-code": "Claude Code", "copilot-cli": "Copilot CLI", "copilot-vscode": "Copilot (VS Code)", "pi": "pi"}
# 사용자의 글에서 무엇을 정하는 말. 찾은 대목을 앞에 두는 데만 쓰고, 결정이라고 단정하지 않는다
_CHOSE = re.compile(r"하자|합시다|(?:으로|로)\s*(?:해|하고|가자|갑시다|정하|바꾸|바꿔)|쓰자|쓰지\s*말|말고|대신|정했|결정|채택|골랐|고르자|선택|유지하|빼자|넣자|두자|\b(?:let'?s|go with|instead|decided?|we(?:'ll| will) use|don'?t use)\b", re.I)
_YES = re.compile(r"\s*(?:응|어|네|넵|예|그래|좋|맞|오케이|그걸|그렇게|ㅇㅇ|ㅇㅋ|\d+번|ok|okay|yes|sure|yep)", re.I)
_STOP = set("그리고 그러면 이것 저것 그것 이거 저거 그거 지금 다시 먼저 해줘 해주세요 주세요 부탁 확인 수정 추가 작업 코드 파일 기능 문제 부분 내용 관련 대해 어떻게 무엇 있는 없는 하는 해서 하고 같은 이번 계속 진행 전에 우리 the and for with this that from into please can you make add fix use run test file code what how".split())


def flat(text: str) -> str:
    """맥의 파일 이름처럼 자모가 풀린 한글도 같은 글자로 본다."""
    return unicodedata.normalize("NFC", text).lower()


def match(words: list[str], body: str) -> float:
    """찾는 낱말이 얼마나 들어 있나 (0~1). 형태소 분석기 없이, 한글은 조사가 달라도 찾는다."""
    words, body = [flat(w) for w in words], flat(body)
    have = set(WORD.findall(body))

    def one(w: str) -> float:
        if w in have or (len(w) > 2 or w[0] >= "가") and w in body:
            return 1.0
        if w[0] < "가" or len(w) < 3:
            return 0.0
        if w[:-1] in body or len(w) > 3 and w[:-2] in body:      # '지름을' 로 '지름은' 을, '저장에서' 로 '저장' 을
            return 0.9
        two = [w[i:i + 2] for i in range(len(w) - 1)]
        return sum(x in body for x in two) / len(two) * 0.8
    return sum(map(one, words)) / len(words)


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
        elif k == "item" and d.get("person"):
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
    return max(match(words, own), match(words, f"{own} {near}") * 0.9, match(words, f"{own} {x['answer']}") * 0.8)


def _show(n: int, x: dict[str, Any], full: bool) -> str:
    s, long = x["s"], 4000 if full else 400
    say = lambda text, most: " ".join(clip(text, most).split()) if not full else clip(text, most).replace("\n", "\n    ")  # noqa: E731
    out = [f"[{n}] {short_time(x['t'])} {TOOLS.get(s['tool'], s['tool'])} · 세션 {s['id'].split(':', 1)[-1][:8]}"]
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
    words = list(dict.fromkeys(w for w in WORD.findall(flat(query)) if len(w) > 1 or w.isdigit()))
    if not words:
        raise Refused("찾을 낱말을 두 글자 이상 적어 주세요. 예: why 저장 방식")
    found: list[tuple[bool, float, dict[str, Any]]] = []
    for s in prj.all("SELECT * FROM sessions WHERE private=0 ORDER BY last"):
        for x in _turns(prj, s):
            hit = _score(x, words)
            if hit >= NEAR:
                found.append((_chosen(x), hit, x))
    if any(hit >= 0.8 for _, hit, _ in found):
        found = [f for f in found if f[1] >= 0.6]                  # 낱말이 다 맞는 대목이 있으면 일부만 맞는 것은 뺀다
    best = sorted(found, key=lambda f: (f[0], f[1], f[2]["t"]), reverse=True)
    if any(f[0] for f in best) and not every:
        best = [f for f in best if f[0]]                           # 정한 대목이 있으면 그것만. 나머지는 수만 알린다
    shown = sorted((x for _, _, x in best[:most]), key=lambda x: x["t"])
    head = [link.show(x) for x in link.known(prj) if match(words, f"{x['text']} {x['why']}") >= 0.6][:6]
    head = ["서버에 모인 요점", *head] if head else []
    days = int(prj.config()["retention_days"])
    kept = f"채팅 이력은 이 컴퓨터에 {days}일 동안만 남습니다." if days > 0 else "채팅 이력은 이 컴퓨터에만 있습니다."
    if not shown and not head:
        return f"찾지 못했습니다. 낱말을 줄이거나 바꿔 보세요. {kept}"
    out = head
    if shown:
        out += ["", "채팅에서 정한 대목 (오래된 것부터)" if _chosen(shown[0]) else "정한 말은 찾지 못했고, 이 낱말이 나온 대목입니다 (오래된 것부터)"] + [_show(i, x, full) for i, x in enumerate(shown, 1)]
    elif head:
        out += ["", "이 낱말이 나온 채팅은 이 컴퓨터에 남아 있지 않습니다. 다른 컴퓨터에서 정했거나 보관 기간이 지났을 수 있습니다."]
    if len(found) > len(shown):
        out.append(f"\n그 밖에 이 낱말이 나온 대목 {len(found) - len(shown)}개." + (" 더 보려면 `--all`, 줄이지 않고 보려면 `--full`." if not every else ""))
    return "\n".join([*out, "", kept]).strip()


def found(prj: Project, query: str, most: int = 12) -> str:
    """요점에서 찾는다. 서버에 닿으면 볼 수 있는 모든 프로젝트에서, 아니면 이 컴퓨터에 있는 것에서."""
    words = [w for w in WORD.findall(flat(query)) if len(w) > 1 or w.isdigit()]
    if not words:
        raise Refused("찾을 낱말을 두 글자 이상 적어 주세요.")
    note, got = "", None
    if link.on(prj):
        try:
            got = [link.show(x, True) for x in link.call("find", {"q": query[:200]})["items"]]
        except (link.Later, Refused, KeyError) as ex:
            note = f"\n(서버에서 찾지 못해 이 컴퓨터에 있는 것에서 찾았습니다. {ex})"
    here = [f"- 세션 {short_time(s['last'])} {TOOLS.get(s['tool'], s['tool'])} (이 컴퓨터의 기록): {auto.line(d)}"
            for s in prj.all("SELECT * FROM sessions WHERE private=0 ORDER BY last DESC LIMIT 300") if (d := auto.draft(prj, s)) and match(words, f"{auto.line(d)} {json.dumps(d['items'], ensure_ascii=False)} {' '.join(d['files'])}") >= 0.8] if got is None or not got else []
    if got is None:
        got = [link.show(x) for x in link.known(prj) if match(words, f"{x['text']} {x['why']} {' '.join(x['files'])}") >= 0.8]
    out = [*got[:most], *here[: max(3, most - len(got))]]
    return ("\n".join([link.HEAD, *out]) if out else f"찾지 못했습니다. 낱말을 줄이거나 바꿔 보세요. 채팅 원문에서 찾기: `{cli_name()} why 낱말`") + note


# ---- 새 요청에 이어 주기
def related(prj: Project, sid: str, text: str, most: int = 4, room: int = 2000) -> str:
    """사용자의 요청과 이어질 요점. 낱말 둘 넘게 겹치거나, 드문 낱말(파일 이름 따위)이 겹칠 때만. 한 세션에서 같은 것은 한 번만."""
    want = {w for w in WORD.findall(flat(text[:3000])) if len(w) > 1 and w not in _STOP and not w.isdigit()}
    told = [json.loads(e["data"])["ids"] for e in prj.all("SELECT data FROM events WHERE session=? AND kind='recalled'", sid)]
    if not want or len(told) >= 3:
        return ""
    seen = {x for ids in told for x in ids} | link.shown(prj, sid)
    pool = [(x["id"], f"{x['text']} {x['why']} {' '.join(x['files'])}", link.show(x)) for x in link.known(prj)]
    for s in prj.all("SELECT * FROM sessions WHERE private=0 AND id<>? AND (number='' OR ?) ORDER BY last DESC LIMIT 30", sid, not pool):      # 서버에 있는 것은 위에서 이미 봤다
        if d := auto.draft(prj, s):
            pool.append((s["id"], f"{auto.line(d)} {' '.join(d['files'])}", f"- 세션 {short_time(s['last'])} {TOOLS.get(s['tool'], s['tool'])} (이 컴퓨터의 기록, 확인 전): {auto.line(d)}"))
    hits = {i: {w for w in want if match([w], body) >= 0.9} for i, (_, body, _) in enumerate(pool)}
    often = Counter(w for h in hits.values() for w in h)
    rare = lambda w: often[w] <= max(3, len(pool) // 5)  # noqa: E731
    score = {i: sum(1.0 if rare(w) else 0.4 for w in h) + (1 if any(len(w) >= 6 and w.isascii() and rare(w) for w in h) else 0) for i, h in hits.items()}
    out, ids = [], []
    for i in sorted(score, key=lambda i: (-score[i], i)):
        key, _, row = pool[i]
        if score[i] < 1.8 or len(ids) == most:
            break
        row = clip(row, 700)
        if key in seen or len(row) > room:
            continue
        room -= len(row)
        out.append(row)
        ids.append(key)
    if not ids:
        return ""
    prj.log("recalled", {"ids": ids}, session=sid)
    return f"이 요청과 이어질 수 있는 전의 기록입니다 (낱말이 겹치는 것을 고름). {link.HEAD}\n" + "\n".join(out) + f"\n어떻게 정했었는지 채팅에서 찾기: 도구 chat_find 나 `{cli_name()} why 낱말`"
