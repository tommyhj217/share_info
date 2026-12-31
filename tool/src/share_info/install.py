"""저장소에 켜고 끄기: 훅(기록)과 MCP(꺼내 쓰기).

- 훅은 `.claude/settings.local.json` 에 넣는다. Claude Code 와 Copilot(CLI 와 VS Code) 이 같은 파일을 읽는다.
- VS Code 채팅의 'Local' 방식은 사용자가 Enable 을 눌러야 그 파일의 훅을 부른다. 그래서 Local 에서만 적는 훅을 `.github/hooks` 에 따로
  넣는다. 두 파일이 다 불리는 곳에서는 한쪽이 아무것도 하지 않아 두 번 기록되지 않는다 (hook.py 의 _elsewhere_too).
- MCP 는 `.mcp.json` 에 넣는다. VS Code 채팅의 Copilot 방식도 이것을 직접 읽어, 편집기의 MCP 가 정책으로 막혀도 켜진다.
  `.vscode/mcp.json` 은 `.mcp.json` 을 모르는 옛 VS Code 를 위한 것이다. 새 VS Code 는 이름이 같으면 하나만 켠다.
- VS Code 채팅은 회사 정책으로 훅이 꺼져 있을 수 있다. 그때 에이전트가 MCP 로 직접 적도록 지침과 스킬을 `.github` 에 함께 넣는다.
- pi 는 확장 하나를 사용자 폴더(~/.pi/agent/extensions)에 넣고, 켤지는 프로젝트마다 project.json 에 적는다. `.pi/extensions` 는
  프로젝트를 믿는지 사람이 답해야 열리고 `pi -p` 에서는 묻지도 않고 빠져서, 기록이 조용히 안 될 수 있다.
- 이 컴퓨터의 경로가 들어가므로 개인용은 커밋되지 않게 한다. 이미 커밋된 `.mcp.json` 은 건드리지 않고 알린다.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import link
from .store import Project, Refused, common_dir, home, network_drive, prepare_home, registry, repo_root, write_atomic

EVENTS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop", "StopFailure", "PreCompact", "SessionEnd")
MARK, SERVER = "share_info hook", "share-info"
LOCAL_HOOKS = ".github/hooks/share-info.json"
LOCAL_EVENTS = ("sessionStart", "userPromptSubmitted", "postToolUse", "agentStop", "preCompact")
HOOK_FILES = (".claude/settings.local.json", ".claude/settings.json")
CHAT_FILES = {".github/instructions/share-info.instructions.md": "chat_instructions.md", ".github/skills/share-info/SKILL.md": "chat_skill.md"}
CHAT_OLD = ("e98e2139aa1345b9", "a29f5416720d540f")      # init 이 넣기 전에 손으로 복사하게 했던 첫 판
MCP_FILES = {".mcp.json": "mcpServers", ".vscode/mcp.json": "servers"}


def command() -> str:
    """지금 파이썬의 전체 경로 (VS Code 는 터미널의 PATH 를 모를 수 있다)."""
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


def server(prj: Project, vscode: bool = False) -> dict[str, Any]:
    args = ["-m", "share_info", "mcp", "--project", "${workspaceFolder}" if vscode else prj.root.as_posix()]
    return {"type": "stdio", "command": Path(sys.executable).as_posix(), "args": args, **({} if vscode else {"tools": ["*"]})}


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
    return MARK in c or c.startswith("share-info hook")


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


def _chat_ours(prj: Project, f: str) -> bool | None:
    """없으면 None. 우리가 넣은 그대로면 True, 사람이 고쳤거나 커밋한 것이면 False (건드리지 않는다)."""
    p = prj.root / f
    if not p.exists():
        return None
    if not p.is_file() or prj.git("ls-files", "--error-unmatch", f) is not None:
        return False
    return _print(p.read_bytes()) in {*CHAT_OLD, *prj.info.get("chat", []), _print(_chat_text(f).encode())}


def _print(raw: bytes) -> str:
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()[:16]


def _chat_text(f: str) -> str:
    return Path(__file__).with_name(CHAT_FILES[f]).read_text(encoding="utf-8")


def _chat_on(prj: Project) -> list[str]:
    out = []
    for f in CHAT_FILES:
        if _chat_ours(prj, f) is False:
            if _print((prj.root / f).read_bytes() if (prj.root / f).is_file() else b"") != _print(_chat_text(f).encode()):
                out.append(f"{f} 는 직접 고쳤거나 커밋된 파일이라 그대로 둠. 새것을 받으려면 지우고 다시 실행하세요")
            continue
        _exclude(prj, f)
        write_atomic(prj.root / f, _chat_text(f))
        out.append(f"{f} 를 넣음 (VS Code 채팅에서 훅이 꺼져 있을 때 에이전트가 직접 적게 하는 {'스킬 /share-info' if f.endswith('SKILL.md') else '지침'})")
    prj.info = {**prj.info, "chat": [_print(_chat_text(f).encode()) for f in CHAT_FILES]}       # 다음 판에서 우리가 넣은 것인지 가리려고
    write_atomic(prj.folder / "project.json", json.dumps(prj.info, ensure_ascii=False))
    return out


def _tidy(prj: Project, p: Path) -> None:
    """우리가 만든 빈 폴더를 치운다. 다른 것이 있으면 그대로 둔다."""
    p.unlink()
    with contextlib.suppress(OSError):
        for folder in p.parents:
            if folder == prj.root:
                break
            folder.rmdir()


def pi_file() -> Path:
    return Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent").expanduser() / "extensions" / "share-info.ts"


def pi_text() -> str:
    text = Path(__file__).with_name("pi_extension.ts").read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if x.startswith("const RUN"))
    return text.replace(line, f"const RUN: string[] = {json.dumps([Path(sys.executable).as_posix(), '-m', 'share_info'], ensure_ascii=False)}; // init 이 이 컴퓨터의 파이썬으로 바꿔 적는다")


def pi_install() -> str:
    write_atomic(pi_file(), pi_text())
    return f"{pi_file()} 에 pi 확장을 넣음"


def pi_on(prj: Project, mcp: bool = True) -> list[str]:
    prj.info = {**prj.info, "pi": {"mcp": mcp}}
    write_atomic(prj.folder / "project.json", json.dumps(prj.info, ensure_ascii=False))
    return [pi_install(), "이 저장소에서 pi 의 기록" + ("과 MCP 서버를" if mcp else "을") + " 켬. 켜지 않은 다른 저장소에서는 기록하지 않음"]


def pi_off(prj: Project) -> list[str]:
    if not prj.info.get("pi"):
        return []
    prj.info = {k: v for k, v in prj.info.items() if k != "pi"}
    write_atomic(prj.folder / "project.json", json.dumps(prj.info, ensure_ascii=False))
    out = ["이 저장소에서 pi 의 기록을 끔"]
    if not any(i.get("pi") for _, i in registry()) and not pi_remotes() and pi_file().is_file():
        pi_file().unlink()
        out.append(f"{pi_file()} 를 지움 (쓰는 저장소가 없음)")
    return out


def pi_remotes() -> dict[str, str]:
    try:
        got = json.loads((home() / "pi.json").read_text(encoding="utf-8")).get("remotes")
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def pi_remote(folder: Path, to: str) -> str:
    """PC 의 이 폴더에서 연 pi 는 그 서버의 폴더를 고친다고 적어 둔다. 비우면 지운다."""
    if to and not re.fullmatch(r"(?!-)(?:[^:\s/]|\[[^\]\s]*\])+:/.*", to):
        raise Refused("서버의 폴더를 사용자@서버:/경로 꼴로 적어 주세요. 예: share-info pi --ssh me@devserver:/home/me/proj")
    have = {k: v for k, v in pi_remotes().items() if k != str(folder)}
    if to:
        have[str(folder)] = to
    prepare_home()
    write_atomic(home() / "pi.json", json.dumps({"remotes": have}, ensure_ascii=False, indent=1) + "\n")
    return f"{folder} 에서 여는 pi 는 {to} 의 기록을 씀" if to else f"{folder} 에 적어 둔 서버를 지움"


def pi_waiting() -> list[str]:
    """pi 확장이 아직 보내지 못해 이 컴퓨터에 둔 것과, 저쪽이 받지 않아 빼 둔 것."""
    d, n = home() / "pi-waiting", {"wait": 0, "refused": 0}
    for f in d.glob("*.jsonl") if d.is_dir() else ():
        try:
            n["refused" if f.name == "refused.jsonl" else "wait"] += len(f.read_text(encoding="utf-8").splitlines())
        except OSError:
            continue
    return [x for x in (f"보내지 못한 pi 기록 {n['wait']}개가 이 컴퓨터에 있음. 같은 서버로 pi 를 열어 두면 다시 보냅니다 (90일까지)" if n["wait"] else "",
                        f"받지 않아 빼 둔 pi 기록 {n['refused']}개: {d / 'refused.jsonl'} (줄마다 까닭이 있음)" if n["refused"] else "") if x]


def pi_check(to: str) -> tuple[bool, str]:
    """적어 준 서버에 정말 기록할 수 있는지 pi 확장과 같은 방법으로 한 번 물어본다. 아무것도 적지 않는다."""
    host, _, folder = to.rpartition(":/")
    inner = f'cd {shlex.quote("/" + folder)} || exit 3; S="${{SHARE_INFO_HOME:-$HOME/.share-info}}/bin/share-info"; [ -x "$S" ] || S=share-info; exec "$S" doctor'
    try:
        r = subprocess.run(["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, f"sh -c {shlex.quote(inner)}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    except FileNotFoundError:
        return False, "이 컴퓨터에 ssh 명령이 없습니다"
    except subprocess.SubprocessError:
        return False, "서버가 1분 안에 답하지 않습니다"
    out, err = (x.decode("utf-8", "replace").strip() for x in (r.stdout, r.stderr))
    if r.returncode == 255:
        return False, f"서버에 접속하지 못했습니다. 비밀번호를 묻지 않는 키 방식으로 접속되는지 보세요 ({err[-200:]})"
    if r.returncode == 3:
        return False, f"서버에 /{folder} 폴더가 없습니다"
    if r.returncode == 127:
        return False, "서버에 share-info 가 없습니다. 서버의 그 저장소에서 설치하고 `share-info init --pi` 를 실행하세요"
    if "이 저장소에서 켜짐" in out:
        return True, "서버의 share-info 가 이 폴더의 pi 를 기록할 준비가 됐습니다"
    return False, "서버의 그 저장소에서 아직 pi 를 켜지 않았습니다. 서버에서 `share-info init --pi` 를 실행하세요" + (f" ({(err or out)[-200:]})" if r.returncode and (err or out) else "")


def _launcher() -> None:
    """SSH 로 명령만 돌리면 PATH 가 짧아 share-info 를 못 찾는 일이 많다. 자리가 정해진 실행 파일을 둔다."""
    if os.name == "nt":
        return
    p = prepare_home() / "bin" / "share-info"
    write_atomic(p, f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -m share_info "$@"\n')
    os.chmod(p, 0o700)


def init(prj: Project, mcp: bool = True, pi: bool = False) -> list[str]:
    """Claude Code, Copilot(CLI 와 VS Code) 을 함께 켠다. pi 는 깔려 있거나 시켰을 때."""
    target, other = HOOK_FILES
    d, o, out = _load(prj.root / target), _load(prj.root / other), []
    confs = {f: _load(prj.root / f) for f in (MCP_FILES if mcp else ())}  # 하나라도 깨졌으면 아무것도 쓰기 전에 멈춘다
    if strip_hooks(o):                                                  # 두 곳에 있으면 두 번 기록된다
        _save(prj.root / other, o)
        out.append(f"{other} 에 있던 훅을 뺌")
    strip_hooks(d)
    hooks = d.setdefault("hooks", {})
    for ev in EVENTS:
        hooks.setdefault(ev, []).append({"hooks": [{"type": "command", "command": command(), "timeout": 30}]})
    _exclude(prj, target)
    _save(prj.root / target, d)
    out.append(f"{target} 에 훅을 넣음 (저절로 기록. Claude Code 와 Copilot 이 함께 읽음)")
    if prj.git("ls-files", "--error-unmatch", LOCAL_HOOKS) is None:
        _exclude(prj, LOCAL_HOOKS)
        _save(prj.root / LOCAL_HOOKS, {"version": 1, "hooks": {ev: [{"type": "command", "command": f"{command()} local", "timeoutSec": 30}] for ev in LOCAL_EVENTS}})
        out.append(f"{LOCAL_HOOKS} 에 훅을 넣음 (VS Code 채팅의 'Local' 방식에서만 기록)")
    else:
        out.append(f"{LOCAL_HOOKS} 는 커밋된 파일이라 고치지 않음. 컴퓨터마다 경로가 다르니 커밋에서 빼고 다시 실행하세요")
    for f, c in confs.items():
        if prj.git("ls-files", "--error-unmatch", f) is not None:
            out.append(f"{f} 는 커밋된 파일이라 고치지 않음. 직접 더하세요: " + json.dumps({SERVER: server(prj, f.startswith('.vscode'))}, ensure_ascii=False))
            continue
        _exclude(prj, f)
        c.setdefault(MCP_FILES[f], {})[SERVER] = server(prj, f.startswith(".vscode"))
        _save(prj.root / f, c)
        out.append(f"{f} 에 MCP 서버 '{SERVER}' 를 넣음 (찾기와 직접 적기{', VS Code 용' if f.startswith('.vscode') else ''})")
    if mcp:                                                             # 둘 다 MCP 도구를 부르라는 글이라 MCP 없이는 넣지 않는다
        out += _chat_on(prj)
    if pi or prj.info.get("pi") or shutil.which("pi"):
        out += pi_on(prj, mcp)
    _launcher()
    return out + _far(prj)


def _far(prj: Project) -> list[str]:
    out = []
    if kind := network_drive(home()):
        out.append(f"주의: 이력 저장 위치가 네트워크 드라이브({kind})입니다. 두 컴퓨터가 함께 쓰면 기록이 깨질 수 있으니 컴퓨터마다 SHARE_INFO_HOME 을 자기 디스크로 정하세요")
    if kind := network_drive(prj.root):
        out.append(f"주의: 이 저장소는 네트워크 드라이브({kind})에 있습니다. 서버에서도 이 저장소로 일한다면 기록이 둘로 나뉩니다. 서버에서 `share-info init` 을 하고, 이 컴퓨터의 pi 는 `share-info pi --ssh 사용자@서버:/경로` 로 그 기록을 쓰게 하세요")
    return out


def remove(prj: Project) -> list[str]:
    """설정만 뺀다. 기록은 지우지 않는다."""
    out = []
    for f in HOOK_FILES:
        d = _load(prj.root / f)
        if strip_hooks(d):
            _put(prj.root / f, d)
            out.append(f"{f} 에서 훅을 뺌")
    if (p := prj.root / LOCAL_HOOKS).is_file() and prj.git("ls-files", "--error-unmatch", LOCAL_HOOKS) is None:
        _tidy(prj, p)
        out.append(f"{LOCAL_HOOKS} 를 지움")
    for f in CHAT_FILES:
        if (ours := _chat_ours(prj, f)) is not None:
            if ours:
                _tidy(prj, prj.root / f)
            out.append(f"{f} 를 지움" if ours else f"{f} 는 직접 고쳤거나 커밋된 파일이라 그대로 둠")
    for f, key in MCP_FILES.items():
        d = _load(prj.root / f)
        if isinstance(d.get(key), dict) and d[key].pop(SERVER, None):
            if not d[key]:
                d.pop(key)
            _put(prj.root / f, d)
            out.append(f"{f} 에서 MCP 서버를 뺌")
    return out + pi_off(prj)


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
    here = (prj.root / LOCAL_HOOKS).is_file()
    out.append((here, f"VS Code 채팅의 'Local' 방식: 훅 {'있음' if here else '없음. share-info init 을 다시 실행하세요'}"))
    m = [f for f, k in MCP_FILES.items() if SERVER in (_load(prj.root / f).get(k) or {})]
    out.append((bool(m), f"MCP: {', '.join(m) or '없음. 회사 정책으로 막혔다면 훅만으로도 기록됩니다'}" + (" (VS Code 목록에 둘로 보이고 하나가 꺼져 있는 것은 정상)" if len(m) > 1 else "")))
    if m:
        chat = [f for f in CHAT_FILES if (prj.root / f).is_file()]
        out.append((len(chat) == 2, "VS Code 채팅의 지침과 스킬: " + ("있음" if len(chat) == 2 else "빠짐. share-info init 을 다시 실행하세요")))
    if prj.info.get("pi") or shutil.which("pi"):
        f = pi_file()
        ok = bool(prj.info.get("pi")) and f.is_file() and f.read_text(encoding="utf-8") == pi_text()
        out.append((ok, "pi: 확장이 있고 이 저장소에서 켜짐" if ok else "pi: 이 저장소에서 켜지 않음. share-info init --pi 를 실행하세요" if not prj.info.get("pi")
                    else f"pi: 확장이 {'없음' if not f.is_file() else '이 share-info 와 다른 판'}. share-info pi 를 실행하세요 ({f})"))
    out += [(False, x) for x in pi_waiting()]
    out += [(False, x.removeprefix("주의: ")) for x in _far(prj)]
    seen = prj.all("SELECT tool, max(last) t FROM sessions GROUP BY tool ORDER BY t DESC")
    out.append((bool(seen), "마지막 기록: " + ", ".join(f"{r['tool']} {r['t']}" for r in seen) if seen else "아직 기록된 세션이 없음. Claude Code, Copilot, pi 가운데 쓰는 것을 이 저장소에서 새로 여세요"))
    r = repo_root(home()) if home().exists() else None
    out.append((r is None, "이력 저장 위치: 저장소 밖" if r is None else f"이력이 저장소 안에 있음 ({r.name}). 커밋되지 않게 .gitignore 를 넣어 두었지만 SHARE_INFO_HOME 을 밖으로 옮기세요"))
    e = home() / "errors.log"
    out.append((not e.exists(), "훅 오류 없음" if not e.exists() else f"훅 오류 기록이 있음: {e}"))
    return out + link.status(prj)
