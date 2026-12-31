"""VS Code 의 Copilot(과 Claude Code, Copilot CLI)에서 훅과 MCP 가 정말 도는지 5분 안에 보는 파일. 이 파일 하나만 있으면 되고 share-info 를 깔 필요가 없다.

    python hookcheck.py          시험용 폴더(share-info-check)를 만들고 다음에 할 일을 알려 준다
    python hookcheck.py show     도구에서 한 마디 한 뒤에: 무엇이 돌았는지 표로 보여 준다
    python hookcheck.py why      안 돌 때: 설정, 회사 정책, 명령, VS Code 가 남긴 기록을 읽어 어디서 끊겼는지 좁혀 준다.
                                 share-info 를 켠 저장소에서 보려면 python hookcheck.py why 저장소폴더

적는 것은 이벤트와 칸과 환경 변수의 이름, 시각, 도구가 대화를 적어 두는 파일의 자리뿐이고 모두 시험용 폴더 안에 둔다. 친 글과 답은 적지 않고, 표에는 자리도 넣지 않는다. 어디로도 보내지 않는다.
"""
from __future__ import annotations

import collections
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
    for old in check.glob("bare-*"):
        old.unlink()

    def bare(place: str, event: str) -> list[dict]:
        """파이썬 없이 파일 하나만 만드는 훅. 이것만 되면 VS Code 는 훅을 불렀고 우리 명령이 안 돈 것이다."""
        return [{"type": "command", "command": f"echo 1 > {quoted((check.resolve() / f'bare-{place}').as_posix())}"}] if KIND[event] == "prompt" else []
    put(PLACES["claude"], {"hooks": {e: [{"hooks": [*bare("claude", e), {"type": "command", "command": f"{run} hook claude {e}", "timeout": 30}]}] for e in EVENTS["claude"]}})
    put(PLACES["github"], {"version": 1, "hooks": {e: [*bare("github", e), {"type": "command", "command": f"{run} hook github {e}", "timeoutSec": 30}] for e in EVENTS["github"]}})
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


def parsed(raw: bytes) -> object:
    """윈도우의 옛 PowerShell 을 거치면 UTF-8 이 아닌 글로 올 수 있다."""
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("cp949" if sys.platform == "win32" else "utf-8", "replace"))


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
    if os.environ.get("HOOKCHECK_DRY"):                           # why 가 명령이 도는지만 볼 때
        return
    raw = sys.stdin.buffer.read()
    try:
        d = parsed(raw)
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
    sys.stdout.buffer.write(json.dumps(out).encode())             # 영문자만 쓴다. 중간의 셸이 한글을 다른 글자로 바꾸면 JSON 이 깨진다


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
    if (made := [p for p in PLACES if (root / ".check" / f"bare-{p}").is_file()]) and not hooks:
        out.append(f"\n중요: 훅은 불렸는데({', '.join(PLACES[p] for p in made)}) 파이썬 명령이 돌지 않았습니다. `why` 의 '3. 명령' 을 보세요.")
    if not {"chat", "local"} & {r["where"] for r in hooks}:
        out += ["\nVS Code 채팅에서 훅이 하나도 돌지 않았으면 차례로 봐 주세요.", "  1. 폴더를 신뢰했나요? (왼쪽 아래에 '제한 모드' 라고 보이면 아님)", "  2. 입력 칸 아래에 'Copilot' 과 'Local' 가운데 무엇이 보이나요? 모드는 'Agent' 인가요?",
                "  3. 채팅창에 /hooks 를 치면 훅 목록이 나옵니다. 'Won't run' 이라고 적힌 까닭을 알려 주세요.", "  4. 설정(Ctrl+,)에서 chat.useHooks 를 찾아, 꺼져 있는지와 '조직에서 관리' 라고 적혀 있는지 봐 주세요.",
                "  5. 그래도 모르겠으면 `python hookcheck.py why` 를 돌려 주세요. 어디서 끊겼는지 좁혀 줍니다."]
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


# ---- why: 어디서 끊겼나
SETTINGS = ("chat.useHooks", "chat.useClaudeHooks", "chat.useCustomizationsInParentRepositories", "chat.hookFilesLocations", "chat.hooks.showWarnings", "chat.agent.enabled", "chat.disableAIFeatures",
            "chat.editor.preferCopilotHarness", "chat.defaultToCopilotHarness", "chat.editor.localAgent.enabled", "chat.mcp.access", "chat.mcp.autostart", "chat.mcp.collisionBehavior", "security.workspace.trust.enabled")
