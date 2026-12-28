"""Claude Code · Copilot 이 부르는 훅. 기록은 에이전트의 기억에 맡기지 않고 여기서 한다. 실패해도 작업을 막지 않는다."""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Any, Mapping

from . import brief, knowledge, team
from .events import normalize, relative, to_log
from .redact import clip
from .store import Project, cli_name, home, now
from .work import Desk, task_id

# VS Code 확장은 열어 둔 파일 정보를 메시지 앞에 붙인다
_TAG = re.compile(r"\s*(?:<(ide_\w+)>.*?</\1>\s*)*(지식|결정)\s*:\s*(\S.*)", re.S)
_WHY = re.compile(r"[\s,.;]*(?:(?:이유|까닭)\s*(?:[:=]\s*|[는은]\s*[:=]?\s+)|왜냐하면\s+)(\S.*)", re.S)
_OFF = re.compile(r"\s*기록\s*(?:중지|하지\s*마)\s*[.!]?\s*$")
_STARTED = re.compile(r"작업 번호: T-(\d+)")
_CLI_START = re.compile(r"share[-_]info\S*\s+start\b")


def run(payload: Mapping[str, Any], env: Mapping[str, str] | None = None, event: str = "") -> dict[str, Any]:
    env = os.environ if env is None else env
    e = normalize(payload, env, event)
    if not e:
        return {}
    prj = Project.open(e["cwd"])
    if not prj:
        return {}                                        # 등록하지 않은 저장소에서는 아무것도 남기지 않는다
    sid, t, kind = f"{e['tool']}:{e['sid']}", now(), e["kind"]
    s = prj.one("SELECT * FROM sessions WHERE id=?", sid)
    if s and s["private"] and kind != "end":
        return {}
    if s is None:
        prj.db.execute("INSERT OR IGNORE INTO sessions(id,tool,branch,started,last) VALUES(?,?,?,?,?)", (sid, e["tool"], prj.branch(), t, t))
    if kind == "prompt" and _OFF.match(e["text"]):
        prj.db.execute("UPDATE sessions SET private=1, last=? WHERE id=?", (t, sid))
        return {}
    task = s["task"] if s else None
    worker, wish = env.get("SHARE_INFO_TASK", ""), env.get("SHARE_INFO_PLAN", "")      # share-info work · plan 이 띄운 세션
    if kind == "start" and worker and not task:
        task = task_id(worker)
        Desk(prj).link(sid, task)
    if kind in ("tool", "toolfail"):
        started = _started(payload, e)
        if started:
            Desk(prj).link(sid, started)
            task = started
    if s and s["ended"] and kind not in ("start", "prompt"):
        prj.db.execute("UPDATE sessions SET last=? WHERE id=?", (t, sid))     # 끝난 뒤 늦게 온 기록이 세션을 다시 열지 않게
    else:
        prj.db.execute("UPDATE sessions SET last=?, last_kind=?, ended=?, error=?, transcript=COALESCE(?, transcript) WHERE id=?",
                       (t, kind, int(kind == "end"), int(kind == "stopfail"), e.get("transcript"), sid))
    e["program"] = bool(worker or wish)                            # 프로그램이 넣은 글은 사람의 말로 치지 않는다
    row = to_log(e, prj.root, t)
    tag = kind == "prompt" and _TAG.match(e["text"])
    if row and not tag:
        prj.log(row.pop("e"), {k: v for k, v in row.items() if k != "t" and v is not None}, session=sid, task=task, t=t)
    if kind in ("start", "end", "stop") and team.on(prj):
        team.kick(force=kind != "stop" or team.queued(prj))
    if e.get("reported") and team.on(prj):
        try:
            team.attach(prj, sid, task, e["reported"])
            if team.queued(prj):
                team.kick()
        except Exception as ex:                                    # 확인 결과를 못 붙여도 보고와 기록은 그대로 간다
            failed(ex)
    if kind == "start":
        prj.purge()
        more = f"\n## 나눌 요구 [사람]\n{clip(wish, 6000)}\n" if wish else ""
        old = team.at_start(prj, sid)
        return _context(brief.session(prj, sid, task, room=len(old)) + old + more, "SessionStart", e["tool"])
    if tag and not e["program"]:
        said = remember(prj, tag.group(2), tag.group(3).strip(), e["tool"], sid)
        return {**_context(said, "UserPromptSubmit", e["tool"]), "systemMessage": said}
    if kind == "tool" and (e.get("files") or e.get("seen")):
        files = (row or {}).get("files") or [relative(f, prj.root, e["cwd"]) for f in e.get("seen") or []]
        got = [x for x in (_lesson(prj, sid, files) if e.get("files") else "", team.tried_on(prj, sid, files, bool(e.get("files"))), team.for_files(prj, sid, files)) if x]
        return _context("\n\n".join(got), "PostToolUse", e["tool"]) if got else {}
    if kind == "stop" and not e.get("again"):
        return _nudge(prj, sid, task, t)
    return {}


