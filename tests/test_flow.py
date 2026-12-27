"""훅 → 이력 → MCP → 이어받기. 훅 입력 모양은 실제 Claude Code 2.1.358 과 Copilot CLI 1.0.129 에서 받은 것."""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from threading import Thread

import pytest
from conftest import git, make_repo

from share_info import board, brief, checks, cli, digest, events, hook, install, knowledge, mcp, redact, runner
from share_info.store import Refused, ago
from share_info.work import Desk

OK = f'"{sys.executable}" -c "print(\'3 passed\')"'


def claude(prj, event, sid="c1", env=None, **x):
    return hook.run({"session_id": sid, "transcript_path": "/x/c1.jsonl", "cwd": str(prj.root), "hook_event_name": event, **x}, env or {})


def copilot(prj, event, sid="p1", **x):
    return hook.run({"hook_event_name": event, "session_id": sid, "timestamp": "2026-12-27T13:25:58.310Z", "cwd": str(prj.root), **x}, {"COPILOT_CLI": "1"})


def edit(prj, name, sid="c1"):
    return claude(prj, "PostToolUse", sid, tool_name="Write", tool_input={"file_path": str(prj.root / name), "content": "본문은 남기지 않음"}, tool_response={"type": "create"})


def ctx(out):
    return out["hookSpecificOutput"]["additionalContext"]


class Client:
    def __init__(self, prj, name="claude-code"):
        self.s, self.n = mcp.Server(str(prj.root)), 0
        self.rpc("initialize", protocolVersion="2025-06-18", clientInfo={"name": name, "version": "1"}, capabilities={})

    def rpc(self, method, **p):
        self.n += 1
        return self.s.handle({"jsonrpc": "2.0", "id": self.n, "method": method, "params": p})

    def call(self, tool, bad=False, **a):
        r = self.rpc("tools/call", name=tool, arguments=a)["result"]
        assert r["isError"] is bad, r
        return r["content"][0]["text"]


# ---- 이어받기
def test_claude_works_then_copilot_takes_over(prj):
    checks.propose(prj, "tests", OK, "person")
    claude(prj, "SessionStart", source="startup")
    claude(prj, "UserPromptSubmit", prompt="FAKE 단위 변환 함수를 만들어줘")
    a = Client(prj)
    text = a.call("work_start", title="단위 변환", goal="FAKE 목표", done_when=[{"check": "tests"}])
    assert text.startswith("작업 번호: T-1")
    claude(prj, "PostToolUse", tool_name="mcp__share-info__work_start", tool_input={"title": "단위 변환"}, tool_response=[{"type": "text", "text": text}])
    edit(prj, "convert.py")
    claude(prj, "PostToolUseFailure", tool_name="Bash", tool_input={"command": "pytest -q"}, error="Exit code 1")
    a.call("work_note", task="T-1", kind="failed", text="반올림으로 풀려다 FAKE 오차", files=["app.py"])
    a.call("work_note", task="T-1", kind="next", text="소수점 처리")
    claude(prj, "Stop", last_assistant_message="함수는 만들었고 시험 하나가 떨어집니다.", stop_hook_active=False)

    b = Client(prj, "github-copilot-developer")
    assert "하고 있었습니다" in b.call("work_start", task="T-1", bad=True)
    claude(prj, "SessionEnd", reason="other")
    got = copilot(prj, "SessionStart", source="new")
    assert got["additionalContext"] == ctx(got)
    assert "[멈춤] T-1 단위 변환" in ctx(got) and "소수점 처리" in ctx(got) and "사용자의 요청이 이 작업일 때만" in ctx(got)
    text = b.call("work_start", task="T-1")
    for want in ("FAKE 목표", "반올림으로 풀려다", "소수점 처리", "convert.py", "`pytest -q`", "시험 하나가 떨어집니다", "FAKE 단위 변환 함수를 만들어줘", "Claude Code"):
        assert want in text, want
    copilot(prj, "PostToolUse", tool_name="share-info-work_start", tool_input={"task": "T-1"}, tool_result={"result_type": "success", "text_result_for_llm": text})
    out = copilot(prj, "PostToolUse", tool_name="Write", tool_input={"path": str(prj.root / "app.py"), "file_text": "x"}, tool_result={"result_type": "success", "text_result_for_llm": "ok"})
    assert "반올림으로 풀려다" in out["additionalContext"]    # 전에 실패한 파일을 고치면 그때 알린다
    assert copilot(prj, "PostToolUse", tool_name="Write", tool_input={"path": str(prj.root / "app.py")}, tool_result={"result_type": "success"}) == {}
    assert brief.files_of(prj, "task=?", 1) == ["app.py", "convert.py"]
    assert "완료" in b.call("work_verify", task="T-1", summary="FAKE 바꾼 것") and Desk(prj).view(1).state == "완료"


