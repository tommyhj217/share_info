"""Claude Code · Copilot 이 부르는 훅과 pi 확장이 묻는 곳. 기록은 에이전트의 기억에 맡기지 않고 여기서 한다. 실패해도 작업을 막지 않는다."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Iterator, Mapping

from . import auto, brief, common, knowledge, recall, team
from .events import by_agent, normalize, relative, to_log
from .redact import clip, secrets
from .store import Project, Refused, ago, cli_name, home, now, unreadable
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
        if e["tool"] == "pi" and (why := unreadable()):
            raise OSError(why)                           # 켜지 않은 것이 아니라 지금 알 수 없는 것이다
        if e["tool"] == "pi" and e["kind"] == "start" and not Path(e["cwd"]).is_dir():
            return {"shareInfo": {"off": True, "gone": True}}
        return {}                                        # 등록하지 않은 저장소에서는 아무것도 남기지 않는다
    if e["tool"] == "pi" and not prj.info.get("pi"):
        return {}                                        # 확장은 사용자 폴더에 하나뿐이라, 켤지는 프로젝트마다 여기서 가른다
    if e["kind"] == "end" and payload.get("to") and (other := Project.open(payload["to"])) and other.id == prj.id:
        return {}                                        # 같은 프로젝트 안에서 폴더만 바꿨다
    later: list[bool] = []
    with prj.tx():                                       # 다 적거나 하나도 적지 않는다. 다시 보낸 것이 겹치거나 반만 남지 않게
        out = _run(prj, payload, env, e, later)
    if later:                                            # 따로 뜨는 프로그램이 방금 적은 것을 볼 수 있게 적은 뒤에
        team.kick(force=any(later))
    return out


def _run(prj: Project, payload: Mapping[str, Any], env: Mapping[str, str], e: dict[str, Any], kicks: list[bool]) -> dict[str, Any]:
    sid, kind, late = f"{e['tool']}:{e['sid']}", e["kind"], bool(e.get("late"))
    t = ago(seconds=e["age"]) if e.get("age") else now()  # 끊겼다가 늦게 온 것은 그 일이 있던 때로
    s = prj.one("SELECT * FROM sessions WHERE id=?", sid)
    if s and s["private"] and kind != "end":
        return {"shareInfo": {"off": True, "person": s["private"] == 1}} if kind == "start" and e["tool"] == "pi" else {}
    if s is None and kind == "start" and e.get("parent") and prj.one("SELECT 1 FROM sessions WHERE id=? AND private=1", f"{e['tool']}:{e['parent']}"):
        prj.add("sessions", id=sid, tool=e["tool"], started=t, last=t, private=1)      # 기록을 끈 대화에서 갈라져 나온 것은 그 대화를 그대로 갖고 있다
        return {"shareInfo": {"off": True, "person": True}}
    if s is None:
        prj.db.execute("INSERT OR IGNORE INTO sessions(id,tool,branch,started,last) VALUES(?,?,?,?,?)", (sid, e["tool"], prj.branch(), t, t))
    if e.get("event_id") and prj.one("SELECT 1 FROM events WHERE session=? AND instr(data, ?)", sid, f'"eid": "{e["event_id"]}"'):
        return {"shareInfo": _pi(prj)} if kind == "start" else {}      # 답을 못 받아 다시 보낸 것
    if kind == "elsewhere" or late is False and e.get("local_sha") and _elsewhere(prj, e):
        return _stop_recording(prj, sid, e, t)
    if kind == "start" and (e.get("source") in ("reload", "again") or e.get("source") == "moved" and s and not s["ended"]):      # 이미 연 세션이 다시 묻는 것이라 '세션 시작' 으로 또 적지 않는다
        prj.db.execute("UPDATE sessions SET ended=0, last=? WHERE id=?", (t, sid))
        text = "" if e["source"] in ("reload", "moved") else brief.session(prj, sid, s["task"] if s else None)
        return {**(_context(text, "SessionStart", e["tool"]) if text else {}), "shareInfo": _pi(prj)}
    if kind == "prompt" and _OFF.match(e["text"]):
        prj.db.execute("UPDATE sessions SET private=1, last=max(last,?) WHERE id=?", (t, sid))
        prj.db.execute("DELETE FROM outbox WHERE session=? AND kind='auto'", (sid,))
        return {"shareInfo": {"off": True, "person": True}} if e["tool"] == "pi" else {}
    task = s["task"] if s else None
    worker, wish = env.get("SHARE_INFO_TASK", ""), env.get("SHARE_INFO_PLAN", "")      # share-info work · plan 이 띄운 세션
    if kind == "start" and worker and not task:
        task = task_id(worker)
        Desk(prj).link(sid, task)
    if kind == "start" and s is None and e.get("parent"):             # /fork, /clone, pi --fork 로 갈라져 나온 새 세션
        task = _forked(prj, f"{e['tool']}:{e['parent']}")
        if task:
            Desk(prj).link(sid, task)
    if kind in ("tool", "toolfail"):
        started = _started(payload, e)
        if started:
            Desk(prj).link(sid, started)
            common.link(prj, sid, started)
            task = started
    if s and s["ended"] and kind not in ("start", "prompt"):
        prj.db.execute("UPDATE sessions SET last=max(last,?) WHERE id=?", (t, sid))     # 끝난 뒤 늦게 온 기록이 세션을 다시 열지 않게
    else:
        prj.db.execute("UPDATE sessions SET last=max(last,?), last_kind=?, ended=?, error=?, transcript=COALESCE(?, transcript) WHERE id=?",
                       (t, kind, int(kind == "end"), int(kind == "stopfail"), e.get("transcript"), sid))
    e["program"] = bool(worker or wish or e.get("untyped") or by_agent(e["tool"], env))      # 프로그램이 넣은 글은 사람의 말로 치지 않는다
    row = to_log(e, prj.root, t)
    if row and kind == "prompt" and not late:
        row["head"] = prj.head()                                   # 이 뒤에 생긴 커밋만 이 세션의 것으로 본다
    tag = kind == "prompt" and not e["program"] and _TAG.match(e["text"])
    if row and not tag and not _record(prj, row, e, sid, task, t):
        return {}                                                  # 같은 일이 두 길로 왔다
    if kind in ("tool", "toolfail") and e.get("command"):
        with _apart():
            auto.commits(prj, sid, e["command"], e["ok"], t, task)
    ask = _nudge(prj, sid, task, t, e["tool"]) if kind == "stop" and not late and not e.get("again") else {}
    if kind == "stop" and not late and not ask:                    # 정리해 달라고 했으면 그 답까지 받은 뒤에 넣는다
        with _apart():
            auto.at_stop(prj, sid, e["tool"])
    if kind in ("start", "end", "stop") and team.on(prj):
        kicks.append(kind != "stop" or team.queued(prj))
    if e.get("reported") and not late and team.on(prj):              # 늦게 온 보고에는 지금 모습을 그때 것처럼 붙이지 않는다
        try:
            team.attach(prj, sid, task, e["reported"])
            if team.queued(prj):
                kicks.append(True)
        except Exception as ex:                                    # 확인 결과를 못 붙여도 보고와 기록은 그대로 간다
            failed(ex)
    told = ""
    if e.get("common"):
        try:
            told, go = common.after(prj, sid, e["tool"], task, e, t)
            if go:
                kicks.append(True)
        except Exception as ex:                                    # 공통 기록에 못 두어도 이 컴퓨터의 기록은 그대로 간다
            failed(ex)
    if kind == "start":
        prj.purge()
        prj.seen()
        pi = {"shareInfo": _pi(prj)} if e["tool"] == "pi" else {}
        if late:
            return pi                                              # 대화에 넣을 때가 지났다. 확장이 다시 묻는다
        more = f"\n## 나눌 요구 [사람]\n{clip(wish, 6000)}\n" if wish else ""
        old = common.at_start(prj) + team.at_start(prj, sid)
        return {**_context(brief.session(prj, sid, task, room=len(old)) + old + more, "SessionStart", e["tool"]), **pi}
    if tag:
        said = remember(prj, tag.group(2), tag.group(3).strip(), e["tool"], sid, t if late else "")
        if team.queued(prj):
            kicks.append(True)
        if e.get("event_id"):
            prj.log("noted", {"eid": e["event_id"]}, session=sid, t=t)
        return {**_context(said, "UserPromptSubmit", e["tool"]), "systemMessage": said}
    if late:
        return {}
    if told:
        return _context(told, "PostToolUseFailure" if kind == "toolfail" else "PostToolUse", e["tool"])
    if kind == "tool" and (e.get("files") or e.get("seen")):
        files = (row or {}).get("files") or [relative(f, prj.root, e["cwd"]) for f in e.get("seen") or []]
        got = [x for x in (_lesson(prj, sid, files) if e.get("files") else "", team.tried_on(prj, sid, files, bool(e.get("files"))), team.for_files(prj, sid, files)) if x]
        return _context("\n\n".join(got), "PostToolUse", e["tool"]) if got else {}
    if kind == "prompt" and row and "by" not in row:              # 사람이 친 요청에만
        with _apart():
            if got := recall.related(prj, sid, e["text"]):
                return _context(got, "UserPromptSubmit", e["tool"])
        return {}
    return ask


@contextlib.contextmanager
def _apart() -> Iterator[None]:
    """덤으로 하는 일이 안 돼도 이 컴퓨터의 기록은 그대로 간다."""
    try:
        yield
    except Exception as ex:
        failed(ex)


def _record(prj: Project, row: dict[str, Any], e: dict[str, Any], sid: str, task: int | None, t: str) -> bool:
    """한 줄 적는다. 도구 실행에는 번호가 있어, 훅이 두 곳에 있어 같은 일이 두 번 와도 한 번만 남는다."""
    kind = row.pop("e")
    data = {k: v for k, v in row.items() if k != "t" and v is not None} | {k: v for k, v in (("call", e.get("call")), ("eid", e.get("event_id"))) if v}
    with prj.tx():
        if e.get("call") and not e.get("event_id"):                # 번호를 되풀이해 쓰는 모델 서버도 있어, 내용까지 같고 방금 온 것만 겹친 것으로 본다
            old = prj.one("SELECT data FROM events WHERE session=? AND kind=? AND t>? AND instr(data, ?) ORDER BY n DESC LIMIT 1", sid, kind, ago(seconds=60), f'"call": {json.dumps(e["call"], ensure_ascii=False)}')
            if old and json.loads(old["data"]) == json.loads(json.dumps(data)):
                return False
        prj.log(kind, data, session=sid, task=task, t=t)
    return True


def _pi(prj: Project) -> dict[str, Any]:
    """pi 확장에게: 이 저장소는 켜져 있고, MCP 서버는 이렇게 띄운다."""
    from .install import server
    got = server(prj, team=False, vscode=False)
    return {"id": prj.id, "mcp": {"command": got["command"], "args": got["args"]} if prj.info["pi"].get("mcp", True) else None}


def _forked(prj: Project, parent: str) -> int | None:
    """작업을 잡은 세션이 갈라져 나왔으면 새 세션이 그 작업을 잇는다. 그새 다른 세션이 가져갔으면 잇지 않는다."""
    r = prj.one("SELECT id FROM tasks WHERE session=? AND closed IS NULL AND dropped=0 ORDER BY active DESC", parent)
    return int(r["id"]) if r else None


def _elsewhere(prj: Project, e: dict[str, Any]) -> bool:
    """pi 가 서버의 파일을 고친다고 했는데 PC 의 파일이 바뀌었다. 서버의 같은 파일이 그 내용이면 폴더를 붙여 쓰는 것이라 괜찮다."""
    for f in e.get("files") or []:
        try:
            if hashlib.sha256(Path(f).read_bytes()).hexdigest() != e["local_sha"]:
                return True
        except OSError:
            return True
    return False


def _stop_recording(prj: Project, sid: str, e: dict[str, Any], t: str) -> dict[str, Any]:
    """기록하는 곳과 고치는 곳이 다르다. 다른 프로젝트의 일이 섞이지 않게 이 세션을 멈춘다 (private=2)."""
    prj.log("elsewhere", {"eid": e["event_id"]} if e.get("event_id") else {}, session=sid, t=t)
    prj.db.execute("UPDATE sessions SET private=2, last=? WHERE id=?", (t, sid))
    if kind_remote := bool(e.get("local_sha")):
        why = "pi 가 서버가 아니라 이 PC 의 파일을 고쳤습니다. 서버의 기록에 섞이지 않게 이 세션의 기록을 멈췄습니다. SSH 확장이 켜져 있는지 보세요."
    else:
        why = "pi 의 도구가 이 컴퓨터가 아닌 곳의 파일을 고칩니다. 이 프로젝트의 기록에 섞이지 않게 이 세션의 기록을 멈췄습니다. 서버의 기록에 남기려면 이 폴더에서 `share-info pi --ssh 사용자@서버:/경로` 를 한 번 실행하고 pi 를 다시 여세요."
    tail = "" if kind_remote else " 이 컴퓨터의 share-info 로 확인하면 다른 코드를 확인하게 되니 work_verify 를 쓰지 마세요."
    return {"additionalContext": why + tail, "systemMessage": why, "shareInfo": {"off": True}}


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


def remember(prj: Project, what: str, body: str, tool: str, sid: str = "", late: str = "") -> str:
    """사용자가 '지식: …' '결정: …' 으로 시작한 글은 에이전트를 거치지 않고 사람의 것으로 적는다.
    late 는 끊겼다가 늦게 온 글을 친 때. 그 뒤에 같은 주제를 다시 정했으면 옛 글로 덮지 않고 제안으로 둔다."""
    topic, sep, rest = body.partition(" = ") if "\n" not in body.split(" = ")[0] else ("", "", "")
    newer = late and any(k["decided"] and k["decided"] > late and " ".join(k["topic"].split()).lower() == " ".join(topic.split()).lower() for k in knowledge.confirmed(prj)) if sep else False
    r = knowledge.add(prj, rest if sep else body, by="agent" if newer else "person", topic=topic if sep else "", kind="decision" if what == "결정" else "knowledge", tool=tool)
    if what == "결정" and sid:                                     # 팀 서버로는 AI 를 거치지 않고 이 글이 그대로 간다
        text = rest if sep else body
        m = _WHY.search(text)
        d = {"topic": r["topic"], "what": clip(text[: m.start()] if m and m.start() else text, 1000), "why": clip(m[1], 1500) if m and m.start() else ""}
        prj.log("decided", d, session=sid)
        common.decided(prj, sid, tool, **d, t=late)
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


def _nudge(prj: Project, sid: str, task: int | None, t: str, tool: str = "") -> dict[str, Any]:
    """고친 파일이 쌓였는데 적은 것이 없으면, 끝내기 전에 한 번만 적어 달라고 한다. 자동 요약을 켰으면 답 끝에 표지로 정리해 달라고 한다(규칙은 표지가 붙은 줄만 읽는다)."""
    cfg = prj.config()
    if not cfg["nudge"]:
        return {}
    last = prj.one("SELECT max(t) FROM events WHERE session=? AND kind IN ('nudge','recorded')", sid)[0] or ""       # type: ignore[index]
    if task:
        last = max(last, prj.one("SELECT max(t) FROM notes WHERE task=?", task)[0] or "")            # type: ignore[index]
    files: set[str] = set()
    for e in prj.all("SELECT data FROM events WHERE session=? AND kind='edit' AND t>?", sid, last):
        d = json.loads(e["data"])
        files.update(d.get("files") or [] if d.get("ok") is not False else [])
    summing = bool(auto.since(prj))
    made = summing and not last and prj.one("SELECT 1 FROM events WHERE session=? AND kind='made'", sid)       # 커밋까지 했으면 파일이 적어도, 세션에 한 번만
    if len(files) < int(cfg["nudge_edits"]) and not made or summing and auto.told(prj, sid, tool, last):
        return {}
    prj.log("nudge", {"files": len(files)}, session=sid, task=task, t=t)
    if summing:
        return {"decision": "block", "reason": f"{f'파일 {len(files)}개를 고쳤지만' if files else '커밋했지만'} 업무 이력에 남을 정리가 답에 없습니다. 파일을 더 고치지 말고, 아래 표지로 시작하는 줄로 이번에 한 것을 짧게 적고 끝내세요. "
                "한 줄에 하나씩, 실제로 한 것만 적고, 해당하는 것이 없는 표지는 빼세요. 정한 까닭을 모르면 이유를 지어내지 마세요. 이미 적었으면 그대로 끝내세요.\n"
                "한 일: …\n정한 것: …\n이유: …\n안 된 것: … (이유: …)\n막힘: …\n남은 일: …"}
    c = cli_name()
    if task:
        ask = f"T-{task} 에 한 일과 남은 일이 적혀 있지 않습니다. `work_note` 로 progress 와 next 를 적고, 끝났으면 `work_verify` 를 부르세요 (셸: `{c} note T-{task} …`, `{c} verify T-{task}`)."
    else:
        ask = f"어느 작업인지 정하지 않았습니다. `work_start` 로 작업을 잡고 `work_note` 로 한 일과 남은 일을 적으세요 (셸: `{c} start \"제목\"`)."
    if common.since(prj):
        ask += " 적지 않은 내용은 팀 서버에도 모이지 않아 다른 컴퓨터의 AI 가 이어받지 못합니다."
    return {"decision": "block", "reason": f"파일 {len(files)}개를 고쳤지만 {ask} 확인하지 못한 것은 확인하지 못했다고 적고 끝내세요."}


def passing(ex: Exception) -> bool:
    """지금 못 적었을 뿐, 두었다가 다시 보내면 적힐 수 있나 (잠김, 가득 찬 디스크, 망가진 파일, 옛 판). 아니면 이 글이 문제라 다시 보내도 같다."""
    if isinstance(ex, sqlite3.Error):
        return not isinstance(ex, (sqlite3.DataError, sqlite3.IntegrityError, sqlite3.InterfaceError, sqlite3.ProgrammingError))
    return isinstance(ex, (OSError, MemoryError, Refused))


def answer(p: Any) -> dict[str, Any]:
    try:
        return run(p) if isinstance(p, dict) else {}
    except Exception as ex:
        failed(ex)
        return {"error": clip(f"{type(ex).__name__}: {ex}", 200), "retry": passing(ex)}


def serve() -> int:
    """pi 확장이 띄워 두고 한 줄에 하나씩 묻는다. 답도 한 줄. SSH 로 붙어 있을 때 일마다 새로 접속하지 않게."""
    for raw in sys.stdin.buffer:
        try:
            p = json.loads(raw.decode("utf-8"))
        except ValueError:
            p = None                                     # 끊기며 잘린 줄. 확장은 답이 없는 것을 다시 보낸다
        out = answer(p)
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
    return 0


def mask() -> int:
    """pi 확장이 연결이 끊겨 PC 의 파일에 두기 전에. 글이 들어가는 칸의 비밀값을 가린다."""
    for raw in sys.stdin.buffer:
        p = json.loads(raw.decode("utf-8"))
        for d, k in ((p, "prompt"), (p, "last_assistant_message"), (p, "tool_result"), (p, "error"), (p.get("tool_input"), "command")):
            if isinstance(d, dict) and isinstance(d.get(k), str):
                d[k] = secrets(d[k])
        sys.stdout.buffer.write(json.dumps(p, ensure_ascii=False).encode("utf-8") + b"\n")
    return 0


def failed(ex: Exception) -> None:
    try:
        home().mkdir(parents=True, exist_ok=True)
        with open(home() / "errors.log", "a", encoding="utf-8") as f:
            f.write(f"{now()} {type(ex).__name__}: {clip(str(ex), 300)}\n")
    except OSError:
        pass


def main(event: str = "") -> int:
    if event in ("serve", "mask"):
        return serve() if event == "serve" else mask()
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
