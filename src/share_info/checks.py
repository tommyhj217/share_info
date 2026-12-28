"""완료 기준을 확인하는 명령.

- 명령은 사람이 허락한 것만 돌린다. 에이전트는 제안만 한다. 그러지 않으면 도구의 명령 허락 단계를 MCP 로 돌아가는 길이 된다.
- 결과는 종료 코드로 정하고, '그때의 코드' 지문과 함께 남긴다. 코드가 바뀌면 그 통과는 옛것이 된다.
- 시험이 하나도 안 돌았으면 통과가 아니라 '모름' 이다.
- 시험을 '어떻게 돌릴지' 정하는 파일도 시험만큼 중요하다. 그것이 바뀌면 통과해도 사람이 본다 (work.py).
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Iterable

from .redact import clip
from .store import Project, Refused, common_dir, now

NAME = re.compile(r"[a-z0-9][a-z0-9_\-]{0,30}")
_JUNK = re.compile(r"(?:^|/)(?:__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|node_modules|\.venv|venv)/")
_TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]*$|(?:_test|\.test|\.spec|Tests?)\.[a-z]+$")
_NONE = re.compile(r"no tests ran|collected 0 items|Ran 0 tests|No tests found|no test files|\b0 passing\b|Total tests: 0", re.I)
_NOCMD = re.compile(r"is not recognized as an internal or external command|내부 또는 외부 명령, 실행할 수 있는 프로그램")   # 윈도우는 종료 코드 1 로만 알린다
_PASSED = re.compile(r"(\d+) (?:passed|passing)|Ran (\d+) tests?|Tests:\s+(?:.*?)(\d+) passed", re.I)

# 확인을 어떻게 돌릴지 정하는 파일. 이름만 보고 가린다. 의존성만 바꿔도 걸리지만, 놓치는 것보다 한 번 더 묻는 쪽을 골랐다
_SETUP = re.compile(r"""(?:^|/)(?:
    conftest\.py | \.?pytest\.(?:ini|toml) | pytest\.py | tox\.ini | noxfile\.py | setup\.cfg | pyproject\.toml | \.coveragerc | (?:site|user)customize\.py
  | \.?mypy\.ini | \.?ruff\.toml | \.flake8 | \.?pylintrc(?:\.toml)?
  | (?:gnu)?makefile | [^/]+\.mk | \.?justfile | taskfile\.ya?ml | cmakelists\.txt
  | package\.json | (?:jest|vitest|vite|playwright|cypress|karma|wdio|eslint|babel)\.(?:config|conf|workspace)\.[^/]+ | \.(?:mocharc|eslintrc|babelrc)(?:\.[^/]+)? | tsconfig[^/]*\.json
  | cargo\.toml | pom\.xml | (?:build|settings)\.gradle(?:\.kts)? | [^/]+\.runsettings | directory\.build\.(?:props|targets)
  | \.gitlab-ci\.yml | jenkinsfile | azure-pipelines[^/]*\.ya?ml )$
  | ^\.github/(?:workflows|actions)/""", re.I | re.X)
_RUNNERS = {"python", "python3", "py", "bash", "sh", "zsh", "dash", "pwsh", "powershell", "node", "deno", "bun", "tsx", "ts-node", "ruby", "perl", "php", "source", "."}
_SHELLS = {"bash", "sh", "zsh", "dash"}
_WRAPPERS = {"uv", "poetry", "pipenv", "hatch", "pdm", "run", "npx", "env", "time", "timeout", "nice", "nohup", "sudo", "exec", "command", "call", "cmd", "start", "xvfb-run", "coverage"}
_TARGETS = {"pytest", "unittest", "py_compile", "compileall", "ruff", "mypy", "pyright", "flake8", "pylint", "black", "isort", "eslint", "tsc", "prettier", "shellcheck"}   # 뒤에 적힌 파일이 확인할 대상인 도구
_CONF = re.compile(r"-c|-f|-p|--?[\w\-]*(?:config|rcfile|settings|project)[\w\-]*", re.I)


# ---- 코드 지문
def tree(prj: Project, wait: float = 12) -> dict[str, str] | None:
    """지금 작업 폴더에 있는 모든 파일의 지문 (커밋 안 한 것 포함, 무시한 것 제외). 저장소에는 아무것도 쓰지 않는다."""
    tmp = Path(tempfile.mkdtemp(prefix="share-info-"))
    try:
        idx = prj.git("rev-parse", "--git-path", "index")
        if idx and (prj.root / idx).is_file():
            shutil.copy2(prj.root / idx, tmp / "index")
        (tmp / "objects").mkdir()
        env = {"GIT_INDEX_FILE": str(tmp / "index"), "GIT_OBJECT_DIRECTORY": str(tmp / "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(common_dir(prj.root) / "objects")}
        if prj.git("add", "-A", ".", env=env, timeout=wait) is None:
            return None
        out = prj.git("ls-files", "-s", "-z", env=env, timeout=wait)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return None if out is None else _parse(out)


def head_tree(prj: Project, commit: str = "HEAD") -> dict[str, str] | None:
    out = prj.git("ls-tree", "-r", "-z", commit, timeout=30)
    return None if out is None else _parse(out)


def _parse(out: str) -> dict[str, str]:
    """'100644 <지문> 0\\t경로' 와 '100644 blob <지문>\\t경로' 를 같은 모양으로."""
    got = {}
    for line in filter(None, out.split("\0")):
        head, _, path = line.partition("\t")
        f = head.split()
        if len(f) == 3 and not _JUNK.search(path):
            got[path] = f"{f[0]} {f[2] if f[1] in ('blob', 'commit') else f[1]}"
    return got


def digest(files: dict[str, str] | None) -> str:
    """'' 는 모름."""
    return "" if files is None else hashlib.sha256("\n".join(f"{p}\0{v}" for p, v in sorted(files.items())).encode()).hexdigest()[:20]


def test_files(files: dict[str, str] | None) -> dict[str, str]:
    return {p: v for p, v in (files or {}).items() if _TEST.search(p)}


def setup_files(paths: Iterable[str], commands: Iterable[str] = (), guard: Iterable[str] = ()) -> set[str]:
    """확인을 어떻게 돌릴지 정하는 파일: 알려진 설정 파일, 확인 명령이 바로 부르는 파일, 사람이 더 정한 것."""
    paths = set(paths)
    out = {p for p in paths if _SETUP.search(p) or any(within(p, g) for g in guard)}
    for c in commands:
        out |= _called(c, paths)
    return out


def repo_path(text: str, what: str = "guard") -> str:
    """사람이나 에이전트가 적은 저장소 안의 폴더나 파일."""
    x = clip(text.strip().replace("\\", "/").removeprefix("./").rstrip("/") or text.strip()[:1], 200)
    if x in ("", ".") or x.startswith(("/", "..")) or re.match(r"[a-z]:", x, re.I) or "\n" in x:
        raise Refused(f"{what} 는 저장소 안의 폴더나 파일입니다. 예: src/convert, tests/*.py")
    return x


def within(path: str, area: str) -> bool:
    """폴더 안에 있거나 이름 모양이 맞는가."""
    return path == area or path.startswith(area.rstrip("/") + "/") or fnmatch(path, area)


def _called(command: str, paths: set[str], where: tuple[str, ...] = ("",)) -> set[str]:
    """확인 명령이 실행하는 파일과 설정으로 받는 파일. `timeout 60 bash ci/check.sh`, `(cd web && ./go.sh)`, `python -m tools.check`.
    확인할 대상으로 적은 파일은 고치는 것이 일이므로 넣지 않는다 (`ruff check app.py`, `bash ci/check.sh app.py`, `grep -q 9 app.py`).
    그 파일이 또 부르는 것까지는 따라가지 않는다."""
    lex = shlex.shlex(command.replace("\\", "/"), posix=True, punctuation_chars=True)
    lex.whitespace_split, lex.commenters = True, ""
    try:
        words = list(lex)
    except ValueError:                                       # 따옴표가 맞지 않음
        words = re.findall(r"[();|&]+|[^\s();|&'\"]+", command.replace("\\", "/"))
    out: set[str] = set()
    part: list[str] = []
    for w in [*words, ";"]:
        if not re.fullmatch(r"[();|&<>]+", w):
            part.append(w)
            continue
        if part[:1] in (["cd"], ["pushd"]):
            where = (*where, os.path.join(where[-1], part[-1]))
        elif part:
            out |= _part(part, paths, where)
        part = []
    return out


def _part(words: list[str], paths: set[str], where: tuple[str, ...]) -> set[str]:
    def find(*names: str) -> set[str]:
        return {p for n in names if n for d in where if (p := os.path.normpath(os.path.join(d, n)).replace("\\", "/")) in paths}

    def base(w: str) -> str:
        return re.sub(r"\.exe$|(?<=^python3)\.\d+$", "", w.rsplit("/", 1)[-1].lower())

    while words and re.fullmatch(r"\w+=.*", words[0]):
        words = words[1:]
    out: set[str] = set()
    for w, nxt in zip(words, words[1:] + [""]):
        key, eq, value = w.partition("=")
        if _CONF.fullmatch(key):
            out |= find(value if eq else nxt)
    names = ["" if n and w in (".", "source") else base(w) for n, w in enumerate(words)]      # `pytest .` 의 점은 폴더다
    if any(n in _TARGETS and not _RUNNERS & set(names[i:]) for i, n in enumerate(names)):      # `uv run --with pytest python …` 의 pytest 는 대상이 아니다
        return out
    runner = ""
    wrapped = bool(words) and names[0] in _WRAPPERS
    for n, w in enumerate(words):
        if names[n] in _RUNNERS and not runner:
            runner = names[n]
        elif runner and re.fullmatch(r"-[a-z]*c|-e|--eval|-p|--print", w):
            return out | (_called(words[n + 1], paths, where) if runner in _SHELLS and n + 1 < len(words) else set())
        elif runner and w == "-m":
            m = "".join(words[n + 1:n + 2]).replace(".", "/")
            return out | find(*(f"{d}{m}{end}" for d in ("", "src/") for end in (".py", "/__main__.py")))
        elif (runner or wrapped or n == 0) and (hit := find(w)):
            return out | hit
    return out


# ---- 등록
def propose(prj: Project, name: str, command: str, by: str, timeout: int = 900) -> str:
    """사람이 적으면 바로 쓰고, 에이전트가 적으면 제안으로만 둔다."""
    name, command = name.strip().lower(), command.strip()
    if not NAME.fullmatch(name):
        raise Refused("확인 이름은 영문 소문자·숫자·-·_ 로 31자까지입니다. 예: tests")
    if not command or "\n" in command or len(command) > 500:
        raise Refused("확인 명령은 한 줄, 500자까지입니다.")
    if clip(command, 600) != command:
        raise Refused("명령에 비밀값처럼 보이는 글이 있습니다. 환경 변수로 빼 주세요.")
    old = prj.one("SELECT * FROM checks WHERE name=?", name)
    if by != "person" and old:
        if old["command"] == command:
            return old["state"]
        raise Refused(f"확인 '{name}' 은 이미 `{old['command']}` 로 정해져 있습니다. 바꾸려면 다른 이름으로 제안하거나 사람에게 부탁하세요.")
    state = "approved" if by == "person" else "proposed"
    prj.db.execute("INSERT OR REPLACE INTO checks(name,command,state,by,t,timeout) VALUES(?,?,?,?,?,?)", (name, command, state, by, now(), timeout))
    prj.log("check", {"name": name, "command": command, "state": state, "by": by})
    return state


def decide(prj: Project, name: str, ok: bool) -> None:
    if not prj.db.execute("UPDATE checks SET state=? WHERE name=?", ("approved" if ok else "rejected", name)).rowcount:
        raise Refused(f"확인 '{name}' 이 없습니다.")
    prj.log("check", {"name": name, "state": "approved" if ok else "rejected", "by": "person"})


# ---- 돌리기
def run(prj: Project, name: str) -> dict[str, Any]:
    c = prj.one("SELECT * FROM checks WHERE name=?", name)
    if not c:
        raise Refused(f"확인 '{name}' 이 없습니다.")
    if c["state"] != "approved":
        raise Refused(f"확인 '{name}' (`{c['command']}`) 은 사람이 아직 허락하지 않았습니다. 사용자가 터미널에서 `share-info approve {name}` 을 실행해야 합니다.")
    before, t0 = tree(prj, 120), time.monotonic()
    code, out = _execute(c["command"], prj.root, int(c["timeout"]))
    secs, after = round(time.monotonic() - t0, 2), tree(prj, 120)
    n = [int(next(g for g in m if g)) for m in _PASSED.findall(out)]
    passed = n[-1] if n else None
    if code is None:
        result, why = "unknown", f"{c['timeout']}초 안에 끝나지 않음"
    elif code in (126, 127) or (os.name == "nt" and code and (code == 9009 or _NOCMD.search(out))):
        result, why = "unknown", "명령을 실행하지 못함 (설치·경로 확인)"
    elif _NONE.search(out) and not passed:
        result, why = "unknown", "시험이 하나도 돌지 않음"
    elif code != 0:
        result, why = "fail", f"종료 코드 {code}"
    else:
        result, why = "pass", ""
    if before is not None and after is not None and any(after.get(p) != v for p, v in before.items()):
        result, why = "unknown", "확인하는 동안 코드가 바뀜"
    row = dict(t=now(), chk=name, command=c["command"], result=result, why=why, exit=code, secs=secs, passed=passed,
               code=digest(after), commit_id=prj.head(), tail=clip(out[-6000:], 6000)[-1500:])
    row["id"] = prj.add("runs", **row)
    return row


def _execute(command: str, cwd: Path, timeout: int) -> tuple[int | None, str]:
    """사람이 허락한 글자 그대로 셸에서 돌린다. 시간이 지나면 자식까지 멈춘다."""
    kw: dict[str, Any] = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryFile() as f:
        p = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, **kw)
        try:
            code: int | None = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = None
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            else:
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 200_000))
        raw = f.read()
    try:
        return code, raw.decode("utf-8")
    except UnicodeDecodeError:
        return code, raw.decode("cp949" if sys.platform == "win32" else "utf-8", "replace")
