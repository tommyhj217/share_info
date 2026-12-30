"""세션의 기록에서 요점을 규칙으로 뽑는다. AI 를 부르지 않고, 이 컴퓨터 안에서 끝난다.

요점은 일하던 에이전트가 적는다. 여기서는 그것을 찾아 모으기만 한다.
  - 답에서 표지가 붙은 줄: '한 일:' '정한 것:' '이유:' '안 된 것:' '사실:' '남은 일:' '막힘:' (같은 뜻의 제목 아래 목록도)
  - MCP 도구 record_save 로 직접 적은 것
  - 사용자가 '결정: …' '지식: …' 으로 친 것
  - 훅이 본 사실: 커밋의 번호와 제목, 고친 파일의 경로, 확인 명령의 이름과 결과
쓰지 않는 것: 사용자의 다른 말, 돌린 명령과 그 출력, 코드 블록, 바뀐 내용(diff)
에이전트가 적은 것은 '확인 전' 이다. 사용자가 친 글에 글자 그대로 있는 것만 '말한 것' 표시를 붙이고, 그 문장은 보내지 않는다.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any

from .events import copilot_answers
from .redact import clip
from .store import Project, ago

ITEM, MANY = 380, 40                   # 항목 하나의 길이와 종류마다의 수 (서버의 한도는 400자, 모두 300개)
NAMES = {"done": "한 일", "decision": "정한 것", "failed": "안 된 것", "fact": "사실", "next": "남은 일", "blocked": "막힘"}
_WORDS = {
    "done": r"한\s*일|완료(?:한\s*(?:일|것))?|변경\s*(?:사항|내용)|바꾼\s*것|구현\s*(?:사항|내용)|작업\s*(?:내용|결과)|요약"
            r"|(?:무엇이|뭐가|무엇을|뭘)\s*(?:달라졌|바뀌었|바꿨|고쳤|했)(?:나요?|는지|습니까)|(?:달라진|바뀐|고친|추가한|만든|작업한|수정한|반영한|구현한|처리한|개선한)\s*(?:것|점|내용|부분|사항)|(?:수정|반영|개선|추가)\s*(?:사항|내용)"
            r"|done|completed|changes(?:\s*made)?|what(?:'s)?\s*(?:i\s*|has\s*)?(?:did|changed|new)|summary|implemented|fixed",
    "decision": r"정한\s*(?:것|점|내용)|결정한\s*(?:것|일|점|내용)|결정(?:\s*사항)?|(?:선택|합의)한\s*(?:것|점|방법|방식)|decisions?(?:\s*made)?|decided",
    "fact": r"(?:새로\s*)?(?:안|알게\s*된)\s*(?:것|점|사실)|(?:규칙|지식|사실|배운\s*(?:것|점)|주의(?:할\s*(?:점|것))?)|(?:규칙|지식)(?:과|·|/|,)\s*(?:사실|규칙)|facts?|rules?|learned|learnings?",
    "why": r"이유|까닭|근거|why|reason|rationale|because",
    "blocked": r"막힘|막힌\s*(?:것|점|일)|차단|blocked(?:\s*by)?|blockers?",
    "failed": r"안\s*된\s*(?:것|시도)|실패한\s*(?:것|시도)|(?:시도했|해\s*봤)(?:지만|으나)\s*안\s*된\s*것|실패한\s*(?:방법|접근)|(?:tried|attempted)(?:\s*but\s*failed)?|failed(?:\s*attempts?)?|did(?:\s*not|n't)\s*work",
    "next": r"남은\s*(?:일|것|작업|한계|문제|과제|단계|점)|(?:이어서|나중에|앞으로|더)\s*할\s*(?:일|것)|해야\s*할\s*(?:일|것)|배포\s*전에?\s*(?:할|필요한|해야\s*할)\s*(?:일|것|단계)|(?:직접|사람이)?\s*(?:확인|검증)(?:할|해야\s*할|이\s*필요한)\s*(?:것|점|일|항목)"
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
            if now_in in ("decision", "failed", "fact") or len(last["text"]) >= 15 and not last["text"].endswith(":"):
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
        what, why = _split(_one(text)) if now_in in ("decision", "failed", "fact") else (_one(text), "")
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
def commits(prj: Project, sid: str, command: str, ok: bool | None, t: str) -> None:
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
        prj.log("made", {"commits": new[::-1]}, session=sid, t=t)


# ---- 사용자가 친 글과 맞춰 보기
def typed(prj: Project, sid: str) -> list[str]:
    out = []
    for e in prj.all("SELECT kind, data FROM events WHERE session=? AND kind IN ('prompt','ask') ORDER BY n", sid):
        d = json.loads(e["data"])
        if e["kind"] == "prompt" and d.get("by") != "program":
            out.append(str(d.get("text") or ""))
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


# ---- 세션 하나
def draft(prj: Project, s: Any) -> dict[str, Any] | None:
    """세션 전체의 요점. 가리기 전의 것이라 이 컴퓨터에서만 쓴다. 남길 만한 것이 없으면 None.

    보낼 때마다 전체를 새로 만든다. 두 번 가도 서버가 같은 것으로 알아보므로, 어디까지 보냈는지 어긋나 빠지는 일이 없다."""
    rows = prj.all("SELECT * FROM events WHERE session=? ORDER BY n", s["id"])
    if not rows:
        return None
    files: dict[str, None] = {}
    runs: dict[str, dict[str, str]] = {}
    made: list[dict[str, str]] = []
    turns: list[dict[str, Any]] = [{"t": "", "saved": [], "said": []}]        # 사용자가 친 글마다 하나
    for e in rows:
        d, t = json.loads(e["data"]), e["t"]
        if e["kind"] == "prompt":
            turns.append({"t": t, "saved": [], "said": []})
        elif e["kind"] == "item":
            turns[-1]["saved"].append({**d, "at": t})
        elif e["kind"] == "stop" and d.get("text") and not d.get("error"):
            turns[-1]["said"].append((t, d["text"]))
        elif e["kind"] == "edit" and d.get("ok") is not False:
            files.update(dict.fromkeys(f for f in d.get("files") or [] if not f.startswith("(")))
        elif e["kind"] == "cmd" and d.get("check"):
            for name in filter(None, str(d.get("what") or "").split(", ")):
                runs.pop(name, None)
                runs[name] = {"name": name, "result": d.get("result") or "unknown", "at": t}
        elif e["kind"] == "made":
            titles = {c["title"] for c in d["commits"]}                       # 고쳐 쓴 커밋(--amend)은 마지막 것만
            made = [c for c in made if c["title"] not in titles] + d["commits"]
    if s["tool"].startswith("copilot") and s["transcript"]:                    # Copilot 은 답을 대화 파일에만 남긴다
        for t, text in copilot_answers(s["transcript"]):
            turn = next((x for x in reversed(turns) if x["t"] <= t), turns[0])
            if (t, text) not in turn["said"]:
                turn["said"].append((t, text))
    words, items = typed(prj, s["id"]), []
    for turn in turns:
        got = list(turn["saved"])
        if not any(not x.get("person") for x in got):                          # 도구로 적은 대목의 답은 같은 말을 풀어 쓴 것이라 또 뽑지 않는다
            for t, text in sorted(turn["said"]):
                got += [{"kind": k, **x, "at": t} for k, xs in extract(text).items() for x in xs]
        if any(x["kind"] in ("done", "next", "blocked") for x in got):          # 남은 일과 막힌 것은 마지막으로 적은 것이 지금 것이다
            items = [x for x in items if x["kind"] not in ("next", "blocked")]
        items += got
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for x in items:
        key = (x["kind"], " ".join(x["text"].split()).rstrip(".").lower())
        if key in seen:                                                        # 같은 말을 또 적은 것. 이유가 새로 왔으면 더한다
            seen[key]["why"] = seen[key].get("why") or x.get("why") or ""
        else:
            seen[key] = dict(x)
    out: dict[str, Any] = {"items": [], "commits": made, "checks": list(runs.values()), "files": list(files), "started": s["started"], "ended": s["last"]}
    count: dict[str, int] = {}
    for x in seen.values():
        count[x["kind"]] = count.get(x["kind"], 0) + 1
        if count[x["kind"]] <= MANY:
            why = x.get("why") or ""
            about = x.get("files") or [f for f in files if f in f"{x['text']} {why}" or len(f.rsplit("/", 1)[-1]) > 4 and f.rsplit("/", 1)[-1] in f"{x['text']} {why}"]      # 글에 나온 파일만
            out["items"].append({"kind": x["kind"], "text": x["text"], "why": why, "files": about[:20], "said": bool(x.get("person") or literally(x["text"], words)),
                                 "why_said": bool(why and (x.get("person") or literally(why, words))), "at": x["at"]})
    if not (out["items"] or made or files):
        return None                                                            # 묻고 답하기만 한 세션
    pick = lambda k: next((x["text"] for x in out["items"] if x["kind"] == k), "")  # noqa: E731
    last = next((x for x in (first_line(text) for turn in reversed(turns) for _, text in reversed(turn["said"])) if x), "")
    out["title"] = pick("done") or (made[-1]["title"] if made else "") or pick("decision") or pick("fact") or (out["items"][0]["text"] if out["items"] else "") or last or f"파일 {len(files)}개를 고침"
    return out


def line(d: dict[str, Any]) -> str:
    """세션 하나를 한 줄로."""
    out = [clip(d["title"], 160)]
    for k, name in NAMES.items():
        xs = [x for x in d["items"] if x["kind"] == k and x["text"] != d["title"]]
        if xs:
            out.append(f"{name}: " + "; ".join(clip(x["text"], 160) for x in xs[:3]))
    if d["commits"]:
        out.append("커밋: " + "; ".join(f"{c['id'][:9]} {clip(c['title'], 80)}" for c in d["commits"][-3:]))
    if d["files"]:
        out.append("고친 파일: " + ", ".join(d["files"][:5]))
    return ". ".join(out)