def _started(p: Mapping[str, Any], e: dict[str, Any]) -> int | None:
    """work_start (MCP) 나 `share-info start` (셸) 의 결과에서 작업 번호를 읽어 진짜 세션과 잇는다."""
    if not (str(e.get("name") or "").endswith("work_start") or _CLI_START.search(e.get("command") or "")):
        return None
    result = next((p[k] for k in ("tool_response", "tool_result", "toolResult") if p.get(k)), "")
    m = _STARTED.search(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
    return int(m.group(1)) if m else None


def _context(text: str, event: str, tool: str) -> dict[str, Any]:
    nested = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
    # Copilot CLI 는 맨 위 칸을, Claude Code 와 VS Code 는 안쪽 칸을 읽는다
    return nested if tool == "claude-code" else {"additionalContext": text, **nested}


def remember(prj: Project, what: str, body: str, tool: str, sid: str = "") -> str:
    """사용자가 '지식: …' '결정: …' 으로 시작한 글은 에이전트를 거치지 않고 사람의 것으로 적는다."""
    topic, sep, rest = body.partition(" = ") if "\n" not in body.split(" = ")[0] else ("", "", "")
    r = knowledge.add(prj, rest if sep else body, by="person", topic=topic if sep else "", kind="decision" if what == "결정" else "knowledge", tool=tool)
    if what == "결정" and sid:                                     # 팀 서버로는 AI 를 거치지 않고 이 글이 그대로 간다
        text = rest if sep else body
        m = _WHY.search(text)
        prj.log("decided", {"topic": r["topic"], "what": clip(text[: m.start()] if m and m.start() else text, 1000), "why": clip(m[1], 1500) if m and m.start() else ""}, session=sid)
    return f"사용자가 정한 {what}을 적었습니다 (K-{r['id']} {r['topic']}). 이 프로젝트의 다음 세션도 받습니다."


def _lesson(prj: Project, sid: str, files: list[str]) -> str:
    """같은 파일에서 전에 안 된 시도가 있으면 고친 그때 한 번 알린다. 찾아보라고 시키면 대개 찾아보지 않는다."""
    seen: set[str] = set()
    for e in prj.all("SELECT data FROM events WHERE session=? AND kind='lesson'", sid):
        seen.update(json.loads(e["data"])["files"])
    new = [f for f in files if f not in seen]
    got = brief.lessons(prj, new) if new else []
    if not got:
        return ""
    prj.log("lesson", {"files": new}, session=sid)
    return "방금 고친 파일에 남은 기록입니다. 같은 시도를 되풀이하는지 보세요.\n" + "\n".join(got)


def _nudge(prj: Project, sid: str, task: int | None, t: str) -> dict[str, Any]:
    """고친 파일이 쌓였는데 작업에 적은 것이 없으면, 끝내기 전에 한 번만 적어 달라고 한다."""
    cfg = prj.config()
    if not cfg["nudge"]:
        return {}
    last = prj.one("SELECT max(t) FROM events WHERE session=? AND kind='nudge'", sid)[0] or ""       # type: ignore[index]
    if task:
        last = max(last, prj.one("SELECT max(t) FROM notes WHERE task=?", task)[0] or "")            # type: ignore[index]
    files: set[str] = set()
    for e in prj.all("SELECT data FROM events WHERE session=? AND kind='edit' AND t>?", sid, last):
        d = json.loads(e["data"])
        files.update(d.get("files") or [] if d.get("ok") is not False else [])
    if len(files) < int(cfg["nudge_edits"]):
        return {}
    prj.log("nudge", {"files": len(files)}, session=sid, task=task, t=t)
    c = cli_name()
    if task:
        ask = f"T-{task} 에 한 일과 남은 일이 적혀 있지 않습니다. `work_note` 로 progress 와 next 를 적고, 끝났으면 `work_verify` 를 부르세요 (셸: `{c} note T-{task} …`, `{c} verify T-{task}`)."
    else:
        ask = f"어느 작업인지 정하지 않았습니다. `work_start` 로 작업을 잡고 `work_note` 로 한 일과 남은 일을 적으세요 (셸: `{c} start \"제목\"`)."
    return {"decision": "block", "reason": f"파일 {len(files)}개를 고쳤지만 {ask} 확인하지 못한 것은 확인하지 못했다고 적고 끝내세요."}


def failed(ex: Exception) -> None:
    try:
        home().mkdir(parents=True, exist_ok=True)
        with open(home() / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{now()} {type(ex).__name__}: {clip(str(ex), 300)}\n")
    except OSError:
        pass


def main(event: str = "") -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
        out = run(payload, event=event) if isinstance(payload, dict) else {}
    except Exception as ex:                              # 이유는 파일에 남긴다
        out = {}
        failed(ex)
    if out:
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
        sys.stdout.buffer.flush()
    return 0
