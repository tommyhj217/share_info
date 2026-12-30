"""실제 Claude Code 와 Copilot CLI, pi 를 가짜 모델로 돌려, 훅·MCP 로 이력이 쌓이고 이어지는지 본다.

    SHARE_INFO_REAL=1 COPILOT_BIN=… PI_BIN=… python -m pytest -q tests/test_real_tools.py

두 CLI 가 깔려 있어야 한다. pi 가 없으면 pi 가 끼는 것만 건너뛴다. 모델 호출은 이 컴퓨터의 가짜 서버(fake_llm.py)로만 가고, 설정은 임시 홈에 둔다.
모델이 받은 글을 잘 따르는지, 도구를 스스로 부르는지는 여기서 알 수 없다. 받은 요청과 불린 뒤의 결과까지만 확인한다.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import Client, kinds, say

from share_info import install, link

CLAUDE, COPILOT = os.environ.get("CLAUDE_BIN") or shutil.which("claude"), os.environ.get("COPILOT_BIN") or shutil.which("copilot")
pytestmark = pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and CLAUDE and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")


@pytest.fixture
def llm(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = tmp_path / "llm"
    p = subprocess.Popen([sys.executable, str(Path(__file__).with_name("fake_llm.py")), str(port), str(log)])
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close()
            break
        except OSError:
            time.sleep(0.05)
    yield port, log
    p.terminate()


def env(tmp_path, prj, port):
    h = tmp_path / "toolhome"
    (h / ".copilot").mkdir(parents=True, exist_ok=True)
    (h / ".claude").mkdir(exist_ok=True)
    (h / ".copilot" / "config.json").write_text(json.dumps({"trustedFolders": [str(prj.root)]}), encoding="utf-8")
    # 사람이 MCP 서버를 써도 된다고 답한 상태
    (h / ".claude" / "settings.json").write_text(json.dumps({"enabledMcpjsonServers": ["share-info"]}), encoding="utf-8")
    keep = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "SHARE_INFO_HOME", "SHARE_INFO_ALONE", "COMSPEC", "PATHEXT") if k in os.environ}
    return {**keep, "PYTHONPATH": str(Path(__file__).parents[1] / "src"), "HOME": str(h), "USERPROFILE": str(h), "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": "fake", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "COPILOT_OFFLINE": "true", "COPILOT_PROVIDER_BASE_URL": f"http://127.0.0.1:{port}/v1", "COPILOT_PROVIDER_TYPE": "openai", "COPILOT_PROVIDER_API_KEY": "fake", "COPILOT_MODEL": "gpt-6"}


def go(args, prj, e):
    r = subprocess.run(args, cwd=prj.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, env=e)
    assert r.returncode == 0, r.stdout + r.stderr


def claude(tmp_path, prj, port, prompt):
    go([CLAUDE, "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", "Bash Write mcp__share-info"], prj, env(tmp_path, prj, port))


def copilot(tmp_path, prj, port, prompt):
    go([COPILOT, "-p", prompt, "--allow-all-tools"], prj, env(tmp_path, prj, port))


def requests(log):
    got = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log.glob("*.json"))]
    return [g["body"] for g in got if "count_tokens" not in g["path"]]


def text(x):
    return json.dumps(x, ensure_ascii=False)


def call(name, **args):
    return f"[[tool:{name} {json.dumps(args, ensure_ascii=False)}]]"


def save(tool, *items):
    return call({"claude": "mcp__share-info__", "copilot": "share-info-", "pi": "mcp__share_info__"}[tool] + "record_save", items=[{"kind": k, "text": t} for k, t in items])


@pytest.mark.parametrize("order", [("pi", "claude", "copilot"), ("claude", "copilot", "pi"), ("copilot", "pi", "claude")], ids="-".join)
def test_three_tools_share_one_history(prj, tmp_path, llm, monkeypatch, order):
    """앞 도구가 답의 표지로 남긴 것을 다음 도구가 첫 요청부터 받고, 그 파일을 고칠 때 안 된 것을 안다. 한 일은 한 번씩만 남는다."""
    from test_pi import PI, Pi
    if not PI:
        pytest.skip("pi 가 필요")
    port, log = llm
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    pi = Pi(tmp_path, port, prj.root)
    install.init(prj, pi=True)
    ask = {"claude": lambda t: claude(tmp_path, prj, port, t), "copilot": lambda t: copilot(tmp_path, prj, port, t), "pi": lambda t: pi("-p", t)}
    write = {"claude": lambda f, x="1": call("Write", file_path=str(prj.root / f), content=f"x = {x}\n"), "pi": lambda f, x="1": call("write", path=f, content=f"x = {x}\n"),
             "copilot": lambda f, x="1": call("apply_patch", input=f"*** Begin Patch\n*** Add File: {prj.root / f}\n+x = {x}\n*** End Patch")}
    a, b, c = order
    ask[a]("FAKE 첫째 [[say 한 일: FAKE one 을 만듦\n정한 것: FAKE 단위 = mm\n이유: FAKE 도면이 mm\n안 된 것: FAKE two.py 를 먼저 만들면 안 됨 (이유: FAKE 순서)\n남은 일: FAKE 둘째가 할 일]] " + write[a]("one.py"))
    n = len(requests(log))
    ask[b]("FAKE 둘째 " + write[b]("two.py") + save(b, ("done", "FAKE two 를 만듦"), ("next", "FAKE 셋째가 할 일")))
    got = requests(log)[n:]
    assert all(w in text(got[0]) for w in ("FAKE 둘째가 할 일", "FAKE 단위 = mm", "FAKE 도면이 mm", "정한 것:"))
    n = len(requests(log))
    ask[c]("FAKE 셋째 " + write[c]("three.py"))
    first = text(requests(log)[n])
    assert "FAKE 셋째가 할 일" in first and "FAKE 단위 = mm" in first
    ko = {"claude": "claude-code", "copilot": "copilot-cli", "pi": "pi"}
    assert [x["tool"] for x in prj.all("SELECT tool FROM sessions ORDER BY started, rowid")] == [ko[x] for x in order]      # MCP 로 적은 것도 제 세션에
    assert [p["text"][:7] for p in kinds(prj, "prompt")] == ["FAKE 첫째", "FAKE 둘째", "FAKE 셋째"] and not [p for p in kinds(prj, "prompt") if p.get("by")]
    assert len(kinds(prj, "edit")) == 3 and len(kinds(prj, "item")) == 2
    assert not (Path(os.environ["SHARE_INFO_HOME"]) / "errors.log").exists()


@pytest.mark.parametrize("which", ["claude", "copilot"])
def test_asked_once_to_leave_the_points(prj, tmp_path, llm, which):
    """파일을 셋 고치고 정리 없이 끝내려 하면 한 번 부탁하고, 그 답이 요점이 된다."""
    port, log = llm
    install.init(prj)
    f = (lambda i: call("Write", file_path=str(prj.root / f"f{i}.py"), content="x")) if which == "claude" else (lambda i: call("apply_patch", input=f"*** Begin Patch\n*** Add File: {prj.root}/f{i}.py\n+x = 1\n*** End Patch"))
    {"claude": claude, "copilot": copilot}[which](tmp_path, prj, port, "FAKE " + "".join(map(f, range(3))))
    assert len(kinds(prj, "nudge")) == 1 and "프로젝트 위키에 남을 정리가" in text(requests(log)[-1])
    assert [p["text"][:4] for p in kinds(prj, "prompt")] == ["FAKE"], kinds(prj, "prompt")      # 부탁한 글을 사용자의 말로 적지 않는다
    assert {"FAKE 파일을 셋으로 나눈다", "FAKE 큰 자료로 보기"} <= {x["text"] for x in link.known(prj)}


@pytest.mark.parametrize("which", ["claude", "copilot"])
def test_without_hooks_the_tool_alone_leaves_them(prj, tmp_path, llm, which):
    """회사 정책으로 훅이 막힌 것처럼: MCP 만으로도 적히고 다음 세션이 찾는다."""
    port, log = llm
    install.init(prj)
    (prj.root / ".claude/settings.local.json").unlink()
    run = {"claude": claude, "copilot": copilot}[which]
    run(tmp_path, prj, port, "FAKE " + save(which, ("decision", "FAKE 길이 단위 = mm")))
    s = prj.all("SELECT * FROM sessions")
    assert len(s) == 1 and s[0]["id"].startswith("mcp:") and s[0]["tool"] == {"claude": "claude-code", "copilot": "copilot-cli"}[which]
    assert "FAKE 길이 단위 = mm" in Client(prj).call("record_find", query="길이 단위") and kinds(prj, "prompt") == []


def test_said_decisions_reach_every_tool(prj, tmp_path, llm):
    port, log = llm
    install.init(prj)
    say(prj, "FAKE 저장 방식 = 파일 하나, 이유: FAKE 옮기기 쉬워서")
    for run in (claude, copilot):
        n = len(requests(log))
        run(tmp_path, prj, port, "FAKE 이어서")
        assert "사람이 말함] FAKE 저장 방식 = 파일 하나" in text(requests(log)[n])