def test_cli_start_links_the_session(prj):
    claude(prj, "SessionStart")
    claude(prj, "PostToolUse", tool_name="Bash", tool_input={"command": "share-info start '일'"}, tool_response={"stdout": f"작업 번호: T-{Desk(prj).create('일')}\n", "stderr": ""})
    edit(prj, "a.py")
    assert brief.files_of(prj, "task=?", 1) == ["a.py"]


def test_worker_session_gets_the_task_directly(prj):
    tid = Desk(prj).create("맡긴 일", goal="FAKE 목표")
    out = claude(prj, "SessionStart", env={"SHARE_INFO_TASK": f"T-{tid}"})
    assert "# T-1 맡긴 일" in ctx(out)
    claude(prj, "UserPromptSubmit", prompt="지식: 내가 확정한다", env={"SHARE_INFO_TASK": "T-1"})
    assert knowledge.confirmed(prj) == []                 # 프로그램이 넣은 글은 사람의 말이 아니다


def test_ended_session_is_not_reopened_by_a_late_event(prj):
    claude(prj, "SessionStart")
    claude(prj, "SessionEnd", reason="x")
    claude(prj, "Stop", last_assistant_message="늦음")
    assert prj.one("SELECT ended FROM sessions")[0] == 1


def test_loose_work_is_shown(prj):
    claude(prj, "SessionStart")
    claude(prj, "UserPromptSubmit", prompt="FAKE 그냥 고쳐줘")
    edit(prj, "z.py")
    assert "FAKE 그냥 고쳐줘" in ctx(claude(prj, "SessionStart", "c2"))


# ---- 훅
def test_copilot_failure_is_not_success():
    r = {"result_type": "success", "text_result_for_llm": "ok\n<shellId: 0 completed with exit code 1>"}
    p = {"hook_event_name": "PostToolUse", "session_id": "a", "timestamp": "x", "cwd": "/", "tool_name": "Bash", "tool_input": {"command": "x"}, "tool_result": r}
    assert events.normalize(p, {})["ok"] is False
    r["text_result_for_llm"] = "글만 있음"
    assert events.normalize(p, {})["ok"] is None          # 모르면 통과로 적지 않는다


def test_patch_and_multi_replace(prj):
    p = {"sessionId": "a", "timestamp": 1, "cwd": str(prj.root), "toolName": "apply_patch", "toolResult": {"resultType": "success"},
         "toolArgs": "*** Begin Patch\n*** Add File: a/new.py\n+x\n*** Update File: app.py\n*** Move to: main.py\n*** End Patch"}
    assert events.normalize(p, {"COPILOT_CLI": "1"}, "postToolUse")["files"] == ["a/new.py", "app.py", "main.py"]
    p = {"hook_event_name": "PostToolUse", "session_id": "v", "timestamp": "x", "cwd": "/", "tool_name": "multi_replace_string_in_file", "tool_input": {"replacements": [{"filePath": "a.py"}, {"filePath": "b.py"}]}}
    assert events.normalize(p, {})["files"] == ["a.py", "b.py"]


