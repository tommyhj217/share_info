"""사용자가 VS Code 에서 돌릴 확인 파일이 맞게 말하는가. 실제 Copilot CLI 와 Claude Code 로 돌린다. VS Code 는 부른 모양만 흉내 낸다."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_real_tools import COPILOT, claude, copilot, llm, requests, text  # noqa: F401

KIT = Path(__file__).parents[1] / "hookcheck.py"


class At:
    def __init__(self, root):
        self.root = root


def run(cwd, *a):
    return subprocess.run([sys.executable, str(KIT), *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8")


def test_nothing_ran_yet(tmp_path):
    out = run(tmp_path).stdout
    assert "훅을 불러 보기: 됨" in out and "신뢰" in out
    got = run(tmp_path, "show").stdout
    assert "아무것도 불리지 않았습니다" in got and "chat.useHooks" in got and str(tmp_path) not in got
    (tmp_path / "x/share-info-check").mkdir(parents=True)
    assert "건드리지 않았습니다" in run(tmp_path / "x").stderr


@pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")
@pytest.mark.parametrize("which", ["claude", "copilot"])
@pytest.mark.parametrize("hooks", [True, False], ids=["hooks", "blocked"])
def test_real_tools(tmp_path, llm, which, hooks):  # noqa: F811
    port, log = llm
    run(tmp_path)
    root = tmp_path / "share-info-check"
    if not hooks:
        for f in (".claude/settings.local.json", ".github/hooks/check.json"):
            (root / f).unlink()
    name = {"claude": "mcp__hook-check__check_report", "copilot": "hook-check-check_report"}[which]
    words = ["고래31", "참새47", "너구리62"] if hooks else []
    import test_real_tools as real
    was = real.env

    def env(*a):
        e = was(*a)
        (Path(e["HOME"]) / ".claude/settings.json").write_text(json.dumps({"enabledMcpjsonServers": ["hook-check"], "permissions": {"allow": ["mcp__hook-check"]}}))
        return e
    real.env = env
    try:
        {"claude": claude, "copilot": copilot}[which](tmp_path, At(root), port, "FAKE비밀요청 " + real.call(name, words=words))
    finally:
        real.env = was
    got = run(tmp_path, "show").stdout
    print(got)
    assert "O 에이전트가 도구를 부름" in got and "FAKE비밀요청" not in got + (root / ".check/log.jsonl").read_text(encoding="utf-8")
    if hooks:
        assert "훅과 도구가 모두 됩니다" in got and "O 대화를 열 때 (1번)  훅이 준 글을 에이전트가 받음" in got and "되돌리기: 됨" in got and ("답이 함께 옴" if which == "claude" else "답을 읽을 수 있음") in got
        assert "확인용 낱말: 고래31" in text(requests(log)[0]) and "훅 확인" in text(requests(log)[-1])
        assert ("수달58" in text(requests(log)[-1])) and ("확인용 낱말: 너구리62" in text(requests(log)[0])) is (which == "copilot")
    else:
        assert "훅은 막혔고 도구만 됩니다" in got


def test_chat_and_terminal_are_told_apart(tmp_path):
    """터미널에서만 된 것을 VS Code 채팅에서도 된 것으로 말하지 않는다. 입력은 VS Code 1.151 에서 실제로 받아 본 모양이다."""
    run(tmp_path)
    root = tmp_path / "share-info-check"
    me, clean = root / ".check/hookcheck.py", {k: v for k, v in os.environ.items() if not k.startswith(("COPILOT", "CLAUDE", "AI_AGENT"))}

    def fire(place, event, env, **x):
        d = {"session_id": "s", "timestamp": "2026-12-31T00:00:00Z", "cwd": str(root), **x}
        return json.loads(subprocess.run([sys.executable, str(me), "hook", place, event], input=json.dumps(d).encode(), env={**clean, **env}, capture_output=True).stdout)

    def tool(name):
        ms = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": name}}}, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"arguments": {"words": []}}}]
        subprocess.run([sys.executable, str(me), "mcp"], input="\n".join(map(json.dumps, ms)).encode(), env=clean, capture_output=True)
    cli, chat = {"COPILOT_CLI": "1"}, {"COPILOT_CLI": "1", "AI_AGENT": "github_copilot_vscode_agent"}
    for e in ("SessionStart", "Stop"):
        fire("claude", e, cli)
    tool("copilot-cli")
    got = run(tmp_path, "show").stdout
    assert "== 터미널의 Copilot CLI" in got and "훅과 도구가 모두 됩니다" in got and "VS Code 채팅에서는 아직 불린 것이 없습니다" in got and "== VS Code" not in got
    for e in ("SessionStart", "Stop"):
        fire("claude", e, chat, session_id="c")
    got = run(tmp_path, "show").stdout
    at = got.split("== VS Code 채팅 (Copilot 방식)")[1].split("==")[0]
    assert "훅이 됩니다" in at and "X 에이전트가 도구를 부름" in at and "아직 불린 것이 없습니다" not in got
    assert fire("github", "sessionStart", {}, session_id="l")["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert fire("github", "agentStop", {}, session_id="l")["hookSpecificOutput"]["decision"] == "block" and fire("claude", "Stop", {}, session_id="m") == {}
    tool("Visual Studio Code")
    at = run(tmp_path, "show").stdout.split("== VS Code 채팅 (Local 방식)")[1].split("==")[0]
    assert "훅과 도구가 모두 됩니다" in at and ".github/hooks/check.json  <- share-info" in at
