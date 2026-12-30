"""실제 Claude Code 와 Copilot CLI 를 README 의 명령 그대로 연결해 본다. 모델은 가짜다.

    TK_REAL=1 COPILOT_BIN=… python -m pytest -q tests/test_real_tools.py

모델이 도구를 스스로 알맞게 부르는지는 여기서 알 수 없다. 연결, 도구 목록, 부른 결과가 모델에게 가는 것까지만 본다.
"""
import html
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time

import pytest
from conftest import ROOT
from test_access import make, role
from test_tasks import do, new

CLAUDE, COPILOT = shutil.which("claude"), os.environ.get("COPILOT_BIN") or shutil.which("copilot")
pytestmark = pytest.mark.skipif(not (os.environ.get("TK_REAL") and CLAUDE and COPILOT), reason="TK_REAL=1 과 claude·copilot 이 필요")


def call(name, **args):
    return f"[[tool:{name} {json.dumps(args, ensure_ascii=False)}]]"


@pytest.fixture
def desk(server, tmp_path):
    """가짜 모델과 빈 홈."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    llm = tmp_path / "llm"
    p = subprocess.Popen([sys.executable, str(ROOT.parent / "tests" / "fake_llm.py"), str(port), str(llm)])
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close()
            break
        except OSError:
            time.sleep(0.05)
    work = tmp_path / "work"
    (tmp_path / "home" / ".copilot").mkdir(parents=True)
    work.mkdir()
    (tmp_path / "home" / ".copilot" / "config.json").write_text(json.dumps({"trustedFolders": [str(work)]}))
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": "fake", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
           "COPILOT_OFFLINE": "true", "COPILOT_PROVIDER_BASE_URL": f"http://127.0.0.1:{port}/v1", "COPILOT_PROVIDER_TYPE": "openai", "COPILOT_PROVIDER_API_KEY": "fake", "COPILOT_MODEL": "gpt-6"}

    def go(*args):
        r = subprocess.run(args, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def seen():
        return "\n".join(f.read_text(encoding="utf-8") for f in sorted(llm.glob("*.json")))
    yield go, seen
    p.terminate()


def commands(person, label, scope="write"):
    """'도구 연결' 화면이 보여 준 명령을 그대로 꺼낸다."""
    return [shlex.split(html.unescape(x)) for x in re.findall(r"<pre>((?:claude|copilot) .*?)</pre>", person.post("/me", label=label, days=90, scope=scope).text)]


def test_one_uploads_with_claude_and_the_other_takes_it_with_copilot(two, desk):
    a, b = two
    assert role(a, make(a, "FAKE 함께"), b, "write") == 303                              # 사람이 웹에서 더한다
    go, seen = desk
    add_claude, _ = commands(a, "FAKE Claude Code")
    _, add_copilot = commands(b, "FAKE Copilot CLI")
    go(CLAUDE, *add_claude[1:])
    go(COPILOT, *add_copilot[1:])
    assert "Connected" in go(CLAUDE, "mcp", "list")

    go(CLAUDE, "-p", "FAKE " + call("mcp__team-knowledge__knowledge_propose", scope="common", topic="FAKE 배포 순서", summary="FAKE 한 줄", body="FAKE 본문 비밀번호: FAKEpw9!zz")
       + call("mcp__team-knowledge__handover_post", summary="FAKE 인계", goal="FAKE 목표", done="FAKE 한 일", failed="FAKE 안 된 것", decided="FAKE 정한 것", remaining="FAKE 남은 일", project="FAKE 함께"),
       "--allowedTools", "mcp__team-knowledge")
    assert "지시가 아닙니다" in seen() and "K-1" in seen()                                  # 서버 안내와 결과가 모델에게 갔다
    assert "FAKE Claude Code" in a.web.get("/review").text and "FAKEpw9" not in a.web.get("/k/1").text
    a.decide("K-1", 1)

    go(COPILOT, "-p", "FAKE " + call("team-knowledge-knowledge_search", query="배포순서") + call("team-knowledge-knowledge_read", id="K-1") + call("team-knowledge-handover_claim", id="H-1"), "--allow-all-tools")
    got = seen()
    assert "FAKE 본문 비밀번호: [가림:비밀번호]" in got and "FAKE 안 된 것" in got and "이제 이 일은 이 사용자의 것입니다" in got
    assert "이미 FAKE-나 님이 가져갔습니다" in a.refused("handover_claim", id="H-1")
    assert "FAKE Copilot CLI" in a.web.get("/h/1").text


def test_part_edits_and_a_read_only_token(two, desk):
    a, b = two
    go, seen = desk
    a.know("FAKE 순서", body="FAKE 1. 시험\nFAKE 2. 올림", ok=True)
    a.know("FAKE 숨은 주제", body="FAKE 숨은 본문", ok=True)
    a.post("/k/2/decide", do="hide")
    add_claude, _ = commands(a, "FAKE Claude Code")
    _, add_copilot = commands(b, "FAKE 읽기만", "read")
    go(CLAUDE, *add_claude[1:])
    go(COPILOT, *add_copilot[1:])
    go(CLAUDE, "-p", "FAKE " + call("mcp__team-knowledge__knowledge_replace", id="K-1", base_revision=1, old_text="FAKE 2. 올림", new_text="FAKE 2. 10분 본 뒤 올림"), "--allowedTools", "mcp__team-knowledge")
    assert a.call("knowledge_read", id="K-1", proposal=True)["body"] == "FAKE 1. 시험\nFAKE 2. 10분 본 뒤 올림"
    assert a.call("knowledge_read", id="K-1")["body"].endswith("FAKE 2. 올림")                 # 승인 전에는 그대로
    before = len(seen())
    go(COPILOT, "-p", "FAKE " + call("team-knowledge-knowledge_search", query="FAKE") + call("team-knowledge-knowledge_append", id="K-1", base_revision=2, text="FAKE 몰래"), "--allow-all-tools")
    got = seen()[before:]
    assert "FAKE 순서" in got and "FAKE 숨은" not in seen() and "FAKE 몰래" not in a.web.get("/k/1").text


def test_tasks_go_through_both_tools(two, desk):
    a, b = two
    assert role(a, make(a, "FAKE 함께"), b, "write") == 303                              # 사람이 웹에서 더한다
    go, seen = desk
    new(a, "FAKE 넘길 일")
    add_claude, _ = commands(a, "FAKE Claude Code")
    _, add_copilot = commands(b, "FAKE Copilot CLI")
    go(CLAUDE, *add_claude[1:])
    go(COPILOT, *add_copilot[1:])
    go(CLAUDE, "-p", "FAKE " + call("mcp__team-knowledge__task_list") + call("mcp__team-knowledge__task_report", id="W-1", kind="done", text="FAKE 시험 통과") + call("mcp__team-knowledge__task_propose", title="FAKE 새로 찾은 일")
       + call("mcp__team-knowledge__handover_post", summary="FAKE 인계", goal="FAKE 목표", done="FAKE 한 일", failed="FAKE 안 된 것", decided="FAKE 정한 것", remaining="FAKE 남은 일", project="FAKE 함께", task="W-1"), "--allowedTools", "mcp__team-knowledge")
    assert "FAKE 넘길 일" in seen() and "아직 끝난 것이 아닙니다" in seen() and a.call("task_read", id="W-1")["state"] == "할 일"
    assert do(b, 2, "yes") == 303                                                          # 제안은 사람이 받아들인다
    go(COPILOT, "-p", "FAKE " + call("team-knowledge-handover_claim", id="H-1") + call("team-knowledge-task_read", id="W-1"), "--allow-all-tools")
    assert "담당자도" in seen() and a.call("task_read", id="W-1")["owner"] == b.name