POLICIES = re.compile(r"Hook|Mcp|Harness|Customization|ChatAgentMode", re.I)
HARD = {"ChatHooks": (False, "0", 0), "ChatAllowManagedHooksOnly": (True, "1", 1), "ChatStrictPluginOnlyCustomization": (True, "1", 1)}


def tilde(text: object) -> str:
    """이 사람의 이름이 든 홈 폴더를 ~ 로."""
    home, t = Path.home(), str(text)
    for h in {str(home), home.as_posix(), str(home).replace("\\", "\\\\")}:
        if len(h) > 3:
            t = re.sub(re.escape(h), "~", t, flags=re.I if sys.platform == "win32" else 0)
    return t


def code_homes() -> list[Path]:
    """VS Code 가 설정과 기록을 두는 폴더. SSH·WSL 이면 서버 쪽 것."""
    h = Path.home()
    base = Path(os.environ.get("APPDATA") or h / "AppData/Roaming") if sys.platform == "win32" else h / "Library/Application Support" if sys.platform == "darwin" else Path(os.environ.get("XDG_CONFIG_HOME") or h / ".config")
    more = [Path(x) for x in filter(None, [os.environ.get("HOOKCHECK_CODE")])]
    return [d for d in (*more, base / "Code", base / "Code - Insiders", h / ".vscode-server/data", h / ".vscode-server-insiders/data") if d.is_dir()]


def text_of(p: Path, most: int = 4_000_000) -> str:
    try:
        with open(p, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - most))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def newest(ps: object, n: int) -> list[Path]:
    def at(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0
    return sorted(ps, key=at, reverse=True)[:n]                    # type: ignore[call-overload]


def when(p: Path) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(p.stat().st_mtime))


def settings_in(p: Path) -> dict[str, str]:
    """우리가 볼 설정만. 다른 설정은 읽어도 내보내지 않는다."""
    t = re.sub(r"^\s*//.*$", "", text_of(p), flags=re.M)
    return {k: " ".join(m[1].split()) for k in SETTINGS if (m := re.search(re.escape(f'"{k}"') + r'\s*:\s*(\{[^}]*\}|"[^"]*"|[\w.]+)', t))}


def policies() -> tuple[dict[str, object], list[str]]:
    """(VS Code 의 기기 정책 가운데 관계있는 것, 그 밖에 있는 관리 설정의 자리). 서버에서 내려오는 정책은 여기서 볼 수 없다."""
    got: dict[str, object] = {}
    other: list[str] = []
    if sys.platform == "win32":
        import winreg
        for root, name in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):  # type: ignore[attr-defined]
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Policies\Microsoft\VSCode") as k:  # type: ignore[attr-defined]
                    for i in range(winreg.QueryInfoKey(k)[1]):  # type: ignore[attr-defined]
                        n, v, _ = winreg.EnumValue(k, i)  # type: ignore[attr-defined]
                        if POLICIES.search(n):
                            got[n] = v
            except OSError:
                pass
            try:
                with winreg.OpenKey(root, r"SOFTWARE\Policies\GitHub\Copilot"):  # type: ignore[attr-defined]
                    other.append(rf"{name}\SOFTWARE\Policies\GitHub\Copilot")
            except OSError:
                pass
        spots = [Path(os.environ.get("ProgramData") or "C:/ProgramData") / "GitHub/Copilot"]
    else:
        try:
            d = json.loads(Path("/etc/vscode/policy.json").read_text(encoding="utf-8"))
            got = {k: v for k, v in d.items() if POLICIES.search(k)}
        except (OSError, ValueError, AttributeError):
            pass
        spots = [Path("/etc/github-copilot")]
    return got, other + [str(p) for p in spots if p.exists()]


def shells(command: str) -> list[tuple[str, object, bool]]:
    """VS Code 가 훅을 부르는 것과 같은 셸. 윈도우의 Local 은 옛 PowerShell 이다 (1.151 의 코드에서 봄)."""
    if sys.platform != "win32":
        return [("sh", command, True)]
    ps = Path(os.environ.get("SystemRoot") or "C:/Windows") / "System32/WindowsPowerShell/v1.0/powershell.exe"
    out: list[tuple[str, object, bool]] = [("powershell 5 (Local 이 쓰는 것)", [str(ps), "-ExecutionPolicy", "Bypass", "-NoProfile", "-NoLogo", "-Command", command], False)]
    if pwsh := shutil.which("pwsh"):
        out.append(("pwsh 7", [pwsh, "-NoProfile", "-NoLogo", "-Command", command], False))
    return [*out, ("cmd", command, True)]


