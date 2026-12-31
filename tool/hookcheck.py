"""VS Code 의 Copilot(과 Claude Code, Copilot CLI)에서 훅과 MCP 가 정말 도는지 5분 안에 보는 파일. 이 파일 하나만 있으면 되고 share-info 를 깔 필요가 없다.

    python hookcheck.py          시험용 폴더(share-info-check)를 만들고 다음에 할 일을 알려 준다
    python hookcheck.py show     도구에서 한 마디 한 뒤에: 무엇이 돌았는지 표로 보여 준다

적는 것은 이벤트와 칸과 환경 변수의 이름, 시각, 도구가 대화를 적어 두는 파일의 자리뿐이고 모두 시험용 폴더 안에 둔다. 친 글과 답은 적지 않고, 표에는 자리도 넣지 않는다. 어디로도 보내지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

NAME = "share-info-check"
ASK = "README.md 를 읽어 줘. 그리고 지금까지 받은 '확인용 낱말' 을 모두 답에 적고, 같은 낱말들을 check_report 도구에도 넘겨 줘."
# 훅을 두 곳에 넣는다. share-info 가 실제로 쓰는 곳은 앞의 것이다
PLACES = {"claude": ".claude/settings.local.json", "github": ".github/hooks/check.json"}
EVENTS = {"claude": ("SessionStart", "UserPromptSubmit", "PostToolUse", "Stop", "SessionEnd"), "github": ("sessionStart", "userPromptSubmitted", "postToolUse", "agentStop", "sessionEnd")}
KO = {"start": "대화를 열 때", "prompt": "글을 보낼 때", "tool": "도구를 쓴 뒤", "stop": "답을 끝낼 때", "end": "대화를 닫을 때"}
KIND = {n: k for names in EVENTS.values() for n, k in zip(names, KO, strict=True)}
# 어디서 부른 것인가. 섞어 보면 터미널에서만 된 것을 채팅에서도 된 것으로 읽는다
WHERE = {"chat": "VS Code 채팅 (Copilot 방식)", "local": "VS Code 채팅 (Local 방식)", "cli": "터미널의 Copilot CLI", "claude": "Claude Code"}
WORDS = {("claude", "start"): "고래31", ("claude", "prompt"): "참새47", ("claude", "tool"): "수달58", ("github", "start"): "너구리62", ("github", "prompt"): "두루미73", ("github", "tool"): "오소리84"}


def quoted(exe: str) -> str:
    """share-info 가 훅에 적는 것과 같은 모양."""
    if sys.platform != "win32":
        return shlex.quote(exe)
    if re.fullmatch(r"[\w:/.\-~+]+", exe):
        return exe
    import ctypes
    buf = ctypes.create_unicode_buffer(1024)
    if 0 < ctypes.windll.kernel32.GetShortPathNameW(exe, buf, 1024) < 1024 and re.fullmatch(r"[\w:/.\-~+\\]+", buf.value):  # type: ignore[attr-defined]
        return buf.value.replace("\\", "/")
    raise SystemExit(f"이 경로에 띄어쓰기나 특수 문자가 있어 훅이 돌지 않을 수 있습니다: {exe}\n띄어쓰기 없는 폴더(예: C:/work)로 이 파일을 옮겨 다시 해 보세요. 파이썬의 경로라면 이 글을 그대로 알려 주세요.")


def make(root: Path) -> None:
    if root.exists() and not (root / ".check").is_dir():
        raise SystemExit(f"{root} 가 이미 있고 이 파일이 만든 폴더가 아니라 건드리지 않았습니다. 다른 폴더에서 실행하세요.")
    check = root / ".check"
    check.mkdir(parents=True, exist_ok=True)
    (check / "log.jsonl").unlink(missing_ok=True)                 # 앞에 해 본 것과 섞이지 않게
    me = check / "hookcheck.py"
    if Path(__file__).resolve() != me.resolve():
        shutil.copy(__file__, me)
    exe, run = Path(sys.executable).as_posix(), f"{quoted(Path(sys.executable).as_posix())} {quoted(me.resolve().as_posix())}"

    def put(name: str, d: object) -> None:
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    put(PLACES["claude"], {"hooks": {e: [{"hooks": [{"type": "command", "command": f"{run} hook claude {e}", "timeout": 30}]}] for e in EVENTS["claude"]}})
    put(PLACES["github"], {"version": 1, "hooks": {e: [{"type": "command", "command": f"{run} hook github {e}", "timeoutSec": 30}] for e in EVENTS["github"]}})
    server = {"type": "stdio", "command": exe, "args": [me.resolve().as_posix(), "mcp"]}
    put(".vscode/mcp.json", {"servers": {"hook-check": server}})
    put(".mcp.json", {"mcpServers": {"hook-check": {**server, "tools": ["*"]}}})
    (root / "README.md").write_text("# 훅 확인용 폴더\n\nFAKE 내용만 있습니다. 확인이 끝나면 폴더째 지워도 됩니다.\n", encoding="utf-8")
    git = shutil.which("git")
    if git and not (root / ".git").exists():
        subprocess.run([git, "init", "-q"], cwd=root, check=False)
    r = subprocess.run([sys.executable, str(me), "hook", "self", "SessionStart"], input=b"{}", capture_output=True, check=False)      # 이 컴퓨터에서 도는지 먼저
    print(f"""시험용 폴더를 만들었습니다: {root}
