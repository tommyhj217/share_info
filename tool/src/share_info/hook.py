"""Claude Code · Copilot 이 부르는 훅과 pi 확장이 묻는 곳. 무엇을 남길지는 모두 여기서 정한다. 실패해도 작업을 막지 않는다."""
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

from . import auto, brief, link, recall
from .events import by_agent, is_local, normalize, relative, to_log
from .redact import clip, secrets
from .store import Project, Refused, ago, home, now, repo_root, unreadable

# VS Code 확장은 열어 둔 파일 정보를 메시지 앞에 붙인다
_TAG = re.compile(r"\s*(?:<(ide_\w+)>.*?</\1>\s*)*(지식|결정)\s*:\s*(\S.*)", re.S)
_WHY = re.compile(r"[\s,.;]*(?:(?:이유|까닭)\s*(?:[:=]\s*|[는은]\s*[:=]?\s+)|왜냐하면\s+)(\S.*)", re.S)
_OFF = re.compile(r"\s*기록\s*(?:중지|하지\s*마)\s*[.!]?\s*$")
_ASK = "프로젝트 위키에 남을 정리가 답에 없습니다. 파일을 더 고치지 말고"
# 사용자가 무엇을 정하는 말. 정리해 달라고 한 번 부탁할지를 고르는 데만 쓴다
_CHOSE = re.compile(r"하자|합시다|기로\s*(?:해|했|하)|쓰자|쓰지\s*말|말고|대신|정했|결정|채택|걸로\s*(?:해|하|가)|\b(?:let'?s|go with|instead|decided?|don'?t use)\b", re.I)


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
        return {}                                        # 켜지 않은 저장소에서는 아무것도 남기지 않는다
    if e["tool"] == "pi" and not prj.info.get("pi"):
        return {}                                        # 확장은 사용자 폴더에 하나뿐이라, 켤지는 프로젝트마다 여기서 가른다
    if e["kind"] == "end" and payload.get("to") and (other := Project.open(payload["to"])) and other.id == prj.id:
        return {}                                        # 같은 프로젝트 안에서 폴더만 바꿨다
    later: list[int] = []
    with prj.tx():                                       # 다 적거나 하나도 적지 않는다. 다시 보낸 것이 겹치거나 반만 남지 않게
        out = _run(prj, payload, env, e, later)
    if later:                                            # 따로 뜨는 프로그램이 방금 적은 것을 볼 수 있게 적은 뒤에
        link.kick()
    return out


def _run(prj: Project, payload: Mapping[str, Any], env: Mapping[str, str], e: dict[str, Any], kicks: list[int]) -> dict[str, Any]:
    sid, kind, late = f"{e['tool']}:{e['sid']}", e["kind"], bool(e.get("late"))
    t = ago(seconds=e["age"]) if e.get("age") else now()  # 끊겼다가 늦게 온 것은 그 일이 있던 때로
    s = prj.one("SELECT * FROM sessions WHERE id=?", sid)
    if s and s["private"] and kind != "end":
        for n in e.get("saved") or []:                     # 기록을 끈 세션에서 도구로 적은 것
            prj.db.execute("DELETE FROM events WHERE n=? AND kind='item' AND session LIKE 'mcp:%'", (n,))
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
        text = "" if e["source"] in ("reload", "moved") else brief.start(prj, sid)
        return {**(_context(text, "SessionStart", e["tool"]) if text else {}), "shareInfo": _pi(prj)}
    if kind == "prompt" and _ASK in e["text"] and prj.one("SELECT 1 FROM events WHERE session=? AND kind='nudge'", sid):
        return {}                                                  # Copilot 은 우리가 끝내기 전에 한 부탁을 사용자가 보낸 글처럼 다시 알린다
    if kind == "prompt" and _OFF.match(e["text"]):
        prj.db.execute("UPDATE sessions SET private=1, last=max(last,?) WHERE id=?", (t, sid))
        if e["tool"] == "pi":
            return {"shareInfo": {"off": True, "person": True}}
        said = "이 세션의 기록을 멈췄습니다." + (" 이미 서버로 간 것은 웹에서 지울 수 있습니다." if s and str(s["number"]).startswith("S-") else "")
        return {**_context(said, "UserPromptSubmit", e["tool"]), "systemMessage": said}
    if s and s["ended"] and kind not in ("start", "prompt"):
        prj.db.execute("UPDATE sessions SET last=max(last,?) WHERE id=?", (t, sid))     # 끝난 뒤 늦게 온 기록이 세션을 다시 열지 않게
    else:
        prj.db.execute("UPDATE sessions SET last=max(last,?), last_kind=?, ended=?, error=?, transcript=COALESCE(?, transcript) WHERE id=?",
                       (t, kind, int(kind == "end"), int(kind == "stopfail"), e.get("transcript"), sid))
    e["program"] = bool(e.get("untyped") or by_agent(e["tool"], env))      # 프로그램이 넣은 글은 사람의 말로 치지 않는다
    row = to_log(e, prj.root, t)
    if row and kind == "prompt" and not late:
        row["head"] = prj.head()                                   # 이 뒤에 생긴 커밋만 이 세션의 것으로 본다
    if row and not _record(prj, row, e, sid, t):
        return {}                                                  # 같은 일이 두 길로 왔다
    if kind in ("tool", "toolfail") and e.get("command"):
        with _apart():
            auto.commits(prj, sid, e["command"], e["ok"], t)
    for n in e.get("saved") or []:                                 # record_save 로 적은 것을 이 세션의 것으로
        _adopt(prj, n, sid)
    ask = _nudge(prj, sid, t, e["tool"]) if kind == "stop" and not late and not e.get("again") else {}
    if kind in ("start", "end", "stop") and not ask and link.on(prj):      # 정리해 달라고 했으면 그 답까지 받은 뒤에 보낸다
        kicks.append(1)
    if kind == "start":
        prj.purge()
        prj.seen()
        pi = {"shareInfo": _pi(prj)} if e["tool"] == "pi" else {}
        return pi if late else {**_context(brief.start(prj, sid), "SessionStart", e["tool"]), **pi}      # 늦었으면 대화에 넣을 때가 지났다. 확장이 다시 묻는다
    tag = kind == "prompt" and not e["program"] and _TAG.match(e["text"])
    if tag:
        said = remember(prj, tag.group(2), tag.group(3).strip(), sid, t)
        return {**_context(said, "UserPromptSubmit", e["tool"]), "systemMessage": said}
    if late:
        return {}
    if kind == "tool" and (e.get("files") or e.get("seen")):
        with _apart():
            files = (row or {}).get("files") or [relative(f, prj.root, e["cwd"]) for f in e.get("seen") or []]
            if got := link.for_files(prj, sid, files):
                return _context(got, "PostToolUse", e["tool"])
    if kind == "prompt" and row and "by" not in row:              # 사람이 친 요청에만
        with _apart():
            if got := recall.related(prj, sid, e["text"]):
                return _context(got, "UserPromptSubmit", e["tool"])
    return ask