def commands(root: Path) -> dict[str, list[str]]:
    """이 폴더의 훅 파일마다 우리 명령. 파일이 깨졌으면 ['!까닭']."""
    out: dict[str, list[str]] = {}
    for p in (root / ".claude/settings.local.json", root / ".claude/settings.json", *sorted((root / ".github/hooks").glob("*.json"))):
        if not p.is_file():
            continue
        name = p.relative_to(root).as_posix()
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
            hs = [h for g in (d.get("hooks") or {}).values() for x in g for h in x.get("hooks", [x])]
            out[name] = (["!disableAllHooks 가 켜져 있음"] if d.get("disableAllHooks") else []) + list(dict.fromkeys(c for h in hs if re.search(r"share_info hook|hookcheck\.py", c := str(h.get("command", "")))))
        except (OSError, ValueError, AttributeError, TypeError) as ex:
            out[name] = [f"!읽을 수 없음 ({type(ex).__name__})"]
    return out


def local_trace(folder: Path) -> tuple[list[str], str]:
    """Local 방식: 'GitHub Copilot Chat Hooks' 출력 기록. 입력과 성공한 출력에는 친 글이 들어 있어 내보내지 않는다."""
    out, state = [], ""
    for p in newest((f for h in code_homes() for f in h.glob("logs/*/**/GitHub Copilot Chat Hooks*.log")), 5):
        t = text_of(p)
        mine = [m for m in re.finditer(r"\[#(\d+)\] \[(\w+)\] Running: (.*)", t) if re.search(r"share_info hook|hookcheck", m[3])]
        ends = re.findall(r"\[#\d+\] \[(\w+)\] Completed \((\w+)\) in (\d+)ms", t)
        out.append(f"  {when(p)}  우리 명령을 부른 일: {dict(collections.Counter(m[2] for m in mine)) or '없음'}  끝난 결과: {dict(collections.Counter(k for _, k, _ in ends)) or '없음'}")
        bad = re.findall(r"Completed \((?:Error|NonBlockingError)\)[^\n]*\n[^\n]*Output: ([^\n]{0,300})|(Hook command failed to start:[^\n]{0,300})", t)
        out += [f"      오류: {tilde(a or b)}" for a, b in bad[-3:]]
        state = state or ("failed" if mine and bad else "called" if mine else "")
    return out, state


def wrote(folder: Path, sid: str) -> bool:
    """이 대화에서 우리 훅이 정말 적은 것이 있나. 확인 파일의 기록과 share-info 의 이력을 대화 번호로 찾는다."""
    if any(r.get("sid") == hash_(sid) for r in log(folder / ".check")):
        return True
    import sqlite3
    for p in Path(os.environ.get("SHARE_INFO_HOME") or Path.home() / ".share-info").glob("**/history.sqlite"):
        try:
            db = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
            try:
                if db.execute("SELECT 1 FROM sessions WHERE id IN (?, ?)", (f"copilot-vscode:{sid}", f"copilot-cli:{sid}")).fetchone():
                    return True
            finally:
                db.close()
        except sqlite3.Error:
            continue
    return False


def copilot_trace(folder: Path) -> tuple[list[str], str]:
    """Copilot 방식과 CLI: 대화마다의 events.jsonl 에 훅의 실패가 남는다.
    훅을 꺼도 hook.start 와 성공한 hook.end 는 남는다 (VS Code 1.151 에서 봄). 그래서 불렀는지는 우리 훅이 적은 것으로만 안다."""
    out, state, home = [], {"chat": "", "cli": ""}, Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot")
    want, n = os.path.normcase(str(folder.resolve())), 0
    for p in newest(home.glob("session-state/*/events.jsonl"), 60):
        rows = []
        for x in text_of(p).splitlines():
            if '"session.start"' in x or '"hook.' in x or '"user.message"' in x:
                try:
                    rows.append(json.loads(x))
                except ValueError:
                    continue
        first = next((r["data"] for r in rows if r.get("type") == "session.start"), {})
        cwd = str((first.get("context") or {}).get("cwd") or "")
        if not cwd or os.path.normcase(str(Path(cwd).resolve())) != want:
            continue
        where, ran = "chat" if "githubMcpToolConfig" in first else "cli", wrote(folder, str(first.get("sessionId") or ""))      # 이 칸은 VS Code 가 연 대화에만 있었다
        ends = [r["data"] for r in rows if r.get("type") == "hook.end"]
        bad = [d for d in ends if not d.get("success")]
        said = sum(r.get("type") == "user.message" for r in rows)
        out.append(f"  {when(p)}  추정: {'VS Code 채팅' if where == 'chat' else '터미널의 CLI'}  실행부 {first.get('copilotVersion')}  보낸 글 {said}  우리 훅이 적은 것: {'있음' if ran else '없음'}  실패한 훅: {len(bad)}")
        out += [f"      오류 ({d.get('hookType')}): {tilde(json.dumps(d.get('error'), ensure_ascii=False))[:300]}" for d in bad[-3:]]
        if said and not state[where]:
            state[where] = "called" if ran else "failed" if bad else "never"
        n += 1
        if n == 6:
            break
    for p in newest(home.glob("logs/process-*.log"), 3):
        warn = [x for x in text_of(p).splitlines() if re.search(r"hook", x, re.I) and re.search(r"WARN|ERROR", x) and "managed hooks after enabling" not in x and "callback registration" not in x]
        out += [f"  {when(p)}  실행부의 경고: {tilde(x)[:300]}" for x in warn[-3:]]
    return out, state["chat"] or (f"cli-{state['cli']}" if state["cli"] else "")


