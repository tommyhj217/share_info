"""훅 입력(도구마다 다름)을 같은 모양으로 바꾼다.

Claude Code 2.1 과 Copilot CLI 1.0 의 입력은 실제로 받아 본 모양이고, VS Code 는 공식 문서의 모양이다.
pi 의 것은 우리 확장(pi_extension.ts)이 만들어 준다.
알 수 없으면 None 으로 두고 성공으로 치지 않는다.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .redact import clip

LONG = 8000                      # 요청과 답 글을 이만큼까지 이 컴퓨터에 남긴다
EVENTS = {
    "sessionstart": "start", "userpromptsubmit": "prompt", "userpromptsubmitted": "prompt",
    "posttooluse": "tool", "posttoolusefailure": "toolfail", "stop": "stop", "agentstop": "stop",
    "stopfailure": "stopfail", "precompact": "compact", "sessionend": "end", "elsewhere": "elsewhere",
}
EDIT = {"write", "edit", "multiedit", "notebookedit", "create", "str_replace", "str_replace_editor", "apply_patch",
        "create_file", "replace_string_in_file", "multi_replace_string_in_file", "insert_edit_into_file", "edit_notebook_file"}
READ = {"read", "view", "read_file", "readfile", "notebookread"}
ASK = {"askuserquestion", "ask_user", "askuser", "ask_questions", "askquestions"}
SHELL = {"bash", "powershell", "shell", "run_in_terminal", "runinterminal", "execute"}
_PATH_KEYS = ("file_path", "filePath", "path", "notebook_path")
_PATCH = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.M)
_REPORT = re.compile(r'\\*"report\\*"\s*:\s*\\*"R-(\d{1,9})\\*"')      # 도구의 답이 글로 감싸여 오면 따옴표 앞에 \\ 가 붙는다
_EXIT = re.compile(r"exit(?:ed)?(?: with)?(?: exit)? code:? (-?\d+)", re.I)
# 저장소를 확인하는 명령 (시험·정적 검사·빌드)
CHECK = re.compile(r"(?<![\w\-./])(?:pytest|unittest|tox|nox|ruff|mypy|flake8|pylint|eslint|tsc|jest|vitest|playwright test|ctest"
                   r"|(?:npm|pnpm|yarn)(?: run)? (?:test|build|lint|typecheck)|(?:go|cargo|dotnet|mvn|gradle|make) (?:test|check|build|verify))(?![\w\-])")


_WRAP = re.compile(r"\s*(?:<(ide_\w+|system-reminder)>.*?</\1>\s*)+", re.S)      # 편집기나 도구가 사용자 글 앞에 붙인 것


def own_words(text: str) -> tuple[str, bool]:
    """(글, 사용자가 친 글인가). 백그라운드 일이 끝나 도구가 스스로 연 차례의 글은 <이름> 으로 시작한다."""
    m = _WRAP.match(text)
    rest = text[m.end():] if m else text
    return (rest, True) if rest.strip() and not re.match(r"\s*<[a-z][\w\-]*[ >]", rest) else (text, False)


def pick(d: Mapping[str, Any], *names: str) -> Any:
    return next((d[n] for n in names if d.get(n) not in (None, "")), None)


def tool_of(p: Mapping[str, Any], env: Mapping[str, str]) -> str:
    """입력 모양을 먼저 본다. Claude Code 터미널에서 Copilot 을 띄우면 환경 변수는 둘 다 있다."""
    if p.get("agent") == "pi":
        return "pi"
    if "timestamp" in p:
        return "copilot-cli" if env.get("COPILOT_CLI") else "copilot-vscode"
    return "claude-code"


def agent_here(env: Mapping[str, str]) -> str:
    """이 셸을 띄운 에이전트. 겹쳐 띄우면 환경 변수가 함께 남는데, AI_AGENT 는 나중에 띄운 쪽이 덮어쓴다."""
    if env.get("AI_AGENT") == "pi" and env.get("PI_CODING_AGENT"):
        return "pi"
    return "claude-code" if env.get("CLAUDECODE") else "copilot-cli" if env.get("COPILOT_CLI") else ""


def by_agent(tool: str, env: Mapping[str, str]) -> bool:
    """이 도구를 다른 에이전트가 셸에서 띄웠나. 그러면 요청 글은 사람이 친 것이 아니라 그 에이전트가 지은 것이다."""
    marks = {"claude-code": ("COPILOT_CLI", "PI_SESSION_ID"), "copilot-cli": ("CLAUDECODE", "PI_SESSION_ID")}      # pi 는 확장이 가려서 준다
    return any(env.get(k) for k in marks.get(tool, ()))


def normalize(p: Mapping[str, Any], env: Mapping[str, str] | None = None, event: str = "") -> dict[str, Any] | None:
    env = os.environ if env is None else env
    kind = EVENTS.get(str(event or pick(p, "hook_event_name", "hookEventName") or "").replace("_", "").lower())
    sid = pick(p, "session_id", "sessionId")
    if not kind or not sid:
        return None
    # 하위 에이전트의 시작·끝은 이 세션의 끝이 아니다
    if p.get("agent_id") and kind in ("start", "stop", "end"):
        return None
    out: dict[str, Any] = {"kind": kind, "sid": str(sid), "tool": tool_of(p, env), "cwd": str(p.get("cwd") or os.getcwd()), "transcript": pick(p, "transcript_path", "transcriptPath")}
    age = p.get("age")
    out.update(event_id=str(p.get("event_id") or ""), late=p.get("late") is True, age=min(age, 90 * 86_400_000) / 1000 if isinstance(age, (int, float)) and age > 1000 else 0, local_sha=str(p.get("local_sha") or ""))
    if kind == "start":
        out.update(source=p.get("source"), model=p.get("model"), parent=p.get("parent_session"))
    elif kind == "prompt":
        out["text"] = str(p.get("prompt") or "")
        out["untyped"] = p.get("untyped") is True
    elif kind in ("tool", "toolfail"):
        out.update(_tool(p, failed=kind == "toolfail"), call=str(pick(p, "tool_use_id", "toolUseId", "tool_call_id", "toolCallId") or ""))
    elif kind == "elsewhere":
        out.update(files=[str(f) for f in p.get("files") or []])
    elif kind == "stop":
        # Copilot 은 답을 주지 않고, 대화 파일에도 이 순간에는 아직 안 적혀 있을 수 있다. 자리만 적고 읽을 때 찾는다
        out["text"] = pick(p, "last_assistant_message") or ""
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
            out["seen"] = [str(v) for v in [pick(args, *_PATH_KEYS)] if v]
            return out
        files = _PATCH.findall(patch) or [str(v) for v in [pick(args, *_PATH_KEYS)] if v]
        files += [str(r[k]) for r in args.get("replacements") or [] if isinstance(r, dict) for k in _PATH_KEYS if r.get(k)]
        out["files"] = list(dict.fromkeys(files))
    elif base in SHELL and args.get("command"):
        out["command"] = str(args["command"])
        if args.get("run_in_background") or args.get("isBackground") or args.get("mode") == "async" or isinstance(result, dict) and pick(result, "backgroundTaskId", "background_task_id"):
            out["ok"] = None                             # 뒤에서 도는 중이라 아직 결과가 없다
    elif base in READ:
        out["seen"] = [str(v) for v in [pick(args, *_PATH_KEYS)] if v]
    elif base in ASK:
        out["asked"] = _asked(args, result)
    elif m := re.search(r"(?:^|[_\-.])(record_save|work_open)$", base):      # 팀 서버의 공통 기록 (common.py)
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False) if result else str(pick(p, "error") or "")
        out.update(common=m[1], args=args, answer=text, stopped=p.get("is_interrupt") is True)
    elif base.endswith("task_report") and args.get("kind") == "done" and out["ok"] is not False:
        m = _REPORT.search(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
        if m:
            out["reported"] = int(m[1])                  # 팀 서버의 할 일을 '다 했다' 고 한 보고
    return out


def _asked(args: dict[str, Any], result: Any) -> list[dict[str, Any]]:
    """AI 가 보기를 내고 사용자가 고른 것. 보기에 있는 답이면 pick, 직접 적은 답이면 own.
    Claude Code 의 모양만 문서로 확인했다. 다른 모양이면 누구의 말인지 정하지 않는다 (unknown)."""
    d = result if isinstance(result, dict) else {}
    answers = next((x["answers"] for x in (d, args) if isinstance(x.get("answers"), dict)), {})
    out = []
    for q in args.get("questions") or [args]:
        if not isinstance(q, dict) or not (text := str(pick(q, "question", "prompt", "message") or "")):
            continue
        opts = [o if isinstance(o, dict) else {"label": o} for o in q.get("options") or q.get("choices") or []]
        labels = [str(o.get("label") or "").strip() for o in opts]
        a = answers.get(text)
        given = [str(x).strip() for x in (a if isinstance(a, list) else [a]) if x not in (None, "")]
        whole = ", ".join(given)
        if given and all(g in labels for g in given) or whole and _joined(whole, labels):
            by = "pick"
        elif given:
            by = "own"
        else:
            by, whole = "unknown", result if isinstance(result, str) else str(pick(d, "response", "text_result_for_llm", "textResultForLlm") or "")
        out.append({"q": text, "options": [": ".join(filter(None, (x, str(o.get("description") or "")))) for x, o in zip(labels, opts)], "a": whole, "by": by})
    return out


def _joined(text: str, labels: list[str]) -> bool:
    """여러 개를 골라 쉼표로 이어 온 답. 보기 이름 안에 쉼표가 있어도 된다."""
    for x in sorted(filter(None, labels), key=len, reverse=True):
        text = text.replace(x, "")
    return not text.strip(", ")


def _ok(result: Any, p: Mapping[str, Any], failed: bool, shell: bool) -> bool | None:
    if failed:
        return False
    if p.get("agent") == "pi":
        code, text = p.get("exit_code"), result if isinstance(result, str) else ""
        if shell and p.get("is_error") and not isinstance(code, int) and re.search(r"Command (?:aborted|timed out|terminated without)", text[-400:]):
            return None                                  # 끝까지 돌지 않아 결과를 모른다
        return code == 0 if isinstance(code, int) else not p.get("is_error")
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


def copilot_answers(path: str | None, since: str = "", until: str = "") -> list[tuple[str, str]]:
    """대화 파일에서 (시각, AI 의 답 글). 공개된 형식이 아니라 바뀔 수 있다. 못 읽으면 빈 목록."""
    out: list[tuple[str, str]] = []
    try:
        with open(Path(str(path)).expanduser(), encoding="utf-8", errors="replace") as f:
            for row in f:
                if "assistant.message" not in row:
                    continue
                try:
                    e = json.loads(row)
                    t = datetime.fromisoformat(str(e["timestamp"]).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat(timespec="milliseconds")
                    text = e["data"].get("content") if e.get("type") == "assistant.message" else ""
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if isinstance(text, str) and text.strip() and t > since and (not until or t <= until):
                    out.append((t, clip(text, LONG)))
    except OSError:
        pass
    return out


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


_LEAD = re.compile(r"\w+=\S*|--?[\w\-]+(?:=\S+)?|\d+[smh]?|(?:\S*[/\\])?python[\d.]*(?:\.exe)?|py|uv|uvx|poetry|pipenv|hatch|pdm|run|npx|bunx|pnpm|yarn|exec|env|time|timeout|nohup|nice|sudo|call|command|coverage|xvfb-run")      # 확인 앞에 올 수 있는 낱말
_CALM = re.compile(r"\s*(?:cd|pushd|export|set|source|\.|\w+=\S*)(?:\s|$)")       # 이것이 실패해 멈추는 일은 드물다
_IDLE = {"--version", "--help", "-h", "--collect-only", "--co", "--fixtures", "--markers", "--setup-plan", "--listTests", "--list-tests", "--list"}      # 아무것도 시험하지 않는다
_PICK = ("-k", "-m", "--lf", "--last-failed", "--ignore", "--deselect")


def _bare(command: str) -> str:
    """따옴표 안의 글과 heredoc 을 지운 명령. 커밋 글의 'pytest 통과' 를 돌린 것으로 읽지 않게."""
    s = re.sub(r"<<-?\s*(['\"]?)(\w+)\1.*?(?:\n[ \t]*\2(?=\s|$)|\Z)", " ", command, flags=re.S)

    def keep(m: re.Match[str]) -> str:
        x = m[0][1:-1]
        return "python" if re.search(r"(?:^|[/\\])python[\d.]*(?:\.exe)?$", x) else x if re.fullmatch(r"[\w./\-=]+", x) else "글"
    return re.sub(r'"(?:\\.|[^"\\])*"|\'[^\']*\'', keep, s)


def outcome(command: str, ok: bool | None) -> tuple[list[tuple[str, bool]], str]:
    """([(돌린 확인, 골라서 돌렸나)], 결과). 셸이 준 성공은 명령 전체의 것이라, 확인의 결과라고 할 수 있을 때만 통과나 실패로 적는다.
    'pytest | tail' 과 'pytest || true' 는 시험이 실패해도 성공으로 끝나고, 'grep pytest 파일' 은 확인이 아니다."""
    bare = _bare(command[:20_000])
    if "'" in bare or '"' in bare:                                 # 어디까지가 글인지 모른다
        return [], "unknown"
    parts = re.split(r"(\|\||&&|[|;&\n])", re.sub(r"&>>?\s*\S+|\d?>>?\s*&?\s*\S+", " ", bare))      # 출력을 돌리는 것은 결과를 바꾸지 않는다
    while len(parts) > 2 and not parts[-1].strip() and parts[-2] in ";\n":
        parts = parts[:-2]
    texts, ops = parts[::2], parts[1::2]
    ran: list[tuple[int, str, bool]] = []
    for n, x in enumerate(texts):
        for m in CHECK.finditer(x):
            lead, rest = x[: m.start()], x[m.end():].split()
            if lead and not lead[-1].isspace() or not all(map(_LEAD.fullmatch, lead.split())):
                continue
            if not _IDLE & set(rest):
                ran.append((n, m[0], bool(re.search("test|jest", m[0])) and any(w.startswith(_PICK) or not w.startswith("-") and not w.isdigit() and w not in (".", "./...") for w in rest)))
            break
    if not ran:
        return [], "unknown"
    first = ran[0][0]
    if ok and "||" not in ops[:first] and all(o == "&&" for o in ops[first:]):
        result = "pass"
    elif ok is False and first == len(texts) - 1 and all(o in ";\n" or o == "&&" and _CALM.match(x) for x, o in zip(texts, ops)):
        result = "fail"
    else:
        result = "unknown"
    return list(dict.fromkeys((name, part) for _, name, part in ran)), result


def to_log(e: dict[str, Any], root: Path, t: str) -> dict[str, Any] | None:
    """기록할 한 줄. 파일 내용·도구 결과 원문은 남기지 않는다."""
    k = e["kind"]
    if k == "start":
        return {"t": t, "e": "start", "tool": e["tool"], "sid": e["sid"], "source": e.get("source"), "model": e.get("model")}
    if k == "prompt":
        text, mine = own_words(e["text"])
        return {"t": t, "e": "prompt", "text": clip(text, LONG), **({} if mine and not e.get("program") else {"by": "program"})}
    if k in ("tool", "toolfail"):
        if e.get("files"):
            files = [f for f in (relative(f, root, e["cwd"]) for f in e["files"]) if f]
            return {"t": t, "e": "edit", "files": files, "ok": e["ok"]} if files else None
        if e.get("command"):
            ran, result = outcome(e["command"], e["ok"])
            return {"t": t, "e": "cmd", "cmd": clip(e["command"], 300), "ok": e["ok"], "check": bool(m := CHECK.search(e["command"])), **({"what": ", ".join(x for x, _ in ran) or m[0], "ran": ran, "result": result} if m else {})}
        if e.get("asked"):
            return {"t": t, "e": "ask", "asked": [{**q, "q": clip(q["q"], 2000), "options": [clip(o, 400) for o in q["options"][:12]], "a": clip(q["a"], LONG)} for q in e["asked"]]}
        return None                                      # 읽기·검색은 남기지 않는다
    if k in ("stop", "stopfail"):
        line = {"t": t, "e": "stop", "text": clip(e.get("text") or "", LONG), "error": k == "stopfail"}
        return line if line["text"] or not e.get("transcript") else {**line, "transcript": e["transcript"]}
    if k == "end":
        return {"t": t, "e": "end", "reason": e.get("reason")}
    return {"t": t, "e": k}