def test_copilot_answer_comes_from_transcript(prj, tmp_path):
    t = tmp_path / "events.jsonl"
    t.write_text(json.dumps({"type": "assistant.message", "data": {"content": "FAKE 마지막 답"}}), encoding="utf-8")
    tid = Desk(prj).create("일")
    copilot(prj, "SessionStart", source="new")
    Desk(prj).link("copilot-cli:p1", tid)
    copilot(prj, "Stop", transcript_path=str(t), stop_hook_active=False)
    assert "FAKE 마지막 답" in brief.full(Desk(prj), tid)


def test_person_designates_by_typing(prj):
    out = claude(prj, "UserPromptSubmit", prompt="<ide_opened_file>열어 둔 파일</ide_opened_file>\n지식: docs/rule.md")
    assert "K-1" in out["systemMessage"] and "`docs/rule.md`" in brief.session(prj)
    claude(prj, "UserPromptSubmit", prompt="결정: 단위 = mm 로 한다")
    claude(prj, "UserPromptSubmit", prompt="결정: 단위 = inch 로 한다")
    b = brief.session(prj)
    assert "inch 로 한다" in b and "mm 로 한다" not in b.replace("FAKE", "")
    claude(prj, "UserPromptSubmit", prompt="이 지식: 은 그냥 말")
    assert len(knowledge.confirmed(prj)) == 2


def test_stop_recording(prj):
    claude(prj, "SessionStart")
    claude(prj, "UserPromptSubmit", prompt="기록 중지")
    claude(prj, "UserPromptSubmit", prompt="FAKE 비밀 이야기")
    edit(prj, "x.py")
    assert "FAKE" not in brief.history(prj) and "x.py" not in brief.history(prj)


def test_nothing_is_recorded_where_not_registered(tmp_path, home):
    r = make_repo(tmp_path / "x")
    assert hook.run({"session_id": "a", "cwd": str(r), "hook_event_name": "SessionStart"}, {}) == {}
    assert not (home / "projects").exists()


def test_no_content_and_no_secrets_on_disk(prj, home):
    key = "sk-" + "A1b2C3d4" * 4
    claude(prj, "SessionStart")
    claude(prj, "UserPromptSubmit", prompt=f"키는 {key} 이야")
    claude(prj, "PostToolUse", tool_name="Bash", tool_input={"command": f"curl -H 'Authorization: Bearer {key}' x"}, tool_response={"stdout": "FAKE 출력"})
    edit(prj, "s.py")
    Client(prj).call("work_start", title=f"키 {key}")
    Client(prj).call("knowledge_propose", topic="키", text=f"password={key}")
    prj.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    raw = b"".join(p.read_bytes() for p in home.rglob("*") if p.is_file()).decode("utf-8", "ignore")
    assert key not in raw and "FAKE 출력" not in raw and "본문은 남기지 않음" not in raw


@pytest.mark.parametrize("text", ["AZURE_OPENAI_API_KEY=" + "0123456789abcdef" * 2, "https://u:hunter22@host/x", '"client_secret": "abc123xyz"', "eyJhbGciOi.eyJzdWIi.abcdef"])
def test_secrets_are_masked(text):
    assert "가림" in redact.secrets(text)


def test_nudge_once(prj):
    claude(prj, "SessionStart")
    for i in range(3):
        edit(prj, f"n{i}.py")
    out = claude(prj, "Stop", last_assistant_message="끝")
    assert out["decision"] == "block" and "work_start" in out["reason"]
    assert claude(prj, "Stop", last_assistant_message="끝", stop_hook_active=True) == {}
    assert claude(prj, "Stop", last_assistant_message="끝") == {}


def test_hook_process_never_fails(prj, home):
    for body in (b"", b"[]", b"{bad", b'{"hook_event_name":"Stop"}'):
        r = subprocess.run([sys.executable, "-m", "share_info", "hook"], input=body, capture_output=True, cwd=prj.root)
        assert r.returncode == 0 and r.stdout == b""
    assert "JSONDecodeError" in (home / "errors.log").read_text(encoding="utf-8")


def test_retention_keeps_tasks_and_notes(prj):
    tid = Desk(prj).create("일")
    Desk(prj).note(tid, "progress", "한 일")
    prj.log("prompt", {"text": "옛날"}, session="s", t=ago(days=200))
    claude(prj, "SessionStart")
    h = brief.history(prj)
    assert "옛날" not in h and "한 일" in h