def why(root: Path) -> str:
    out = [f"[왜 안 되나]  {sys.platform}, 파이썬 {sys.version.split()[0]}", f"본 폴더: {tilde(root)}"]
    hints: list[str] = []
    remote = [x for x, on in (("WSL", "microsoft" in text_of(Path("/proc/version")).lower()), ("SSH", os.environ.get("SSH_CONNECTION")), ("컨테이너", Path("/.dockerenv").exists())) if on]
    if remote:
        out.append(f"원격: {', '.join(remote)}. VS Code 창도 같은 곳에 붙어 있어야 여기의 훅이 돕니다")
    if code := shutil.which("code"):
        try:
            r = subprocess.run([code, "--version"], capture_output=True, text=True, timeout=20, check=False, shell=sys.platform == "win32")
            out.append("VS Code: " + (r.stdout.split() or ["모름"])[0])
        except (OSError, subprocess.SubprocessError):
            pass

    out.append("\n1. 훅 파일")
    cmds = commands(root)
    for f, cs in cmds.items():
        out.append(f"  {f}: " + (", ".join(c[1:] for c in cs if c[:1] == "!") or (f"우리 명령 {len(cs)}가지" if cs else "우리 것은 없음")))
    ours = {f: [c for c in cs if c[:1] != "!"] for f, cs in cmds.items()}
    if not any(ours.values()):
        hints.append("이 폴더에 우리 훅이 없습니다. 저장소의 맨 위 폴더인지 보고, `share-info init` 을 (다시) 실행하세요.")
    elif not any(c for f, c in ours.items() if f.startswith(".github/")):
        hints.append("`.github/hooks` 에 우리 훅이 없습니다. 채팅이 Local 방식이면 불리지 않습니다. 새 판을 설치하고 `share-info init` 을 다시 실행하세요.")

    out.append("\n2. 설정과 정책 (관계있는 것만)")
    files = [("사용자", p) for h in code_homes() for p in (h / "User/settings.json", *h.glob("User/profiles/*/settings.json"), h / "Machine/settings.json")] + [("이 폴더", root / ".vscode/settings.json")]
    for name, p in files:
        if got := settings_in(p):
            out.append(f"  {name} {tilde(p)}: " + ", ".join(f"{k}={v}" for k, v in got.items()))
            if got.get("chat.useHooks") == "false":
                hints.append(f"{tilde(p)} 에서 chat.useHooks 가 꺼져 있습니다. 켜고 새 대화를 여세요.")
    if not code_homes():
        out.append("  VS Code 의 설정 폴더를 찾지 못했습니다 (휴대용이거나 다른 컴퓨터). 폴더를 환경 변수 HOOKCHECK_CODE 로 알려 주면 봅니다")
    pol, other = policies()
    out.append("  기기 정책: " + (", ".join(f"{k}={v}" for k, v in pol.items()) or "관계있는 것 없음") + (f"  그 밖의 관리 설정이 있음: {', '.join(other)}" if other else ""))
    out.append("  (GitHub 에서 내려오는 회사 정책은 여기서 볼 수 없습니다. VS Code 에서 'Developer: Policy Diagnostics' 를 보세요)")
    for k, stop in HARD.items():
        if k in pol and pol[k] in stop:
            hints.append(f"회사 정책 {k}={pol[k]} 이 저장소의 훅을 막습니다. 관리자에게 물어야 합니다.")

    out.append("\n3. 명령 (VS Code 와 같은 셸로 빈 입력을 넣어 봄)")
    ran_bad = False
    for c in dict.fromkeys(c for cs in ours.values() for c in cs[:1]):
        out.append(f"  {tilde(c)}")
        for name, argv, sh in shells(c):
            try:
                r = subprocess.run(argv, shell=sh, input=b"{}", capture_output=True, cwd=root, timeout=40, check=False, env={**os.environ, "HOOKCHECK_DRY": "1"})  # type: ignore[call-overload]
                err = r.stderr.decode("utf-8", "replace").strip().splitlines()
                out.append(f"    {name}: " + ("됨" if r.returncode == 0 else f"안 됨 ({r.returncode}) {tilde(' / '.join(err[-2:]))[:300]}"))
                ran_bad |= bool(r.returncode) and name != "cmd"
            except (OSError, subprocess.SubprocessError) as ex:
                out.append(f"    {name}: 띄우지 못함 ({type(ex).__name__})")
                ran_bad = True
    if ran_bad:
        hints.append("훅의 명령이 셸에서 돌지 않습니다. '3. 명령' 의 오류를 보세요. 파이썬을 다른 가상 환경에 설치했으면 그 환경에서 `share-info init` 을 다시 실행하세요.")

    out.append("\n4. VS Code 의 Local 방식이 남긴 기록 (GitHub Copilot Chat Hooks)")
    rows, local = local_trace(root)
    out += rows or ["  없음. Local 방식으로 훅을 부른 적이 없거나 다른 곳에 있음"]
    out.append("\n5. Copilot 실행부가 남긴 기록 (VS Code 의 Copilot 방식과 터미널의 CLI)")
    rows, cop = copilot_trace(root)
    out += rows or ["  없음. 이 폴더로 연 대화가 없음. VS Code 에서 이 폴더가 아니라 위나 아래 폴더를 열었는지 보세요"]
    if not rows and not local:
        hints.append("VS Code 채팅이 이 폴더에서 남긴 기록이 없습니다. VS Code 에서 '파일 > 폴더 열기' 로 정확히 이 폴더를 열었는지 보세요. 여러 폴더를 묶은 작업 영역이면 이 폴더 하나만 열어 보세요.")
    if cop == "never":
        hints.append("VS Code 채팅(Copilot 방식)으로 이 폴더에서 말을 걸었는데 우리 훅이 적은 것도, 실패한 기록도 없습니다. VS Code 가 훅을 건너뛴 것입니다. 폴더 신뢰, 사용자 설정의 chat.useHooks, 회사 정책(ChatHooks, ChatAllowManagedHooksOnly, ChatStrictPluginOnlyCustomization) 가운데 하나입니다. 훅을 넣기 전에 연 대화여도 이렇습니다.")
    if cop.startswith("cli-") and not local:
        hints.append("이 폴더의 기록은 터미널의 CLI 것뿐입니다. VS Code 채팅은 이 폴더로 돌지 않았습니다. VS Code 에서 연 폴더와, 채팅이 이 컴퓨터에서 도는지(원격 창이나 Cloud 가 아닌지)를 보세요.")
    if "failed" in (cop, local):
        hints.append("훅은 불렸는데 명령이 실패했습니다. 4번과 5번의 '오류' 를 보세요.")
    elif "called" in (cop, local):
        hints.append("VS Code 채팅에서 우리 훅이 불렸습니다. 훅은 도는 것입니다. 요점이 안 보이면 `share-info status` 와 `share-info preview` 를 보세요. 에이전트가 답 끝에 '한 일:' 같은 표지를 적지 않으면 요점은 생기지 않습니다.")
    e = Path(os.environ.get("SHARE_INFO_HOME") or Path.home() / ".share-info") / "errors.log"
    if e.is_file() and "hookcheck" not in str(ours):
        out += ["\n6. share-info 의 훅 오류", *(f"  {tilde(x)[:300]}" for x in text_of(e).splitlines()[-5:])]
        hints.append("share-info 가 적어 둔 훅 오류가 있습니다. 6번을 보세요.")
    out += ["\n좁혀 본 까닭", *(f"  {i}. {h}" for i, h in enumerate(dict.fromkeys(hints), 1))] if hints else ["\n좁혀 본 까닭: 여기서 보이는 문제는 없습니다. 문서의 순서대로 VS Code 화면에서 볼 것을 봐 주세요."]
    return "\n".join(out)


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
    elif a[:1] == ["why"] and len(a) < 3:
        at = Path(a[1]).expanduser() if len(a) == 2 else root if (root / ".check").is_dir() else here
        print(why(at.resolve()) + "\n\n친 글과 답은 넣지 않았습니다. 그래도 회사 이름이나 경로가 보이는지 훑어보고 건네세요. 공개 저장소에는 올리지 마세요.")
    elif not a:
        make(root)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