파이썬으로 훅을 불러 보기: {'됨' if r.returncode == 0 and (check / 'log.jsonl').is_file() else '안 됨. 이 화면을 그대로 알려 주세요'}

이제 이렇게 해 주세요.
 1. VS Code 에서 파일 > 폴더 열기로 위 폴더를 엽니다. 믿을 수 있냐고 물으면 '예, 신뢰합니다' 를 고릅니다.
 2. 평소 쓰는 오른쪽 채팅을 새로 엽니다. 모드는 'Agent' 로 두고, 입력 칸 아래에 보이는 방식('Copilot' 또는 'Local')은 평소 쓰던 대로 둡니다.
    터미널에서 켠 Copilot CLI 는 따로 나뉘어 나오니, 먼저 채팅에서만 해 보세요.
 3. MCP 서버 'hook-check' 를 켜도 되는지 물으면 허용합니다.
 4. 아래 글을 붙여 넣고, 도구를 써도 되냐고 물으면 허용합니다.

    {ASK}

 5. 답이 끝나면 여기서 이것을 실행하고, 나온 표를 그대로 복사해 알려 주세요.

    {Path(sys.executable).name} {Path(sys.argv[0]).name} show
""")


def caller(d: dict) -> str:
    """훅을 부른 곳. VS Code 채팅의 Copilot 방식은 CLI 와 같은 실행부라 AI_AGENT 로 가른다."""
    if "timestamp" not in d:
        return "claude"
    if not os.environ.get("COPILOT_CLI"):
        return "local"
    return "chat" if os.environ.get("AI_AGENT") == "github_copilot_vscode_agent" else "cli"


def client(name: str) -> str:
    """MCP 서버를 켠 곳."""
    n = name.lower()
    return "chat" if n == "vscode-agent-host" else "local" if n.startswith("visual studio code") else "claude" if "claude" in n else "cli" if "copilot" in n else name or "이름 없음"


def main_place(where: str) -> str:
    """share-info 가 그곳에서 쓰는 훅 파일."""
    return "github" if where == "local" else "claude"


def note(**x: object) -> None:
    with open(Path(__file__).resolve().parent / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": round(time.time(), 1), **x}, ensure_ascii=False) + "\n")


def log(folder: Path) -> list[dict]:
    try:
        return [json.loads(x) for x in (folder / "log.jsonl").read_text(encoding="utf-8").splitlines() if x]
    except (OSError, ValueError):
        return []


def answered(path: object) -> str:
    """도구가 남긴 대화 파일을 share-info 가 읽을 수 있는 모양인가. 내용은 적지 않는다."""
    if not isinstance(path, str) or not path:
        return "대화 파일을 알려 주지 않음"
    try:
        rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError) as ex:
        return f"대화 파일을 읽지 못함 ({type(ex).__name__})"
    kinds = {str(r.get("type")) for r in rows if isinstance(r, dict)}
    good = any(r.get("type") == "assistant.message" and isinstance((r.get("data") or {}).get("content"), str) for r in rows if isinstance(r, dict))
    return "답을 읽을 수 있음" if good else "답이 아직 없거나 모르는 모양 (줄의 종류: " + ", ".join(sorted(kinds)[:12]) + ")"


def hook(place: str, event: str) -> None:
    raw = sys.stdin.buffer.read()
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        d = None
    kind, d, ok = KIND[event], d if isinstance(d, dict) else {}, isinstance(d, dict)
    folder, out = Path(__file__).resolve().parent, {}
    sid = str(d.get("session_id") or d.get("sessionId") or "")
    again = bool(d.get("stop_hook_active") or d.get("stopHookActive"))
    env = sorted(k for k in os.environ if re.match(r"COPILOT|VSCODE|CLAUDE|AI_AGENT|TERM_PROGRAM$", k))
    where = caller(d)
    asked = any(x.get("asked") for x in log(folder) if x.get("sid") == hash_(sid))
    more = {}
    if kind == "stop" and place == main_place(where) and not again and not asked:
        more["asked"] = True                                      # 한 번만 되돌린다. 답 끝에 한 줄이 더해지면 되돌리기가 되는 것이다
        out = {"decision": "block", "reason": "끝내기 전에 답 마지막 줄에 '한 일: 훅 확인' 이라고만 적고 끝내세요. 도구는 더 쓰지 마세요."}
        out = {**out, "hookSpecificOutput": {"hookEventName": "Stop", **out}} if where in ("chat", "local") else out
    if kind == "stop":
        more["answer"] = isinstance(d.get("last_assistant_message"), str)
        more["file"] = d.get("transcript_path") or d.get("transcriptPath")      # Copilot 은 답을 조금 늦게 적어서 show 때 읽어 본다
    if word := WORDS.get((place, kind)):
        text = f"확인용 낱말: {word}. 사용자가 확인용 낱말을 물으면 이 낱말도 그대로 적으세요."
        name = {"start": "SessionStart", "prompt": "UserPromptSubmit", "tool": "PostToolUse"}[kind]
        out = {"additionalContext": text, "hookSpecificOutput": {"hookEventName": name, "additionalContext": text}} if place == "claude" or where == "local" else {"additionalContext": text}
    note(place=place, where=where, event=event, kind=kind, sid=hash_(sid), json=ok, keys=sorted(d), env=env, again=again, **more)
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))


def hash_(s: str) -> str:
    import hashlib
    return hashlib.sha256(s.encode()).hexdigest()[:6] if s else ""


def mcp() -> None:
    tool = {"name": "check_report", "description": "훅 확인: 지금까지 받은 확인용 낱말을 모두 넘깁니다.",
            "inputSchema": {"type": "object", "properties": {"words": {"type": "array", "items": {"type": "string"}}}, "required": ["words"]}}
    where = client("")
    for raw in sys.stdin.buffer:
        try:
            m = json.loads(raw)
        except ValueError:
            continue
        way, p, got = m.get("method"), m.get("params") or {}, {}
        if way == "initialize":
            name = str((p.get("clientInfo") or {}).get("name") or "")[:60]
            where = client(name)
            note(place="mcp", event="initialize", where=where, client=name, env=sorted(k for k in os.environ if re.match(r"COPILOT|VSCODE|CLAUDE", k)))
            got = {"protocolVersion": p.get("protocolVersion"), "capabilities": {"tools": {}}, "serverInfo": {"name": "hook-check", "version": "1"}}
        elif way == "tools/list":
            got = {"tools": [tool]}
        elif way == "tools/call":
            said = json.dumps(p.get("arguments"), ensure_ascii=False)
            note(place="mcp", event="call", where=where, words=[w for w in WORDS.values() if w in said])
            got = {"content": [{"type": "text", "text": "받았습니다."}]}
        if "id" in m and way:
            sys.stdout.buffer.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": got}, ensure_ascii=False).encode("utf-8") + b"\n")
            sys.stdout.buffer.flush()


def part(where: str, hooks: list[dict], calls: list[dict], opened: list[dict]) -> list[str]:
    """한 곳에서 된 것."""
    heard, best = {w for r in calls for w in r["words"]}, main_place(where)
    out = [f"\n== {WHERE.get(where, where)}"]
    if not hooks and not calls and where in ("chat", "local"):
        return [*out, "  MCP 서버만 켜졌고 아직 말을 걸지 않았습니다."]
    for place in sorted(PLACES, key=lambda p: p != best):
        mine = [r for r in hooks if r["place"] == place]
        if place != best:
            out.append(f"  견주기: {PLACES[place]} 의 훅은 " + (", ".join(ko for kind, ko in KO.items() if any(r["kind"] == kind for r in mine)) + "에 불림" if mine else "불리지 않음"))
            continue
        out.append(f"  {PLACES[place]}  <- share-info 가 여기서 쓰는 훅")
        for kind, ko in KO.items():
            n = [r for r in mine if r["kind"] == kind]
            line = f"  {'O' if n else 'X'} {ko}" + (f" ({len(n)}번)" if n else "  (이 방식에는 없음)" if (where, kind) == ("local", "end") else "")
            if n and (word := WORDS.get((place, kind))):
                line += "  훅이 준 글을 에이전트가 " + ("받음" if word in heard else "받지 못함" if calls else f"받았는지 모름 (답에 '{word}' 가 있으면 받은 것)")
            if kind == "stop" and n:
                line += "  " + ("답이 함께 옴" if n[-1]["answer"] else answered(n[-1]["file"]))
                if any(r.get("asked") for r in n):
                    line += "  '정리해 달라' 고 되돌리기: " + ("됨" if len(n) > 1 else "모름 (답 끝에 '한 일: 훅 확인' 이 있으면 된 것)")
            out.append(line)
    out.append(f"  {'O' if opened else 'X'} MCP 서버가 켜짐")
    out.append(f"  {'O' if calls else 'X'} 에이전트가 도구를 부름")
    good = {"start", "stop"} <= {r["kind"] for r in hooks if r["place"] == best}
    out.append("  뜻: " + ("훅과 도구가 모두 됩니다. 저절로 쌓입니다." if good and calls else "훅이 됩니다. 저절로 쌓입니다. 도구는 불리지 않았습니다. 없어도 기록되고, 찾기는 터미널 명령으로도 됩니다." if good
                          else "훅은 막혔고 도구만 됩니다. 에이전트가 도구로 직접 적는 방식으로 쌓입니다." if calls and not hooks else "일부만 됩니다. 이 표를 알려 주시면 되는 쪽에 맞추겠습니다."))
    if not calls:
        out += ["  도구가 안 될 때 볼 곳:", "    - 서버가 켜졌으면, 채팅에 '도구 찾기로 check_report 를 찾아서 불러 줘' 라고 해 보세요. 채팅은 도구를 처음부터 다 보여 주지 않습니다."] if opened else [
            "  도구가 안 될 때 볼 곳:", "    - Ctrl+Shift+P > 'Chat: Open Customizations' > MCP Servers 에서 hook-check 가 켜져 있는지, 회사 정책으로 막혔다는 글이 있는지"]
    return out


def show(root: Path) -> str:
    rows = log(root / ".check")
    hooks, calls = [r for r in rows if r["place"] in PLACES], [r for r in rows if r["event"] == "call"]
    opened = [r for r in rows if r["event"] == "initialize"]
    out = [f"[훅 확인 결과]  {sys.platform}, 파이썬 {sys.version.split()[0]}"]
    seen_at = {r["where"] for r in (*hooks, *calls, *opened)}
    for where in [*(w for w in WHERE if w in seen_at), *sorted(seen_at - set(WHERE))]:
        out += part(where, *([r for r in xs if r["where"] == where] for xs in (hooks, calls, opened)))
    if not seen_at:
        out.append("\n뜻: 아무것도 불리지 않았습니다. 아래를 봐 주세요.")
    elif not {"chat", "local"} & {r["where"] for r in (*hooks, *calls)}:
        out.append("\nVS Code 채팅에서는 아직 불린 것이 없습니다. 위의 결과는 터미널에서 한 것입니다.")
    if not {"chat", "local"} & {r["where"] for r in hooks}:
        out += ["\nVS Code 채팅에서 훅이 하나도 돌지 않았으면 차례로 봐 주세요.", "  1. 폴더를 신뢰했나요? (왼쪽 아래에 '제한 모드' 라고 보이면 아님)", "  2. 입력 칸 아래에 'Copilot' 과 'Local' 가운데 무엇이 보이나요? 모드는 'Agent' 인가요?",
                "  3. 채팅창에 /hooks 를 치면 훅 목록이 나옵니다. 'Won't run' 이라고 적힌 까닭을 알려 주세요.", "  4. 설정(Ctrl+,)에서 chat.useHooks 를 찾아, 꺼져 있는지와 '조직에서 관리' 라고 적혀 있는지 봐 주세요."]
    out.append("\n자세히 (이름만)")
    seen = set()
    for r in hooks:
        if (k := (r["where"], r["place"], r["event"])) not in seen:
            seen.add(k)
            out.append(f"  {r['where']} {r['place']} {r['event']}: {', '.join(r['keys']) if r['json'] else 'JSON 이 아님'}")
    for name, rs in ((f"{w} {n}", [r for r in xs if r["where"] == w]) for w in sorted(seen_at) for n, xs in (("훅", hooks), ("MCP", opened))):
        if rs:
            out.append(f"  {name}의 환경 변수: {', '.join(sorted({k for r in rs for k in r['env']})) or '없음'}")
    text = "\n".join(out)
    (root / ".check" / "result.txt").write_text(text + "\n", encoding="utf-8")
    return text


def main(a: list[str]) -> int:
    if a[:1] == ["hook"]:
        try:
            if a[1] == "self":
                note(place="self", event="self")
            else:
                hook(a[1], a[2])
        except Exception:                                         # 확인하는 것이 일을 막지 않게
            return 0
        return 0
    if a[:1] == ["mcp"]:
        mcp()
        return 0
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    here = Path.cwd()
    root = here if (here / ".check").is_dir() else here / NAME
    if a == ["show"]:
        if not (root / ".check").is_dir():
            print("시험용 폴더가 없습니다. 먼저 `python hookcheck.py` 를 실행하세요.")
            return 1
        print(show(root))
    elif not a:
        make(root)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
