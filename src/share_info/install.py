"""저장소에 켜고 끄기: 훅(기록)과 MCP(꺼내 쓰기).

- 훅은 `.claude/settings.local.json` 한 곳에만 넣는다. Claude Code 와 Copilot CLI 가 같은 파일을 읽으므로
  `.github/hooks` 에도 넣으면 Copilot 에서 두 번 기록된다.
- MCP 는 두 도구가 함께 읽는 `.mcp.json` 에 넣는다. VS Code 는 `.vscode/mcp.json` 을 읽는다.
- 이 컴퓨터의 경로가 들어가므로 개인용은 커밋되지 않게 한다. 이미 커밋된 `.mcp.json` 은 건드리지 않고 알린다.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

from . import team as server_link
from .store import Project, Refused, common_dir, home, repo_root, write_atomic

EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "StopFailure", "PreCompact", "SessionEnd")
MARK, TEAM, SERVER = "share_info hook", "share-info hook", "share-info"
HOOK_FILES = (".claude/settings.local.json", ".claude/settings.json")
MCP_FILES = {".mcp.json": "mcpServers", ".vscode/mcp.json": "servers"}


def command(team: bool) -> str:
    """개인용은 지금 파이썬의 전체 경로 (VS Code 는 터미널의 PATH 를 모를 수 있다)."""
    if team:
        return TEAM
    exe = Path(sys.executable).as_posix()
    return f"{_plain(exe) if sys.platform == 'win32' else shlex.quote(exe)} -m {MARK}"


def _plain(exe: str) -> str:
    """윈도우의 훅은 Git Bash 에서도 PowerShell 에서도 불린다. 따옴표로 감싼 경로는 PowerShell 에서 글로 읽혀 돌지 않으므로 띄어쓰기 없는 짧은 이름을 쓴다."""
    if re.fullmatch(r"[\w:/.\-~+]+", exe):
        return exe
    if sys.platform == "win32":
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if 0 < ctypes.windll.kernel32.GetShortPathNameW(exe, buf, 1024) < 1024 and re.fullmatch(r"[\w:/.\-~+\\]+", buf.value):
            return buf.value.replace("\\", "/")
    raise Refused(f"파이썬이 있는 폴더 이름에 띄어쓰기나 특수 문자가 있어 훅이 돌지 않을 수 있습니다: {exe}\n"
                  "띄어쓰기 없는 폴더에 가상 환경을 만들어 그 안에 설치한 뒤 다시 실행하세요. 예: python -m venv C:/share-info-env")


def server(prj: Project, team: bool, vscode: bool) -> dict[str, Any]:
    cmd, args = ("share-info", ["mcp"]) if team else (Path(sys.executable).as_posix(), ["-m", "share_info", "mcp"])
    if vscode:
        args += ["--project", "${workspaceFolder}"]
    elif not team:
        args += ["--project", prj.root.as_posix()]
    return {"type": "stdio", "command": cmd, "args": args, **({} if vscode else {"tools": ["*"]})}


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except ValueError as ex:                                          # 깨진 파일이면 멈춘다. 덮어쓰지 않는다
        raise Refused(f"{path} 를 읽을 수 없어 아무것도 바꾸지 않았습니다 ({ex}). 파일을 고친 뒤 다시 실행하세요.") from ex
    if not isinstance(d, dict):
        raise Refused(f"{path} 가 JSON 객체가 아니라 아무것도 바꾸지 않았습니다.")
    return d


def _save(path: Path, d: dict[str, Any]) -> None:
    write_atomic(path, json.dumps(d, ensure_ascii=False, indent=2) + "\n")


def _ours(h: Any) -> bool:
    c = str(h.get("command", "")) if isinstance(h, dict) else ""
    return MARK in c or c.startswith(TEAM)


def strip_hooks(d: dict[str, Any]) -> bool:
    """우리 것만 뺀다. 다른 훅은 그대로 둔다."""
    changed, hooks = False, d.get("hooks") if isinstance(d.get("hooks"), dict) else {}
    for ev in list(hooks):
        groups, hit = [], False
        for g in hooks[ev] if isinstance(hooks[ev], list) else []:
            inner = g.get("hooks") if isinstance(g, dict) else None
            if isinstance(inner, list) and any(_ours(h) for h in inner):
                hit, inner = True, [h for h in inner if not _ours(h)]
                if not inner:
                    continue
                g = {**g, "hooks": inner}
            groups.append(g)
        if hit:
            changed = True
            if groups:
                hooks[ev] = groups
            else:
                del hooks[ev]
    if changed and not hooks:
        d.pop("hooks", None)
    return changed


def init(prj: Project, team: bool = False, vscode: bool = False, mcp: bool = True) -> list[str]:
    target, other = (HOOK_FILES[1], HOOK_FILES[0]) if team else HOOK_FILES
    d, o, out = _load(prj.root / target), _load(prj.root / other), []
    mcp_files = ([".mcp.json"] if mcp else []) + ([".vscode/mcp.json"] if vscode else [])
    confs = {f: _load(prj.root / f) for f in mcp_files}                # 하나라도 깨졌으면 아무것도 쓰기 전에 멈춘다
    if strip_hooks(o):                                                  # 두 곳에 있으면 두 번 기록된다
        _save(prj.root / other, o)
        out.append(f"{other} 에 있던 훅을 뺌")
    strip_hooks(d)
    hooks = d.setdefault("hooks", {})
    for ev in EVENTS:
        hooks.setdefault(ev, []).append({"hooks": [{"type": "command", "command": command(team), "timeout": 30}]})
    if not team:
        _exclude(prj, target)
    _save(prj.root / target, d)
    out.append(f"{target} 에 훅 {len(EVENTS)}개를 넣음 (기록)")
    for f, c in confs.items():
        if not team and prj.git("ls-files", "--error-unmatch", f) is not None:
            out.append(f"{f} 는 커밋된 파일이라 고치지 않음. 여럿이 쓰려면 `share-info init --team`, 혼자 쓰려면 직접 더하세요: "
                       + json.dumps({SERVER: server(prj, team, f.startswith('.vscode'))}, ensure_ascii=False))
            continue
        if not team:
            _exclude(prj, f)
        c.setdefault(MCP_FILES[f], {})[SERVER] = server(prj, team, f.startswith(".vscode"))
        _save(prj.root / f, c)
        out.append(f"{f} 에 MCP 서버 '{SERVER}' 를 넣음 (꺼내 쓰기)")
    return out


def remove(prj: Project) -> list[str]:
    """설정만 뺀다. 기록은 지우지 않는다."""
    out = []
    for f in HOOK_FILES:
        d = _load(prj.root / f)
        if strip_hooks(d):
            _put(prj.root / f, d)
            out.append(f"{f} 에서 훅을 뺌")
    for f, key in MCP_FILES.items():
        d = _load(prj.root / f)
        if isinstance(d.get(key), dict) and d[key].pop(SERVER, None):
            if not d[key]:
                d.pop(key)
            _put(prj.root / f, d)
            out.append(f"{f} 에서 MCP 서버를 뺌")
    return out


def _put(path: Path, d: dict[str, Any]) -> None:
    _save(path, d) if d else path.unlink()


def _exclude(prj: Project, line: str) -> None:
    """개인 설정이 커밋되지 않게 이 컴퓨터의 .git/info/exclude 에 적는다."""
    if prj.git("ls-files", "--error-unmatch", line) is not None or prj.git("check-ignore", "-q", line) is not None:
        return
    p = common_dir(prj.root) / "info" / "exclude"
    old = p.read_text(encoding="utf-8") if p.is_file() else ""
    write_atomic(p, old + ("" if not old or old.endswith("\n") else "\n") + line + "\n")


def doctor(prj: Project) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []
    n = [f for f in HOOK_FILES if any(_ours(h) for g in (_load(prj.root / f).get("hooks") or {}).get("SessionStart", []) for h in g.get("hooks", []))]
    out.append((len(n) == 1, f"훅: {', '.join(n) or '없음. share-info init 을 실행하세요'}" + (" (두 곳에 있어 두 번 기록됨)" if len(n) > 1 else "")))
    m = [f for f, k in MCP_FILES.items() if SERVER in (_load(prj.root / f).get(k) or {})]
    out.append((bool(m), f"MCP: {', '.join(m) or '없음. 회사 정책으로 막혔다면 셸 명령만으로도 쓸 수 있습니다'}"))
    last = prj.one("SELECT tool, max(last) t FROM sessions")
    out.append((bool(last and last["t"]), f"마지막 기록: {last['t']} ({last['tool']})" if last and last["t"] else "아직 기록된 세션이 없음. Claude Code 나 Copilot 을 이 저장소에서 새로 여세요"))
    r = repo_root(home()) if home().exists() else None
    out.append((r is None, "이력 저장 위치: 저장소 밖" if r is None else f"이력이 저장소 안에 있음 ({r.name}). 커밋되지 않게 .gitignore 를 넣어 두었지만 SHARE_INFO_HOME 을 밖으로 옮기세요"))
    e = home() / "errors.log"
    out.append((not e.exists(), "훅 오류 없음" if not e.exists() else f"훅 오류 기록이 있음: {e}"))
    return out + server_link.status(prj)