# ---- MCP
def test_protocol(prj):
    c = Client(prj)
    assert c.rpc("ping")["result"] == {}
    names = [t["name"] for t in c.rpc("tools/list")["result"]["tools"]]
    assert len(names) == 8 and not {"approve", "confirm", "done", "share"} & set(" ".join(names).replace("_", " ").split())
    assert c.s.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert c.rpc("nope")["error"]["code"] == -32601
    assert mcp.Server(None).handle([])["error"]["code"] == -32600
    r = c.s.handle({"jsonrpc": "2.0", "id": 9, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert r["result"]["protocolVersion"] == mcp.VERSIONS[0]


@pytest.mark.parametrize("args,word", [({"task": 3}, "string"), ({"project": "b"}, "모르는 이름"), ({"task": "T-1", "title": "x"}, "둘 다"), ({}, "제목"), ({"title": "x", "done_when": [{"cmd": "x"}]}, "모르는 이름"),
                                       ({"title": "x", "done_when": [{"check": "없음"}]}, "없습니다"), ({"title": "x", "after": ["T-9"]}, "T-9")])
def test_bad_arguments_change_nothing(prj, args, word):
    assert word in Client(prj).call("work_start", bad=True, **args)
    assert prj.one("SELECT count(*) FROM tasks")[0] == 0


def test_unregistered_repo_says_so(tmp_path):
    p = make_repo(tmp_path / "x")
    s = mcp.Server(str(p))
    r = s.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "work_status"}})["result"]
    assert r["isError"] and "share-info init" in r["content"][0]["text"]


def test_stdio(prj):
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "x"}}}, {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "work_start", "arguments": {"title": "한글 제목"}}}]
    r = subprocess.run([sys.executable, "-m", "share_info", "mcp"], input=("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\nnot json\n").encode(), capture_output=True, cwd=prj.root)
    got = [json.loads(x) for x in r.stdout.decode("utf-8").splitlines()]
    assert [g["id"] for g in got] == [1, 2, None] and "한글 제목" in got[1]["result"]["content"][0]["text"] and got[2]["error"]["code"] == -32700


def test_long_check_comes_back_later(prj, monkeypatch):
    checks.propose(prj, "slow", f'"{sys.executable}" -c "import time; time.sleep(1.5); print(\'1 passed\')"', "person")
    c = Client(prj)
    c.call("work_start", title="느린 일", done_when=[{"check": "slow"}])
    monkeypatch.setattr(mcp, "WAIT", 0.2)
    assert "아직 돌고 있습니다" in c.call("work_verify", task="1", summary="FAKE 바꾼 것")
    monkeypatch.setattr(mcp, "WAIT", 20)
    assert "완료" in c.call("work_verify", task="1", summary="FAKE 바꾼 것")
    assert prj.one("SELECT count(*) FROM runs")[0] == 1


def test_two_processes_cannot_claim_together(prj):
    tid = Desk(prj).create("하나")
    code = f"from share_info.store import Project; from share_info.work import Desk; import sys\ntry: Desk(Project.open()).claim({tid}, sys.argv[1], 'x'); print('잡음')\nexcept Exception as e: print('못 잡음')"
    ps = [subprocess.Popen([sys.executable, "-c", code, str(i)], cwd=prj.root, stdout=subprocess.PIPE, env={**os.environ, "PYTHONUTF8": "1"}) for i in range(6)]
    out = [p.communicate()[0].decode().strip() for p in ps]
    assert out.count("잡음") == 1 and out.count("못 잡음") == 5


# ---- 사람만 하는 일
@pytest.mark.parametrize("args", [["approve", "tests"], ["done", "T-1"], ["confirm", "K-1"], ["share", "K-1", "--all"], ["check", "x", "y"], ["export", "T-1", "-o", "x"], ["work", "T-1", "--with", "claude"]])
def test_agent_shell_cannot_do_a_persons_job(prj, args, monkeypatch, capsys):
    make = Desk(prj).create("일", criteria=[{"check": "tests", "command": OK}])
    monkeypatch.chdir(prj.root)
    assert cli.main(args) == 1 and "사람이 터미널에서" in capsys.readouterr().err
    assert Desk(prj).view(make).state == "할 일" and prj.one("SELECT state FROM checks")[0] == "proposed"


