"""세션의 기록에서 업무 요약을 규칙으로 뽑는다. AI 를 부르지 않고, 이 컴퓨터 안에서 끝난다.

대화를 밖으로 보내거나 새 키를 만들지 않고, 오프라인에서도 되고, 같은 기록에서는 늘 같은 요약이 나오게 하려고 규칙으로 한다.
쓰는 것
  - 훅이 본 사실: 커밋(번호와 제목), 고친 파일의 경로, 확인 명령의 이름과 결과
  - 에이전트의 마지막 답에서 표지가 붙은 줄: '한 일:' '정한 것:' '이유:' '막힘:' '안 된 것:' '남은 일:' (같은 뜻의 제목 아래 목록도)
  - 사용자가 '결정: …' 으로 직접 친 것 (서버로는 common.decided 가 바로 보내므로 요약에는 제목으로만)
쓰지 않는 것: 사용자의 다른 말, 돌린 명령과 그 출력, 코드 블록, 바뀐 내용(diff)
에이전트의 답에서 온 것은 '확인 전' 이다. 사용자가 친 글에 글자 그대로 있는 결정만 '말한 것' 표시를 붙이고, 그 문장은 보내지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from . import common, team
from .events import copilot_answers
from .redact import clip
from .store import Project, ago, now

RESULT = {"pass": "통과", "fail": "실패", "unknown": "결과 모름"}
ITEM, MANY = 200, 8                    # 항목 하나의 길이와 종류마다의 수
_WORDS = {
    "done": r"한\s*일|완료(?:한\s*(?:일|것))?|변경\s*(?:사항|내용)|바꾼\s*것|구현\s*(?:사항|내용)|작업\s*(?:내용|결과)|요약"
            r"|(?:무엇이|뭐가|무엇을|뭘)\s*(?:달라졌|바뀌었|바꿨|고쳤|했)(?:나요?|는지|습니까)|(?:달라진|바뀐|고친|추가한|만든|작업한|수정한|반영한|구현한|처리한|개선한)\s*(?:것|점|내용|부분|사항)|(?:수정|반영|개선|추가)\s*(?:사항|내용)"
            r"|done|completed|changes(?:\s*made)?|what(?:'s)?\s*(?:i\s*|has\s*)?(?:did|changed|new)|summary|implemented|fixed",
    "decision": r"정한\s*(?:것|점|내용)|결정한\s*(?:것|일|점|내용)|결정(?:\s*사항)?|(?:선택|합의)한\s*(?:것|점|방법|방식)|decisions?(?:\s*made)?|decided",
    "why": r"이유|까닭|근거|why|reason|rationale|because",
    "blocked": r"막힘|막힌\s*(?:것|점|일)|차단|blocked(?:\s*by)?|blockers?",
    "tried": r"안\s*된\s*(?:것|시도)|실패한\s*(?:것|시도)|(?:시도했|해\s*봤)(?:지만|으나)\s*안\s*된\s*것|실패한\s*(?:방법|접근)|(?:tried|attempted)(?:\s*but\s*failed)?|failed(?:\s*attempts?)?|did(?:\s*not|n't)\s*work",
    "remaining": r"남은\s*(?:일|것|작업|한계|문제|과제|단계|점)|(?:이어서|나중에|앞으로|더)\s*할\s*(?:일|것)|해야\s*할\s*(?:일|것)|배포\s*전에?\s*(?:할|필요한|해야\s*할)\s*(?:일|것|단계)|(?:직접|사람이)?\s*(?:확인|검증)(?:할|해야\s*할|이\s*필요한)\s*(?:것|점|일|항목)"
                 r"|(?:확인|검증|시험)(?:을|은)?\s*(?:못\s*한|하지\s*(?:못한|않은))\s*(?:것|점|부분)|(?:못\s*한|하지\s*못한)\s*(?:것|일)|할\s*일|다음(?:\s*(?:단계|할\s*일|작업))?|미완료|확인하지\s*못한\s*것|remaining|next(?:\s*steps?)?|to-?dos?|not\s*done|unverified|follow-?ups?|known\s*(?:limitations|issues)",
}
_LABEL = re.compile(r"(?:(?:이번에|이번|오늘|지금까지|주요|핵심|추가로|최종|전체|아직|key|main|remaining\s+(?=issues))\s+)?(?:" + "|".join(f"(?P<{k}>{v})" for k, v in _WORDS.items()) + ")", re.I)
_FENCE = re.compile(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[^\n]*$|\Z)")
_MARK = re.compile(r"^\s*(?:[-*+•]|\d{1,2}[.)])\s+(?:\[[ xX]\]\s+)?")
_CODE = re.compile(r"^(?:diff --git|@@ |\+\+\+ |--- [ab]/|index [0-9a-f]{7,}\.\.|[$>] |Traceback \(most|\s+File \"|\|)")      # 코드 블록 밖에 붙은 diff, 명령, 출력, 표
_EMPTY = re.compile(r"(?:없음|없습니다|해당\s*없음|none|n/?a|nothing|-+)[\s.!]*", re.I)
_COMMIT = re.compile(r"(?<![\w-])git\b[^|;&\n]*\s(?:commit|merge|cherry-pick|revert|am)(?![\w-])")


# ---- 답에서 뽑기
def _head(line: str) -> tuple[str, str, bool]:
    """(종류, 뒤에 붙은 글, 제목인가). 표지가 아니면 종류가 빈 글."""
    s = line.strip()
    title = bool(re.match(r"#{1,6}\s", s))
    s = _MARK.sub("", re.sub(r"^#{1,6}\s+", "", s))
    s = re.sub(r"^[^\w가-힣*`]{1,4}\s*", "", s)                      # 앞에 붙은 그림 글자
    bold = s.startswith(("**", "__"))
    flat = s.replace("**", "").replace("__", "").strip()
    m = _LABEL.match(flat)
    if not m:
        return "", "", False
    rest = re.sub(r"^\s*\([^)]{0,40}\)", "", flat[m.end():])
    if c := re.match(r"\s*[::]\s*" + (r"|[는은]\s+" if m.lastgroup == "why" else ""), rest):
        return str(m.lastgroup), rest[c.end():].strip(), title
    return (str(m.lastgroup), "", title) if not rest.strip(" ?!") and (title or bold or s == flat and len(flat) < 20) else ("", "", False)


def _one(text: str) -> str:
    return " ".join(_MARK.sub("", text).replace("**", "").replace("`", "").split())


def extract(answer: str) -> dict[str, list[dict[str, str]]]:
    """표지가 붙은 줄과 그 아래 목록. 표지가 없는 글은 뽑지 않는다. 목록 안의 목록은 위의 줄을 풀어 쓴 것이라, 위의 줄이 갈래 이름뿐일 때만 쓴다."""
    out: dict[str, list[dict[str, str]]] = {k: [] for k in _WORDS if k != "why"}
    now_in, last, level, deep = "", None, 0, 0                     # level: 표지가 붙은 제목의 깊이, deep: 바로 앞 목록 줄의 들여 쓴 칸
    for raw in _FENCE.sub("\n", answer).splitlines():
        if not raw.strip():
            continue
        kind, rest, title = _head(raw)
        depth = len(m[1]) if (m := re.match(r"\s*(#{1,6})\s", raw)) else 0
        if not kind and now_in and (depth > level > 0 or re.fullmatch(r"\s*(?:\*\*[^*]{1,40}\*\*|__[^_]{1,40}__):?\s*", raw)):
            last = None                                            # 표지 아래의 작은 제목. 그 아래도 같은 종류다
            continue
        if not kind and re.match(r"\s*(?:#{1,6}\s|(?:-{3,}|\*{3,})\s*$)", raw):
            now_in, last = "", None                                # 다른 제목이 시작됨
            continue
        if kind == "why":
            if last is not None and rest:
                last["why"] = _one(rest)
            continue
        if kind:
            now_in, last, level, deep = kind, None, depth, 0
            text = rest
        elif now_in and last is not None and _MARK.match(raw) and (pad := len(raw) - len(raw.lstrip())) > deep:
            if now_in in ("decision", "tried") or len(last["text"]) >= 15 and not last["text"].endswith(":"):
                continue
            out[now_in] = [x for x in out[now_in] if x is not last]       # 갈래 이름뿐인 줄은 빼고 그 아래 것을 쓴다
            text, deep = raw, pad
        elif now_in and (_MARK.match(raw) or raw[:1] in " \t" or last is None):
            text = raw
            deep = len(raw) - len(raw.lstrip()) if _MARK.match(raw) else deep
        else:                                                      # 목록이 끝나고 다른 글이 시작됨
            now_in, last = "", None
            continue
        if not text or _CODE.match(text.strip()) or _EMPTY.fullmatch(_one(text)) or text.rstrip().endswith((":", ":")) and not _MARK.match(text):
            continue
        what, why = _split(_one(text)) if now_in in ("decision", "tried") else (_one(text), "")
        if what:
            last = {"text": what, "why": why}
            out[now_in].append(last)
    return out


def _split(text: str) -> tuple[str, str]:
    """'무엇. 이유: 왜' 를 나눈다."""
    m = re.search(r"[\s,.;(—-]*(?:(?:이유|까닭|근거|why|reason)\s*[::]|(?:이유|까닭)[는은]\s|왜냐하면\s|because\s)\s*(\S.*)", text, re.I)
    return (text[: m.start()].strip(), m[1].strip().rstrip(")")) if m and m.start() else (text, "")


def told(prj: Project, sid: str, tool: str, after: str) -> bool:
    """after 뒤의 답에 표지로 정리한 줄이 하나라도 있나. Copilot 은 답을 훅에 주지 않고 대화 파일에 조금 뒤에 적으므로 잠깐 기다려 본다."""
    texts = [str(json.loads(e["data"]).get("text") or "") for e in prj.all("SELECT data FROM events WHERE session=? AND kind='stop' AND t>?", sid, after)]
    s = prj.one("SELECT transcript FROM sessions WHERE id=?", sid)
    if tool.startswith("copilot") and s and s["transcript"]:
        for _ in range(8):
            got = [x for _, x in copilot_answers(s["transcript"], after, "")]
            if any(any(extract(x).values()) for x in got):
                return True
            time.sleep(0.2)
    return any(any(extract(x).values()) for x in texts)


def first_line(answer: str) -> str:
    """표지도 커밋도 없을 때 제목으로 쓸 첫 문장."""
    for raw in _FENCE.sub("\n", answer).splitlines():
        s = _one(re.sub(r"^\s*#{1,6}\s+", "", raw))
        if len(s) >= 8 and not _CODE.match(raw) and not s.endswith((":", "?")):
            return re.split(r"(?<=[.!。])\s", s)[0]
    return ""


# ---- 커밋
def commits(prj: Project, sid: str, command: str, ok: bool | None, t: str, task: int | None) -> None:
    """커밋하는 명령 뒤에, 이 세션이 만든 커밋의 번호와 제목을 적는다. 내용은 읽지 않는다."""
    if ok is False or not _COMMIT.search(command):
        return
    before = prj.one("SELECT max(t) AS t FROM events WHERE session=? AND t<? AND kind<>'made'", sid, t)
    since = (before["t"] if before else "") or ago(minutes=10)
    asked = prj.one("SELECT data FROM events WHERE session=? AND kind='prompt' AND instr(data, '\"head\": \"') ORDER BY n DESC LIMIT 1", sid)
    was = json.loads(asked["data"]).get("head") if asked else ""
    log = prj.git("log", "--first-parent", "-n5", "--format=%H%x1f%ct%x1f%s", "HEAD", *([f"^{was}"] if was else [])) or ""
    had = {c["id"] for e in prj.all("SELECT data FROM events WHERE kind='made' ORDER BY n DESC LIMIT 200") for c in json.loads(e["data"])["commits"]}
    new = []
    for row in log.splitlines():
        h, at, title = (row.split("\x1f") + ["", ""])[:3]
        made = datetime.fromtimestamp(int(at), timezone.utc).isoformat(timespec="milliseconds") if at.isdigit() else ""
        if h in had or made < since[:19]:                          # 커밋의 시각은 초까지라 같은 초면 새것으로 본다
            break
        new.append({"id": h[:12], "title": clip(title, ITEM)})
    new = [c for c in new if not any(h.startswith(c["id"]) for h in had)]
    if new:
        prj.log("made", {"commits": new[::-1]}, session=sid, task=task, t=t)


# ---- 요약 하나
def draft(prj: Project, s: Any, after: int | None = None) -> dict[str, Any] | None:
    """세션의 after 뒤 기록으로 만든 요약. 가리기 전의 것이라 이 컴퓨터에서만 쓴다. 남길 만한 것이 없으면 None."""
    after = s["sent"] if after is None else after
    rows = prj.all("SELECT * FROM events WHERE session=? AND n>? ORDER BY n", s["id"], after)
    if not rows:
        return None
    out: dict[str, Any] = {"after": after, "upto": rows[-1]["n"], "started": rows[0]["t"], "ended": rows[-1]["t"], "title": "", "done": [], "remaining": [], "blocked": [], "tried": [], "decisions": [], "said": [],
                           "commits": [], "checks": [], "files": []}
    files: dict[str, None] = {}
    runs: dict[str, dict[str, str]] = {}
    answers: list[tuple[str, str]] = []
    task, wrote, k = s["task"], False, prj.one("SELECT count(*) FROM events WHERE session=? AND n<=? AND kind IN ('prompt','decided')", s["id"], after)[0]      # type: ignore[index]
    for e in rows:
        d, t, task = json.loads(e["data"]), e["t"], e["task"] or task
        if e["kind"] == "edit" and d.get("ok") is not False:
            files.update(dict.fromkeys(f for f in d.get("files") or [] if not f.startswith("(")))
        elif e["kind"] == "cmd" and d.get("check"):
            for name in str(d.get("what") or "").split(", "):
                if name:
                    runs.pop(name, None)
                    runs[name] = {"name": name, "result": d.get("result") or "unknown", "at": t}
        elif e["kind"] == "made":
            titles = {c["title"] for c in d["commits"]}            # 고쳐 쓴 커밋(--amend)은 마지막 것만
            out["commits"] = [c for c in out["commits"] if c["title"] not in titles] + d["commits"]
        elif e["kind"] == "prompt":
            k += 1
        elif e["kind"] == "decided":
            k += 1
            out["said"] = [x for x in out["said"] if x["topic"].lower() != d["topic"].lower()]      # 같은 주제를 다시 정했으면 나중 것
            out["said"].append({"topic": d["topic"], "what": d["what"], "why": d.get("why") or "", "t": t, "k": k})
        elif e["kind"] == "stop" and d.get("text") and not d.get("error"):
            answers.append((t, d["text"]))
        elif e["kind"] == "recorded":
            wrote = True                                           # 에이전트가 이 구간의 요점을 공통 기록에 직접 적었다
    if s["tool"].startswith("copilot") and s["transcript"]:
        before = prj.one("SELECT t FROM events WHERE n=?", after) if after else None
        answers = copilot_answers(s["transcript"], before["t"] if before else "", "" if s["ended"] else rows[-1]["t"]) or answers
    r = prj.one("SELECT * FROM tasks WHERE id=?", task) if task else None
    if r and common.shared(prj, r) and prj.one("SELECT 1 FROM live_notes WHERE task=? AND session=? AND t>=? AND by<>'person' AND text<>''", r["id"], s["id"], out["started"]):
        wrote = True
    typed = common.typed(prj, s["id"])
    if not wrote:
        got: dict[str, list[dict[str, str]]] = {}
        for t, text in answers:                                    # 정한 것과 안 된 것은 모으고, 남은 일과 막힘은 마지막으로 적은 것이 지금 것이다
            x = extract(text)
            for kind in ("done", "decision", "tried"):
                have = {y["text"] for y in got.get(kind, [])}
                got.setdefault(kind, []).extend({**y, "t": t} for y in x[kind] if y["text"] not in have)
            for kind in ("remaining", "blocked"):
                if x[kind] or x["done"]:
                    got[kind] = x[kind]
        out["done"], out["remaining"], out["blocked"] = ([y["text"] for y in got.get(kind, [])] for kind in ("done", "remaining", "blocked"))
        out["tried"] = [{"what": y["text"], "why": y["why"], "raw": f"{y['text']} {y['why']}"} for y in got.get("tried", [])]
        own = {" ".join(d["what"].split()).rstrip(".") for d in out["said"]}
        out["decisions"] = [{"what": y["text"], "why": y["why"], "said": common.literally(y["text"], typed), "why_said": common.literally(y["why"], typed), "t": y["t"], "k": k} for y in got.get("decision", []) if y["text"].rstrip(".") not in own]
    out["files"], out["checks"] = list(files), list(runs.values())
    found = any(out[x] for x in ("done", "decisions", "tried", "remaining", "blocked", "commits", "said"))
    if not (found or files):
        return None                                                # 묻고 답하기만 한 세션
    guess = next((x for x in (first_line(a) for _, a in reversed(answers)) if x), "") if not wrote else ""
    out["title"] = next((x for x in (out["done"][0] if out["done"] else "", out["commits"][-1]["title"] if out["commits"] else "", str(r["title"]) if r else "", out["said"][-1]["what"] if out["said"] else "", guess) if x), "")
    out["title"] = out["title"] or f"파일 {len(files)}개를 고침"
    out["work"], out["task"], out["wrote"] = (r["common"] if r and r["common"] and common.shared(prj, r) else 0), task, wrote
    if not out["work"] and (e := prj.one("SELECT data FROM events WHERE session=? AND kind='common' ORDER BY n DESC LIMIT 1", s["id"])):
        out["work"] = json.loads(e["data"])["work"]
    return out


# ---- 서버로
def since(prj: Project) -> str:
    """자동 요약을 켠 때. 꺼져 있거나, 대화 요약이 켜져 있거나(같은 세션이 둘로 모인다), 옛 서버면 빈 글."""
    t = team.on(prj)
    return str(t.get("auto") or "") if t and common.since(prj) and not t.get("summary", True) else ""


def body(prj: Project, s: Any) -> tuple[dict[str, Any] | None, int]:
    """(나갈 글, 어디까지). 가리고 줄인 뒤의 모양 그대로."""
    d, t = draft(prj, s), team.on(prj)
    assert t
    last = prj.one("SELECT max(n) AS n FROM events WHERE session=?", s["id"])
    if not d:
        return None, int((last["n"] if last else 0) or 0)
    hide = team.masker(prj)
    one = lambda x, n=ITEM: clip(" ".join(hide(str(x)).split()), n)  # noqa: E731
    many = lambda xs: list(dict.fromkeys(filter(None, map(one, xs))))[:MANY]  # noqa: E731
    files = [f for f in d["files"] if hide(f) == f][:50]
    return {"project": t["key"], "session": hashlib.sha256(f"{t['key']}:{s['id']}".encode()).hexdigest(), "after": d["after"], "upto": d["upto"], "tool": s["tool"], "started": d["started"], "ended": d["ended"], "cut": not s["ended"],
            "work": d["work"], "title": one(d["title"]), **{k: many(d[k]) for k in ("done", "remaining", "blocked")},
            "tried": [{"what": one(x["what"]), "why": one(x["why"]), "files": [f for f in files if f in x["raw"] or f.rsplit("/", 1)[-1] in x["raw"]][:5]} for x in d["tried"][:MANY]],      # 글에 나온 파일만
            "decisions": [{"what": one(x["what"]), "why": one(x["why"]), "said": x["said"], "why_said": x["why_said"], "t": x["t"], "k": min(x["k"], 100_000)} for x in d["decisions"][:MANY]],
            "commits": [{"id": c["id"], "title": one(c["title"])} for c in d["commits"][-20:]],
            "checks": [{"name": one(c["name"], 60), "result": c["result"], "at": c["at"]} for c in d["checks"][-10:]], "files": files}, d["upto"]


def queue(prj: Project, sid: str) -> bool:
    """요약을 보관함에 넣고, 어디까지 넣었는지 함께 적는다. 둘은 한 번에 되거나 함께 물린다."""
    with prj.tx() as db:
        start, s = since(prj), prj.one("SELECT * FROM sessions WHERE id=?", sid)
        if not start or not s or s["private"] or s["started"] < start:
            return False
        b, upto = body(prj, s)
        if upto <= s["sent"]:
            return False
        if b:
            t = team.on(prj)
            assert t
            prj.add("outbox", t=now(), url=t["url"], path="/api/auto", body=json.dumps(b, ensure_ascii=False), kind="auto", session=sid, task=None if b["work"] else s["task"])
        db.execute("UPDATE sessions SET sent=? WHERE id=?", (upto, sid))
        return bool(b)


def idle(prj: Project) -> int:
    """끝났다는 신호 없이 조용한 세션과, 끝날 때 넣지 못한 세션."""
    start = since(prj)
    if not start:
        return 0
    rows = prj.all("SELECT id FROM sessions s WHERE private=0 AND started>=? AND (ended=1 OR last<?) AND EXISTS(SELECT 1 FROM events e WHERE e.session=s.id AND e.n>s.sent)", start, ago(minutes=team.IDLE))
    return sum(queue(prj, r["id"]) for r in rows)


def at_stop(prj: Project, sid: str, tool: str) -> bool:
    """답이 끝났을 때. 커밋까지 했으면 세션이 끝나기를 기다리지 않고 넣는다. Copilot 은 이 순간 답이 대화 파일에 아직 없을 수 있어 끝날 때 넣는다."""
    if tool.startswith("copilot") or not since(prj):
        return False
    s = prj.one("SELECT sent FROM sessions WHERE id=?", sid)
    return bool(s and prj.one("SELECT 1 FROM events WHERE session=? AND n>? AND kind='made'", sid, s["sent"]) and queue(prj, sid))


# ---- 이 컴퓨터에서 이어 주기
def line(s: Any, d: dict[str, Any]) -> str:
    """세션 하나를 한 줄로."""
    part = lambda name, xs: f". {name}: " + "; ".join(clip(x, 160) for x in xs[:3]) if xs else ""  # noqa: E731
    return (clip(d["title"], 160) + part("정한 것 [사람이 적음]", [x["what"] for x in d["said"]]) + part("정한 것 [에이전트]", [x["what"] for x in d["decisions"]]) + part("막힘 [에이전트]", d["blocked"])
            + part("안 된 것 [에이전트]", [x["what"] for x in d["tried"]]) + part("남은 일 [에이전트]", d["remaining"]) + part("커밋", [f"{c['id'][:9]} {c['title']}" for c in d["commits"]])
            + part("확인", [f"{c['name']} {RESULT[c['result']]}" for c in d["checks"]]) + part("고친 파일", [", ".join(d["files"][:5])] if d["files"] else []))