@contextlib.contextmanager
def _apart() -> Iterator[None]:
    """덤으로 하는 일이 안 돼도 이 컴퓨터의 기록은 그대로 간다."""
    try:
        yield
    except Exception as ex:
        failed(ex)


def _record(prj: Project, row: dict[str, Any], e: dict[str, Any], sid: str, t: str) -> bool:
    """한 줄 적는다. 도구 실행에는 번호가 있어, 훅이 두 곳에 있어 같은 일이 두 번 와도 한 번만 남는다."""
    kind = row.pop("e")
    data = {k: v for k, v in row.items() if k != "t" and v is not None} | {k: v for k, v in (("call", e.get("call")), ("eid", e.get("event_id"))) if v}
    with prj.tx():
        if e.get("call") and not e.get("event_id"):                # 번호를 되풀이해 쓰는 모델 서버도 있어, 내용까지 같고 방금 온 것만 겹친 것으로 본다
            old = prj.one("SELECT data FROM events WHERE session=? AND kind=? AND t>? AND instr(data, ?) ORDER BY n DESC LIMIT 1", sid, kind, ago(seconds=60), f'"call": {json.dumps(e["call"], ensure_ascii=False)}')
            if old and json.loads(old["data"]) == json.loads(json.dumps(data)):
                return False
        prj.log(kind, data, session=sid, t=t)
    return True


def _pi(prj: Project) -> dict[str, Any]:
    """pi 확장에게: 이 저장소는 켜져 있고, MCP 서버는 이렇게 띄운다."""
    from .install import server
    got = server(prj)
    return {"id": prj.id, "mcp": {"command": got["command"], "args": got["args"]} if prj.info["pi"].get("mcp", True) else None}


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
    tail = "" if kind_remote else " 이 컴퓨터의 share-info 도구에 적으면 다른 프로젝트의 기록이 되니 record_save 를 쓰지 마세요."
    return {"additionalContext": why + tail, "systemMessage": why, "shareInfo": {"off": True}}


def _adopt(prj: Project, n: int, sid: str) -> None:
    """MCP 서버는 제가 어느 세션에서 불렸는지 모른다. 그 결과를 본 훅이 제 세션에 잇는다."""
    r = prj.one("SELECT session FROM events WHERE n=? AND kind='item' AND session LIKE 'mcp:%'", n)
    if not r:
        return
    prj.db.execute("UPDATE events SET session=? WHERE n=?", (sid, n))
    prj.db.execute("DELETE FROM sessions WHERE id=? AND number='' AND NOT EXISTS(SELECT 1 FROM events WHERE session=?)", (r["session"], r["session"]))


