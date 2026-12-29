"""실제 Claude Code 와 Copilot CLI, pi 를 가짜 모델로 돌려, MCP·훅·이어받기·확인이 이어지는지 본다.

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
from conftest import git

from share_info import brief, checks, install, runner
from share_info.work import Desk

CLAUDE, COPILOT = os.environ.get("CLAUDE_BIN") or shutil.which("claude"), os.environ.get("COPILOT_BIN") or shutil.which("copilot")
pytestmark = pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and CLAUDE and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")
OK = f'"{sys.executable}" -c "import os,sys; ok=os.path.exists(\'more.py\'); print(\'1 passed\' if ok else \'1 failed\'); sys.exit(not ok)"'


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
    keep = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "SHARE_INFO_HOME", "COMSPEC", "PATHEXT") if k in os.environ}
    return {**keep, "HOME": str(h), "USERPROFILE": str(h), "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": "fake", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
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


def test_claude_then_copilot_until_verified(prj, tmp_path, llm):
    port, log = llm
    install.init(prj)
    checks.propose(prj, "tests", OK, "person")
    claude(tmp_path, prj, port, "지식: docs/rule.md")
    claude(tmp_path, prj, port, "FAKE 변환 함수를 만들어줘 " + call("mcp__share-info__work_start", title="단위 변환", goal="FAKE 목표", done_when=[{"check": "tests"}])
           + call("Write", file_path=str(prj.root / "convert.py"), content="x = 1\n")
           + call("mcp__share-info__work_note", task="T-1", kind="failed", text="FAKE 반올림은 안 됨", files=["convert.py"])
           + call("mcp__share-info__work_verify", task="T-1", summary="FAKE 바꾼 것")
           + call("mcp__share-info__work_note", task="T-1", kind="next", text="more.py 만들기"))
    v = Desk(prj).view(1)
    assert v.title == "단위 변환" and v.next == "more.py 만들기" and prj.one("SELECT result FROM runs")[0] == "fail"
    s = prj.one("SELECT * FROM sessions WHERE task=1")
    assert s["tool"] == "claude-code" and s["ended"] == 1  # 훅이 MCP 결과를 보고 진짜 세션과 이었다
    n = len(requests(log))

    copilot(tmp_path, prj, port, "이어서 해줘 " + call("share-info-work_start", task="T-1")
            + call("apply_patch", input=f"*** Begin Patch\n*** Add File: {prj.root}/more.py\n+y = 2\n*** Update File: {prj.root}/convert.py\n@@\n-x = 1\n+x = 2\n*** End Patch")
            + call("share-info-work_verify", task="T-1", summary="FAKE 바꾼 것"))
    got = requests(log)[n:]
    for want in ("작업 이력", "T-1 단위 변환", "docs/rule.md", "more.py 만들기"):
        assert want in text(got[0]), want                  # 묻지 않아도 처음부터 받는다
    assert "FAKE 목표" in text(got[1]) and "FAKE 반올림은 안 됨" in text(got[1])
    assert "방금 고친 파일에 남은 기록" in text(got[-1])
    assert Desk(prj).view(1).state == "커밋 전"
    assert set(brief.files_of(prj, "task=?", 1)) == {"convert.py", "more.py"}
    assert [x["tool"] for x in prj.all("SELECT DISTINCT tool FROM sessions WHERE task=1 ORDER BY tool")] == ["claude-code", "copilot-cli"]
    git(prj.root, "add", ".")
    git(prj.root, "commit", "-qm", "work")
    n = len(requests(log))
    claude(tmp_path, prj, port, "어디까지 됐어?")
    assert "[완료] T-1" in text(requests(log)[n:][0])
    assert not (Path(os.environ["SHARE_INFO_HOME"]) / "errors.log").exists()


@pytest.mark.parametrize("order", [("pi", "claude", "copilot"), ("claude", "copilot", "pi"), ("copilot", "pi", "claude")], ids="-".join)
def test_three_tools_hand_one_task_around(prj, tmp_path, llm, monkeypatch, order):
    """앞 도구가 남긴 실패와 남은 일을 다음 도구가 처음부터 받고, 마지막 도구의 확인으로 끝난다. 기록은 한 저장소에 한 번씩."""
    from test_pi import PI, Pi
    if not PI:
        pytest.skip("pi 가 필요")
    port, log = llm
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    pi = Pi(tmp_path, port, prj.root)
    install.init(prj, pi=True)
    checks.propose(prj, "tests", OK, "person")
    mcp = {"claude": "mcp__share-info__", "copilot": "share-info-", "pi": "mcp__share_info__"}
    ask = {"claude": lambda t: claude(tmp_path, prj, port, t), "copilot": lambda t: copilot(tmp_path, prj, port, t), "pi": lambda t: pi("-p", t)}
    write = {"claude": lambda f: call("Write", file_path=str(prj.root / f), content="x = 1\n"), "pi": lambda f: call("write", path=f, content="x = 1\n"),
             "copilot": lambda f: call("apply_patch", input=f"*** Begin Patch\n*** Add File: {prj.root / f}\n+x = 1\n*** End Patch")}
    a, b, c = order
    ask[a]("FAKE 첫째 " + call(mcp[a] + "work_start", title="FAKE 이어받기", done_when=[{"check": "tests"}]) + write[a]("one.py")
           + call(mcp[a] + "work_note", task="T-1", kind="failed", text="FAKE 첫 방법은 안 됨", files=["one.py"]) + call(mcp[a] + "work_note", task="T-1", kind="next", text="FAKE 둘째가 할 일"))
    n = len(requests(log))
    ask[b]("FAKE 둘째 " + call(mcp[b] + "work_start", task="T-1") + write[b]("two.py") + call(mcp[b] + "work_note", task="T-1", kind="next", text="FAKE more.py 만들기"))
    got = requests(log)[n:]
    assert "FAKE 둘째가 할 일" in text(got[0]) and "FAKE 첫 방법은 안 됨" in text(got[1])
    n = len(requests(log))
    ask[c]("FAKE 셋째 " + call(mcp[c] + "work_start", task="T-1") + write[c]("more.py") + call(mcp[c] + "work_verify", task="T-1", summary="FAKE 끝"))
    got = requests(log)[n:]
    assert "FAKE more.py 만들기" in text(got[0]) and "FAKE 첫 방법은 안 됨" in text(got[1])
    v, ko = Desk(prj).view(1), {"claude": "claude-code", "copilot": "copilot-cli", "pi": "pi"}
    assert v.state == "커밋 전" and sorted(brief.files_of(prj, "task=?", 1)) == ["more.py", "one.py", "two.py"]
    assert [x["tool"] for x in prj.all("SELECT tool FROM sessions WHERE task=1 ORDER BY started, rowid")] == [ko[x] for x in order]
    prompts = [json.loads(e["data"]) for e in prj.all("SELECT data FROM events WHERE kind='prompt' ORDER BY n")]
    assert [p["text"][:7] for p in prompts] == ["FAKE 첫째", "FAKE 둘째", "FAKE 셋째"] and not [p for p in prompts if p.get("by")]
    assert not (Path(os.environ["SHARE_INFO_HOME"]) / "errors.log").exists()


@pytest.mark.parametrize("which", ["claude", "copilot"])
def test_work_command_with_real_cli(prj, tmp_path, llm, monkeypatch, which):
    """share-info work 의 기본 옵션으로 두 CLI 가 뜨고, 맡긴 작업을 처음부터 받고, 바뀐 것이 없으면 멈춘다."""
    port, log = llm
    install.init(prj)
    checks.propose(prj, "tests", OK, "person")
    tid = Desk(prj).create("맡긴 일", goal="FAKE 맡긴 목표", criteria=[{"check": "tests"}], by="person")
    for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC", "COPILOT"))]:
        monkeypatch.delenv(k)
    for k, v in env(tmp_path, prj, port).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv(f"SHARE_INFO_{which.upper()}", {"claude": CLAUDE, "copilot": COPILOT}[which])
    assert "바뀐 코드" in runner.run(prj, tid, which, 2, 2, say=lambda s: None)
    assert "FAKE 맡긴 목표" in text(requests(log)[0])


def test_both_are_asked_to_leave_notes(prj, tmp_path, llm):
    port, log = llm
    install.init(prj)
    claude(tmp_path, prj, port, "FAKE " + "".join(call("Write", file_path=str(prj.root / f"c{i}.py"), content="x") for i in range(3)))
    assert "어느 작업인지 정하지 않았습니다" in text(requests(log)[-1])
    patch = "*** Begin Patch\n" + "".join(f"*** Add File: {prj.root}/p{i}.py\n+x = {i}\n" for i in range(3)) + "*** End Patch"
    copilot(tmp_path, prj, port, "FAKE " + call("apply_patch", input=patch))
    assert "어느 작업인지 정하지 않았습니다" in text(requests(log)[-1])


@pytest.mark.parametrize("which", ["claude", "copilot"])
def test_plan_command_with_real_cli(prj, tmp_path, llm, monkeypatch, which):
    """share-info plan 의 기본 옵션으로: 요구를 처음부터 받고, 제안은 되고, 파일 고치기는 막힌다."""
    port, log = llm
    install.init(prj)
    checks.propose(prj, "tests", OK, "person")
    for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC", "COPILOT"))]:
        monkeypatch.delenv(k)
    for k, v in env(tmp_path, prj, port).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv(f"SHARE_INFO_{which.upper()}", {"claude": CLAUDE, "copilot": COPILOT}[which])
    bad = prj.root / "bad.py"
    write = call("Write", file_path=str(bad), content="x") if which == "claude" else call("apply_patch", input=f"*** Begin Patch\n*** Add File: {bad}\n+x\n*** End Patch")
    name = {"claude": "mcp__share-info__work_plan", "copilot": "share-info-work_plan"}[which]
    out = runner.plan(prj, "FAKE 큰 요구 " + write + call(name, tasks=[{"title": "나눈 일", "goal": "FAKE", "done_when": [{"check": "tests"}]}]), which, 2)
    assert "FAKE 큰 요구" in text(requests(log)[0]) and "나눌 요구 [사람]" in text(requests(log)[0])
    assert len(requests(log)) >= 3                          # 고치기를 해 봤고, 막힌 뒤 제안했다
    assert "제안한 일 1개" in out and "주의" not in out and not bad.exists()
    assert Desk(prj).view(1).state == "승인 전"
