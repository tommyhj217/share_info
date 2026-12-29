"""바뀐 줄 확인: 고친 파이썬 줄이 시험에서 한 번이라도 돌았는지 본다.

시험이 모두 통과해도 새로 고친 줄을 아무 시험도 지나지 않았으면, 그 줄이 맞는지는 모른다.
무엇이 바뀌었는지는 git 에, 어느 줄이 돌았는지는 그 프로젝트의 coverage 에 묻고, 둘을 겹쳐 보는 것만 여기서 한다.
줄이 돌았다는 것이지 맞다는 뜻은 아니다. 화면에는 짧게만 쓴다. 에이전트가 읽는 글도 요청마다 값이 든다.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .checks import _TEST
from .store import Refused, git, repo_root

_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


def base_of(root: Path, base: str = "") -> str:
    """견줄 시작점: 이 브랜치가 갈라져 나온 커밋."""
    for b in [base] if base else [git(root, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD") or "", "origin/main", "main", "master"]:
        got = b and git(root, "merge-base", b, "HEAD")
        if got:
            return got
    raise Refused(f"견줄 곳을 찾지 못했습니다{f': {base}' if base else ''}. --base 에 브랜치나 커밋을 적어 주세요. 예: --base origin/main. 원격의 기본 브랜치를 알려 두려면 git remote set-head origin -a")


def changed(root: Path, base: str) -> dict[str, set[int]]:
    """base 뒤로 더하거나 고친 파이썬 줄. 커밋하지 않은 것과 새 파일도 넣고, 시험 파일은 뺀다."""
    out = git(root, "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv", "--diff-filter=d", "--src-prefix=a/", "--dst-prefix=b/", base, "--", "*.py", timeout=60)
    new = git(root, "ls-files", "-o", "--exclude-standard", "-z", "--", "*.py", timeout=60)
    if out is None or new is None:
        raise Refused("바뀐 줄을 git 에서 읽지 못했습니다.")
    got: dict[str, set[int]] = {}
    path, left = "", 0                                       # left: 이 묶음에서 아직 지나갈 더한 줄. '+++' 로 시작하는 코드 줄을 파일 이름으로 읽지 않게
    for line in out.splitlines():
        if left and line.startswith("+"):
            left -= 1
        elif line.startswith("+++ "):
            path = line[4:].rstrip("\t").strip('"').removeprefix("b/")
        elif m := _HUNK.match(line):
            left = int(m[2] or 1)
            got.setdefault(path, set()).update(range(int(m[1]), int(m[1]) + left))
    for p in filter(None, new.split("\0")):
        got[p] = set(range(1, len((root / p).read_bytes().splitlines()) + 1))
    return {p: n for p, n in got.items() if n and not _TEST.search(p)}


def statements(text: str) -> set[int]:
    """시험이 아예 열지 않은 파일에서 '돌 수 있는 줄'. 설명글과 빈 줄은 뺀다."""
    try:
        body = ast.parse(text)
    except SyntaxError:
        return set()
    return {n.lineno for n in ast.walk(body) if isinstance(n, ast.stmt) and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))}


def spans(nums: set[int]) -> str:
    out: list[list[int]] = []
    for n in sorted(nums):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(f"{a}-{b}" if b > a else f"{a}" for a, b in out)


def _python(name: str) -> str:
    exe = shutil.which(name) if name else shutil.which("python") or shutil.which("python3") or sys.executable
    if not exe:
        raise Refused(f"파이썬을 찾지 못했습니다: {name}")
    return exe


def ran(cwd: Path, args: list[str], python: str = "") -> tuple[int, str, dict[Path, tuple[set[int], set[int]]]]:
    """시험을 coverage 로 돌린다. (종료 코드, 출력, 파일마다 (돈 줄, 안 돈 줄))"""
    exe = _python(python)
    kw = {"cwd": cwd, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
    if subprocess.run([exe, "-c", "import coverage"], **kw).returncode:   # type: ignore[call-overload]
        raise Refused(f"이 프로젝트의 파이썬({exe})에 coverage 가 없습니다. 개발할 때만 쓰는 도구입니다: python -m pip install coverage")
    with tempfile.TemporaryDirectory(prefix="share-info-") as tmp:
        data, report = Path(tmp) / "data", Path(tmp) / "report.json"
        cov = [exe, "-m", "coverage"]
        r = subprocess.run([*cov, "run", f"--data-file={data}", "--source=.", *args], **kw)       # type: ignore[call-overload]
        out = r.stdout.decode("utf-8", "replace")
        if not data.exists():                                # 설정이 parallel 이면 조각으로 남는다
            subprocess.run([*cov, "combine", "-q", f"--data-file={data}", tmp], **kw)             # type: ignore[call-overload]
        j = subprocess.run([*cov, "json", "-q", "-i", "--fail-under=0", f"--data-file={data}", "-o", str(report)], **kw)     # type: ignore[call-overload]
        if not report.exists():
            raise Refused(f"돌린 줄을 읽지 못했습니다. {j.stdout.decode('utf-8', 'replace').strip()[-300:]}\n{out[-1500:]}")
        files = json.loads(report.read_text(encoding="utf-8"))["files"]
    return r.returncode, out, {(cwd / p.replace("\\", "/")).resolve(): (set(f["executed_lines"]), set(f["missing_lines"])) for p, f in files.items()}


def _own(cwd: Path, f: Path) -> str:
    """안에 따로 시험하는 프로젝트(pyproject.toml 이 있는 폴더)의 파일이면 그 폴더."""
    for d in f.parents:
        if d == cwd:
            return ""
        if (d / "pyproject.toml").is_file():
            return d.relative_to(cwd).as_posix()
    return ""


def check(cwd: Path, args: list[str], base: str = "", least: int = 80, python: str = "") -> tuple[bool, str]:
    root = repo_root(cwd)
    if not root:
        raise Refused("git 저장소 안에서 돌려 주세요.")
    if not args:
        raise Refused("-- 뒤에 시험 명령을 적어 주세요. 예: share-info lines -- -m pytest -q")
    want, apart = {}, set()
    for p, n in changed(root, base_of(root, base)).items():
        if (root / p).resolve().is_relative_to(cwd.resolve()):
            own = _own(cwd.resolve(), (root / p).resolve())
            if own:
                apart.add(own)
            else:
                want[p] = n
    code, out, seen = ran(cwd, args, python)
    tail = [x for x in out.splitlines() if x.strip()]
    if code:
        return False, "\n".join([*tail[-40:], f"시험이 실패했습니다 (종료 코드 {code}). 바뀐 줄은 시험이 통과한 뒤에 봅니다."])
    rows, hit, total, opened = [], 0, 0, 0
    for p, nums in sorted(want.items()):
        f = (root / p).resolve()
        did, not_did = seen.get(f) or (set(), statements(f.read_text(encoding="utf-8", errors="replace")))
        opened += bool(did)
        yes, no = nums & did, nums & not_did
        hit, total = hit + len(yes), total + len(yes) + len(no)
        if no:
            rows.append(f"- {p}: {len(yes) + len(no)}줄 가운데 {len(no)}줄이 안 돎 ({spans(no)})" + ("" if did else " · 시험이 이 파일을 열지 않음"))
    head = tail[-1:]
    if apart:
        rows.append(f"따로 시험하는 폴더의 바뀐 줄은 세지 않았습니다. 그 폴더에서 따로 돌리세요: {', '.join(sorted(apart))}")
    if not total:
        return True, "\n".join([*head, "바뀐 코드 줄이 없습니다." if not want else "바뀐 줄에 돌릴 코드가 없습니다.", *rows])
    pct = hit * 100 // total
    if not opened:
        rows.append("바뀐 파일을 하나도 열지 않았습니다. 설치된 사본을 시험했다면 `python -m pip install -e .` 로 설치한 뒤 다시 돌려 주세요.")
    return pct >= least, "\n".join([*head, f"바뀐 줄 {total}줄 가운데 {hit}줄이 시험에서 돌았습니다 ({pct}%, 기준 {least}%).", *rows])
