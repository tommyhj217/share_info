import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from share_info.store import Project  # noqa: E402


def git(root, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *a], cwd=root, check=True, capture_output=True, text=True).stdout


def make_repo(root, **files):
    root.mkdir(parents=True)
    for name, text in {"app.py": "x = 1\n", "tests/test_app.py": "def test_a():\n    assert True\n", **files}.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-qm", "init")
    return root


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARE_INFO_HOME", str(tmp_path / "home"))
    for k in ("SHARE_INFO_TASK", "CLAUDECODE", "COPILOT_CLI", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "home"


@pytest.fixture
def prj(tmp_path):
    return Project.register(make_repo(tmp_path / "가짜 저장소", **{"docs/rule.md": "FAKE 규칙: 단위는 mm\n"}))
