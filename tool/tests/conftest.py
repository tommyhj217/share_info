import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from share_info import hook, link, mcp  # noqa: E402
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
    for k in ("CLAUDECODE", "COPILOT_CLI", "AI_AGENT", "CLAUDE_CODE_SESSION_ID", "PI_SESSION_ID", "PI_CODING_AGENT", "SHARE_INFO_SESSION"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "home"


@pytest.fixture
def prj(tmp_path):
    return Project.register(make_repo(tmp_path / "가짜 저장소", **{"docs/rule.md": "FAKE 규칙: 단위는 mm\n"}))


def kinds(prj, kind):
    return [json.loads(e["data"]) for e in prj.all("SELECT data FROM events WHERE kind=? ORDER BY n", kind)]


def said(prj):
    """사람이 직접 적은 것 가운데 지금 유효한 것."""
    return [x["text"] for x in link.known(prj) if x["said"]]


def say(prj, text, sid="old"):
    """다른 세션에서 사람이 '결정: …' 으로 정해 둔 것."""
    hook.run({"hook_event_name": "UserPromptSubmit", "session_id": sid, "cwd": str(prj.root), "prompt": f"결정: {text}"}, {})


def claude(prj, event, sid="c", env=None, **x):
    return hook.run({"hook_event_name": event, "session_id": sid, "cwd": str(prj.root), **x}, env or {})


def copilot(prj, event, sid="p", env=None, **x):
    return hook.run({"hook_event_name": event, "session_id": sid, "timestamp": "2026-12-30T00:00:00Z", "cwd": str(prj.root), **x}, {"COPILOT_CLI": "1"} if env is None else env)


def ctx(out):
    return out.get("additionalContext") or out.get("hookSpecificOutput", {}).get("additionalContext", "")


class Client:
    """MCP 를 부르는 쪽."""

    def __init__(self, prj, name="claude-code"):
        self.s = mcp.Server(str(prj.root))
        self.s.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"clientInfo": {"name": name}}})

    def call(self, tool, bad=False, **args):
        r = self.s.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})["result"]
        assert r["isError"] is bad, r
        return r["content"][0]["text"]