def _context(text: str, event: str, tool: str) -> dict[str, Any]:
    nested = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
    # Copilot 은 맨 위 칸을, Claude Code 는 안쪽 칸을 읽는다
    return nested if tool == "claude-code" else {"additionalContext": text, **nested}


def remember(prj: Project, what: str, text: str, sid: str, t: str) -> str:
    """사용자가 '지식: …' '결정: …' 으로 시작한 글은 에이전트를 거치지 않고 사람의 것으로 적는다."""
    m = _WHY.search(text)
    body, why = (text[: m.start()], m[1]) if m and m.start() else (text, "")
    body, why = (clip(" ".join(x.split()), auto.ITEM) for x in (body, why))
    prj.log("item", {"kind": "decision" if what == "결정" else "fact", "text": body, "why": why, "person": True}, session=sid, t=t)
    return f"사용자가 정한 {what}을 적었습니다: {body}. 다음 세션도 받습니다."


def _nudge(prj: Project, sid: str, t: str, tool: str) -> dict[str, Any]:
    """남길 만한 일이 있었는데 적은 것이 없으면, 끝내기 전에 한 번만 정리해 달라고 한다. 규칙은 표지가 붙은 줄만 읽는다."""
    cfg = prj.config()
    if not cfg["nudge"]:
        return {}
    last = prj.one("SELECT max(t) FROM events WHERE session=? AND kind IN ('nudge','item')", sid)[0] or ""       # type: ignore[index]
    files: set[str] = set()
    for e in prj.all("SELECT data FROM events WHERE session=? AND kind='edit' AND t>?", sid, last):
        d = json.loads(e["data"])
        files.update(d.get("files") or [] if d.get("ok") is not False else [])
    first = not prj.one("SELECT 1 FROM events WHERE session=? AND kind='nudge'", sid)      # 커밋했거나 말로만 정한 것은 세션에 한 번만
    made = first and prj.one("SELECT 1 FROM events WHERE session=? AND kind='made' AND t>?", sid, last)
    chose = first and any(_CHOSE.search(json.loads(e["data"]).get("text") or "") and json.loads(e["data"]).get("by") != "program" for e in prj.all("SELECT data FROM events WHERE session=? AND kind='prompt' AND t>?", sid, last))
    if len(files) < int(cfg["nudge_edits"]) and not made and not chose or auto.told(prj, sid, tool, last):
        return {}
    prj.log("nudge", {"files": len(files)}, session=sid, t=t)
    did = f"파일 {len(files)}개를 고쳤지만" if files else "커밋했지만" if made else "사용자와 정한 것이 있어 보이지만"
    ask = {"decision": "block", "reason": f"{did} {_ASK}, 아래 표지로 시작하는 줄로 이번 일의 요점을 짧게 적고 끝내세요. "
            "다음에 이어받는 사람이 모르면 다시 헤맬 내용만, 한 줄에 하나씩 적으세요. 해당하는 것이 없는 표지는 빼고, 이유를 모르면 지어내지 마세요. 남길 것이 없으면 '남길 것 없음' 이라고만 적으세요.\n" + brief.LABELS}
    return {**ask, "hookSpecificOutput": {"hookEventName": "Stop", **ask}} if tool == "copilot-vscode" else ask      # VS Code 의 Local 은 안쪽 칸만 읽는다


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


def _parsed(raw: bytes) -> Any:
    """VS Code 의 Local 은 윈도우에서 훅을 옛 PowerShell 로 부른다. 거기를 거치면 UTF-8 이 아닌 글로 올 수 있다."""
    try:
        return json.loads(raw.decode("utf-8-sig") or "{}")
    except UnicodeDecodeError:
        return json.loads(raw.decode("cp949" if sys.platform == "win32" else "utf-8", "replace"))


def _elsewhere_too(p: Mapping[str, Any], event: str) -> bool:
    """같은 일이 다른 파일의 훅으로도 오나. VS Code 의 Local 은 `.github/hooks` 의 것만, 나머지는 `.claude` 의 것만 적는다."""
    from .install import LOCAL_HOOKS
    local = is_local(p, os.environ)
    if event == "local":
        return not local
    return local and bool(root := repo_root(str(p.get("cwd") or os.getcwd()))) and (root / LOCAL_HOOKS).is_file()


def main(event: str = "") -> int:
    if event in ("serve", "mask"):
        return serve() if event == "serve" else mask()
    try:
        payload = _parsed(sys.stdin.buffer.read())
        out = run(payload, event="" if event == "local" else event) if isinstance(payload, dict) and not _elsewhere_too(payload, event) else {}
    except Exception as ex:                              # 이유는 파일에 남긴다
        out = {}
        failed(ex)
    if out:
        sys.stdout.buffer.write(json.dumps(out).encode())          # 영문자만 쓴다. 중간의 셸이 한글을 다른 글자로 바꾸면 JSON 이 깨진다
        sys.stdout.buffer.flush()
    return 0
