"""훅 입력(도구마다 다름)을 같은 모양으로 바꾼다.

Claude Code 2.1 과 Copilot CLI 1.0 의 입력은 실제로 받아 본 모양이고, VS Code 는 공식 문서의 모양이다.
알 수 없으면 None 으로 두고 성공으로 치지 않는다.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

from .redact import clip

EVENTS = {
    "sessionstart": "start", "userpromptsubmit": "prompt", "userpromptsubmitted": "prompt",
    "posttooluse": "tool", "posttoolusefailure": "toolfail", "stop": "stop", "agentstop": "stop",
    "stopfailure": "stopfail", "precompact": "compact", "sessionend": "end",
}
EDIT = {"write", "edit", "multiedit", "notebookedit", "create", "str_replace", "str_replace_editor", "apply_patch",
        "create_file", "replace_string_in_file", "multi_replace_string_in_file", "insert_edit_into_file", "edit_notebook_file"}
SHELL = {"bash", "powershell", "shell", "run_in_terminal", "runinterminal", "execute"}
_PATH_KEYS = ("file_path", "filePath", "path", "notebook_path")
_PATCH = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)
_EXIT = re.compile(r"exit(?:ed)?(?: with)?(?: exit)? code:? (-?\d+)", re.I)
# 저장소를 확인하는 명령 (시험·정적 검사·빌드)
CHECK = re.compile(r"(?<![\w\-./])(?:pytest|unittest|tox|nox|ruff|mypy|flake8|pylint|eslint|tsc|jest|vitest|playwright test|ctest"
                   r"|(?:npm|pnpm|yarn)(?: run)? (?:test|build|lint|typecheck)|(?:go|cargo|dotnet|mvn|gradle|make) (?:test|check|build|verify))(?![\w\-])")


def pick(d: Mapping[str, Any], *names: str) -> Any:
    return next((d[n] for n in names if d.get(n) not in (None, "")), None)


def tool_of(p: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """입력 모양을 먼저 본다. Claude Code 터미널에서 Copilot 을 띄우면 환경 변수는 둘 다 있다."""
    if "timestamp" in p:
        return "copilot-cli" if env.get("COPILOT_CLI") else "copilot-vscode"
    return "claude-code"


def normalize(p: Mapping[str, Any], env: Mapping[str, str] | None = None, event: str = "") -> dict[str, Any] | None:
    env = os.environ if env is None else env
    kind = EVENTS.get(str(event or pick(p, "hook_event_name", "hookEventName") or "").replace("_", "").lower())
    sid = pick(p, "session_id", "sessionId")
    if not kind or not sid:
        return None
    # 하위 에이전트의 시작·끝은 이 세션의 끝이 아니다
    if p.get("agent_id") and kind in ("start", "stop", "end"):
        return None
    out: dict[str, Any] = {"kind": kind, "sid": str(sid), "tool": tool_of(p, env), "cwd": str(p.get("cwd") or os.getcwd())}
    if kind == "start":
        out.update(source=p.get("source"), model=p.get("model"))
    elif kind == "prompt":
        out["text"] = str(p.get("prompt") or "")
    elif kind in ("tool", "toolfail"):
        out.update(_tool(p, failed=kind == "toolfail"))
    elif kind == "stop":
        # Copilot 은 답을 주지 않고, 대화 파일에도 이 순간에는 아직 안 적혀 있을 수 있다. 자리만 적고 읽을 때 찾는다
        out["text"] = pick(p, "last_assistant_message") or ""
        out["transcript"] = pick(p, "transcript_path", "transcriptPath")
        out["again"] = bool(p.get("stop_hook_active"))
    elif kind == "stopfail":
        out["text"] = f"오류로 멈춤: {pick(p, 'error') or '이유 모름'}"
    elif kind == "end":
        out["reason"] = p.get("reason")
    return out


def _tool(p: Mapping[str, Any], failed: bool) -> dict[str, Any]:
    name = str(pick(p, "tool_name", "toolName") or "")
    args = pick(p, "tool_input", "toolArgs")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"input": args}
    args = args if isinstance(args, dict) else {}
    base = name.lower().rsplit(".", 1)[-1]
    result = pick(p, "tool_response", "tool_result", "toolResult")
    out: dict[str, Any] = {"name": name, "ok": _ok(result, p, failed, base in SHELL)}
    patch = next((v for v in args.values() if isinstance(v, str) and "*** Begin Patch" in v), "")
    if base in EDIT or patch:
        if str(args.get("command")) == "view":          # str_replace_editor 의 읽기
            return out
        files = _PATCH.findall(patch) or [str(v) for v in [pick(args, *_PATH_KEYS)] if v]
        files += [str(r[k]) for r in args.get("replacements") or [] if isinstance(r, dict) for k in _PATH_KEYS if r.get(k)]
        out["files"] = list(dict.fromkeys(files))
    elif base in SHELL and args.get("command"):
        out["command"] = str(args["command"])
    return out


def _ok(result: Any, p: Mapping[str, Any], failed: bool, shell: bool) -> bool | None:
    if failed:
        return False
    if "tool_response" in p and "timestamp" not in p:    # Claude Code: 실패는 PostToolUseFailure 로 따로 온다
        return not (isinstance(result, dict) and result.get("interrupted"))
    text = result if isinstance(result, str) else ""
    if isinstance(result, dict):
        kind = pick(result, "result_type", "resultType")
        if kind and kind != "success":
            return False
        text = str(pick(result, "text_result_for_llm", "textResultForLlm") or "")
        if not shell:
            return True if kind else None
    # Copilot 은 명령이 실패해도 success 라고 보낸다. 결과 끝의 종료 코드를 봐야 한다
    codes = _EXIT.findall(text[-400:])
    return codes[-1] == "0" if codes else None


def last_answer(path: str | None, tail: int = 400_000) -> str:
    """대화 파일 끝에서 마지막 답 글을 찾는다. 그 뒤에 요청이나 도구 실행이 있으면 옛 답이므로 쓰지 않는다.
    공개된 형식이 아니라 바뀔 수 있다. 못 읽으면 빈 글."""
    if not path:
        return ""
    try:
        with open(Path(path).expanduser(), "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        kind = e.get("type") if isinstance(e, dict) else ""
        if kind in ("user.message", "tool.execution_complete"):
            return ""
        if kind != "assistant.message":
            continue
        c = e["data"].get("content") if isinstance(e.get("data"), dict) else ""
        return c if isinstance(c, str) else ""
    return ""


def relative(path: str, root: Path, cwd: str) -> str:
    """저장소 기준 경로. 저장소 밖이면 파일 이름만 남긴다."""
    p = Path(path)
    p = p if p.is_absolute() else Path(cwd) / p
    for r, q in ((root, p), (root.resolve(), p.resolve())):
        try:
            return q.relative_to(r).as_posix()
        except ValueError:
            continue
    return f"(저장소 밖) {p.name}"


def to_log(e: dict[str, Any], root: Path, t: str) -> dict[str, Any] | None:
    """기록할 한 줄. 파일 내용·도구 결과 원문은 남기지 않는다."""
    k = e["kind"]
    if k == "start":
        return {"t": t, "e": "start", "tool": e["tool"], "sid": e["sid"], "source": e.get("source"), "model": e.get("model")}
    if k == "prompt":
        return {"t": t, "e": "prompt", "text": clip(e["text"], 1500)}
    if k in ("tool", "toolfail"):
        if e.get("files"):
            files = [f for f in (relative(f, root, e["cwd"]) for f in e["files"]) if f]
            return {"t": t, "e": "edit", "files": files, "ok": e["ok"]} if files else None
        if e.get("command"):
            return {"t": t, "e": "cmd", "cmd": clip(e["command"], 300), "ok": e["ok"], "check": bool(CHECK.search(e["command"]))}
        return None                                      # 읽기·검색은 남기지 않는다
    if k in ("stop", "stopfail"):
        line = {"t": t, "e": "stop", "text": clip(e.get("text") or "", 2000), "error": k == "stopfail"}
        return line if line["text"] or not e.get("transcript") else {**line, "transcript": e["transcript"]}
    if k == "end":
        return {"t": t, "e": "end", "reason": e.get("reason")}
    return {"t": t, "e": k}