def test_person_flow_in_a_terminal(prj, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    monkeypatch.setattr(cli, "person", lambda w: None)
    monkeypatch.setattr("builtins.input", lambda q: "예")
    Client(prj).call("work_start", title="일", done_when=[{"check": "tests", "command": OK}])
    assert cli.main(["approve"]) == 0 and "기다림  tests" in capsys.readouterr().out
    assert cli.main(["approve", "tests"]) == 0
    assert cli.main(["verify", "T-1"]) == 0 and "완료" in capsys.readouterr().out
    assert cli.main(["know", "FAKE 규칙", "--topic", "규칙"]) == 0
    assert cli.main(["export", "T-1", "-o", str(prj.root.parent / "o.json")]) == 0
    assert cli.main(["knowledge"]) == 0 and "확정  [사람] K-1 규칙" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda q: "아니")
    assert cli.main(["export", "T-1", "-o", "no.json"]) == 0 and not (prj.root / "no.json").exists()


# ---- 이어서 하기 (가짜 에이전트)
def agent(tmp_path, monkeypatch, body):
    p = tmp_path / "agent.py"
    p.write_text(f"#!{sys.executable}\nimport os, sys, subprocess, pathlib\nprompt = sys.argv[2]\nassert chr(10) not in prompt\n{body}\n", encoding="utf-8")
    p.chmod(0o755)
    if os.name == "nt":
        (tmp_path / "agent.cmd").write_text(f'@"{sys.executable}" "%~dp0agent.py" %*\r\n', encoding="utf-8")
        p = tmp_path / "agent.cmd"
    monkeypatch.setenv("SHARE_INFO_CLAUDE", str(p))


def job(prj):
    checks.propose(prj, "tests", f'"{sys.executable}" -c "import sys; s=open(\'app.py\').read(); print(\'1 passed\' if \'9\' in s else \'1 failed \'+s); sys.exit(\'9\' not in s)"', "person")
    return Desk(prj).create("9 로 바꾸기", criteria=[{"check": "tests"}], by="person")


def test_work_repeats_until_verified(prj, tmp_path, monkeypatch):
    agent(tmp_path, monkeypatch, "p = pathlib.Path('app.py'); p.write_text('x = 9\\n' if '방금 확인이 실패' in prompt else 'x = 5\\n'); subprocess.run(['git','-c','user.name=t','-c','user.email=t@example.invalid','commit','-qam','w'])")
    said = []
    assert runner.run(prj, job(prj), "claude", 3, 1, say=said.append) == "멈췄습니다: 완료."
    assert "기준 실패" in said[1] and Desk(prj).view(1).state == "완료"


def test_work_stops_without_progress(prj, tmp_path, monkeypatch):
    agent(tmp_path, monkeypatch, "assert os.environ['SHARE_INFO_TASK'] == 'T-1'; print('다 했습니다!')")
    assert "바뀐 코드가 없습니다" in runner.run(prj, job(prj), "claude", 5, 1, say=lambda s: None)
    assert Desk(prj).view(1).state == "확인 필요" or Desk(prj).view(1).state == "기준 실패"


def test_work_stops_on_same_failure(prj, tmp_path, monkeypatch):
    agent(tmp_path, monkeypatch, "open('note.txt','a').write('x')")
    assert "똑같은 실패" in runner.run(prj, job(prj), "claude", 5, 1, say=lambda s: None)


def test_work_needs_a_check(prj, tmp_path, monkeypatch):
    agent(tmp_path, monkeypatch, "pass")
    with pytest.raises(Refused, match="확인 명령이 있는 완료 기준이 없습니다"):
        runner.run(prj, Desk(prj).create("x"), "claude")


# ---- 켜고 끄기
def test_init_and_remove(prj):
    s = prj.root / ".claude" / "settings.local.json"
    s.parent.mkdir()
    s.write_text(json.dumps({"permissions": {"allow": ["x"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}), encoding="utf-8")
    (prj.root / ".mcp.json").write_text(json.dumps({"mcpServers": {"other": {"command": "o"}}}), encoding="utf-8")
    before = checks.digest(checks.head_tree(prj))
    install.init(prj, vscode=True)
    install.init(prj, vscode=True)
    d = json.loads(s.read_text(encoding="utf-8"))
    assert len(d["hooks"]["Stop"]) == 2 and len(d["hooks"]["SessionStart"]) == 1
    m = json.loads((prj.root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert set(m) == {"other", "share-info"} and prj.root.as_posix() in m["share-info"]["args"]
    assert git(prj.root, "status", "--porcelain") == "" and checks.digest(checks.tree(prj)) == before
    assert install.doctor(prj)[0][0] and install.doctor(prj)[1][0]
    install.remove(prj)
    assert json.loads(s.read_text(encoding="utf-8")) == {"permissions": {"allow": ["x"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine"}]}]}}
    assert json.loads((prj.root / ".mcp.json").read_text(encoding="utf-8")) == {"mcpServers": {"other": {"command": "o"}}} and not (prj.root / ".vscode/mcp.json").exists()


def test_team_files_hold_no_machine_path(prj):
    install.init(prj, team=True, vscode=True)
    for f in (".claude/settings.json", ".mcp.json", ".vscode/mcp.json"):
        t = (prj.root / f).read_text(encoding="utf-8")
        assert str(prj.root) not in t and sys.executable not in t


def test_committed_mcp_file_is_left_alone(prj):
    (prj.root / ".mcp.json").write_text("{}", encoding="utf-8")
    git(prj.root, "add", ".")
    git(prj.root, "commit", "-qm", "mcp")
    assert any("고치지 않음" in x for x in install.init(prj)) and (prj.root / ".mcp.json").read_text() == "{}"


def test_broken_settings_stop_everything(prj):
    (prj.root / ".mcp.json").write_text("{깨짐", encoding="utf-8")
    with pytest.raises(Refused, match="읽을 수 없어"):
        install.init(prj)
    assert not (prj.root / ".claude").exists()


# ---- 화면
def test_board(prj):
    Desk(prj).create("<script>alert(1)</script>")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    srv.RequestHandlerClass = board.handler(port)
    Thread(target=srv.serve_forever, daemon=True).start()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
        t = r.read().decode()
    assert "&lt;script&gt;" in t and "<script>" not in t and prj.name in t
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/", headers={"Host": "evil.example"}))
    srv.shutdown()


# ---- 요약 (가짜 Azure)
def test_digest_drops_unsupported_lines(prj, monkeypatch, home):
    tid = Desk(prj).create("일")
    Desk(prj).note(tid, "progress", "함수 3개를 만듦")
    with pytest.raises(Refused, match="AZURE_OPENAI_ENDPOINT"):
        digest.make(prj, tid)
    n = len(brief.history(prj, tid, 120).splitlines())
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.update(path=self.path, key=self.headers["api-key"], body=json.loads(self.rfile.read(int(self.headers["content-length"]))))
            text = f"함수 3개를 만들었다 [{n}]\n함수 7개를 만들었다 [{n}]\n근거 없는 말\n없는 번호 [99]"
            b = json.dumps({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    Thread(target=srv.serve_forever, daemon=True).start()
    (home / ".env").write_text(f"AZURE_OPENAI_ENDPOINT=http://127.0.0.1:{srv.server_address[1]}/\nAZURE_OPENAI_API_KEY=FAKE\nAZURE_OPENAI_DEPLOYMENT_LIGHT=fake-light\n", encoding="utf-8")
    assert digest.make(prj, tid) == ([f"함수 3개를 만들었다 [{n}]"], 3)
    assert seen["path"] == "/openai/v1/responses" and seen["body"]["store"] is False and seen["body"]["model"] == "fake-light" and seen["key"] == "FAKE"
    srv.shutdown()
