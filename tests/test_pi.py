"""pi 의 작업이 같은 기록에 들어가고, 섞이거나 겹치거나 사람의 말로 둔갑하지 않는다. 앞쪽은 pi 없이, 뒤쪽은 실제 pi 와 가짜 모델로.

    SHARE_INFO_REAL=1 python -m pytest -q tests/test_pi.py        # pi 가 있어야 함 (PI_BIN 으로 정할 수 있음)

SSH 는 가짜 ssh 로 한다: 옵션과 서버 이름을 떼고, 서버의 홈으로 바꿔 이 컴퓨터에서 돌린다. `끊김` 파일이 있으면 접속이 안 된다.
서버는 둘이다: me@dev 와 me@two. 다른 이름이면 접속이 안 된다.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from conftest import git, make_repo
from test_flow import OK, Client, claude, copilot, ctx
from test_real_tools import call, llm, requests, text  # noqa: F401
from test_real_tools import env as tool_env

from share_info import brief, checks, handover, hook, install, knowledge, runner, store, team
from share_info.store import Project, Refused, ago
from share_info.work import Desk


def pi(prj, event, sid="s1", env=None, **x):
    return hook.run({"agent": "pi", "hook_event_name": event, "session_id": sid, "cwd": str(prj.root), **x}, env or {})


def ran(prj, name, sid="s1", ok=True, result="", **args):
    return pi(prj, "PostToolUse", sid, tool_name=name, tool_input=args, tool_result=result, is_error=not ok)


@pytest.fixture
def on(prj, tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    install.pi_on(prj)
    return prj


def kinds(prj, kind):
    return [json.loads(e["data"]) for e in prj.all("SELECT data FROM events WHERE kind=? ORDER BY n", kind)]


# ---- 이어받기
def test_three_agents_pass_one_task_around(on):
    prj = on
    checks.propose(prj, "tests", OK, "person")
    got = pi(prj, "SessionStart", source="startup")
    assert got["shareInfo"]["mcp"]["args"][:3] == ["-m", "share_info", "mcp"] and "아직 적힌 작업이 없음" in got["additionalContext"]
    pi(prj, "UserPromptSubmit", prompt="FAKE 변환 함수를 만들어줘")
    a = Client(prj, "pi")
    started = a.call("work_start", title="FAKE 변환", goal="FAKE 목표", done_when=[{"check": "tests"}])
    ran(prj, "mcp__share_info__work_start", result=started, title="FAKE 변환")
    ran(prj, "write", path=str(prj.root / "convert.py"))
    ran(prj, "bash", ok=False, command="pytest -q", result="Command exited with code 1")
    a.call("work_note", task="T-1", kind="failed", text="FAKE 반올림은 안 됨", files=["app.py"])
    a.call("work_note", task="T-1", kind="next", text="FAKE 소수점 처리")
    pi(prj, "Stop", last_assistant_message="FAKE pi 의 답")
    pi(prj, "SessionEnd", reason="quit")

    got = ctx(claude(prj, "SessionStart", source="startup"))
    assert "[멈춤] T-1 FAKE 변환" in got and "FAKE 소수점 처리" in got
    b = Client(prj)
    taken = b.call("work_start", task="T-1")
    for want in ("사용자가 친 요청: FAKE 변환 함수를", "[에이전트 pi]", "FAKE 반올림은 안 됨", "convert.py", "`pytest -q`", "FAKE pi 의 답"):
        assert want in taken, want
    claude(prj, "PostToolUse", tool_name="mcp__share-info__work_start", tool_input={"task": "T-1"}, tool_response=[{"type": "text", "text": taken}])
    b.call("work_note", task="T-1", kind="next", text="FAKE 문서 고치기")
    claude(prj, "SessionEnd", reason="other")

    c = Client(prj, "github-copilot-developer")
    c.call("work_start", task="T-1")
    copilot(prj, "SessionStart", source="new")
    copilot(prj, "PostToolUse", tool_name="share-info-work_start", tool_input={"task": "T-1"}, tool_result={"result_type": "success", "text_result_for_llm": "작업 번호: T-1"})
    copilot(prj, "SessionEnd")

    got = pi(prj, "SessionStart", "s2", source="startup")["additionalContext"]
    assert "FAKE 문서 고치기" in got and "FAKE 소수점 처리" not in got
    d = Client(prj, "pi")
    ran(prj, "mcp__share_info__work_start", "s2", result=d.call("work_start", task="T-1"), task="T-1")
    assert "FAKE 반올림은 안 됨" in ran(prj, "edit", "s2", path="app.py")["additionalContext"]      # 전에 안 된 파일을 고치면 그때 알린다
    assert "완료" in d.call("work_verify", task="T-1", summary="FAKE 바꾼 것")
    assert {s["tool"] for s in prj.all("SELECT tool FROM sessions WHERE task=1")} == {"pi", "claude-code", "copilot-cli"}


# ---- 프로젝트
def test_pi_records_only_where_it_was_turned_on(prj, tmp_path, monkeypatch):
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    assert pi(prj, "SessionStart") == {} and prj.one("SELECT 1 FROM sessions") is None
    other = Project.register(make_repo(tmp_path / "other"))
    install.pi_on(other)
    assert pi(prj, "SessionStart") == {} and install.pi_file().is_file()
    assert "shareInfo" in pi(other, "SessionStart")
    assert any("끔" in x for x in install.remove(other)) and not install.pi_file().exists()
    assert pi(Project.open(other.root), "UserPromptSubmit", prompt="FAKE") == {} and len(kinds(other, "prompt")) == 0


def test_no_mcp_is_told_to_the_extension(on):
    install.pi_on(on, mcp=False)
    assert pi(on, "SessionStart")["shareInfo"]["mcp"] is None


def test_another_repo_at_the_same_path_is_another_project(tmp_path):
    root = make_repo(tmp_path / "같은 자리")
    a = Project.register(root)
    knowledge.add(a, "FAKE 옛 저장소의 규칙", by="person", topic="규칙")
    assert a.info["first"] and Project.open(root).id == a.id
    root.rename(tmp_path / "옛 저장소")
    make_repo(root, **{"new.py": "다른 저장소\n"})
    assert Project.open(root) is None                      # 짐작해서 잇지 않는다
    b = Project.register(root)
    assert b.id != a.id and "FAKE 옛" not in brief.session(b) and Project.open(root).id == b.id
    git(root, "remote", "add", "origin", "https://example.com/x/y")
    assert Project.open(root).id == b.id                   # 원격이 생겨도 옛 저장소의 것이 되지 않는다


def test_rewritten_first_commit_is_still_the_same_repo(on):
    pi(on, "SessionStart")
    git(on.root, "commit", "-q", "--amend", "-m", "FAKE 첫 커밋을 고쳐 씀")
    assert Project.open(on.root).id == on.id
    pi(on, "SessionStart", source="resume")                # 새 커밋을 본 뒤
    git(on.root, "reflog", "expire", "--expire=now", "--all")
    git(on.root, "gc", "-q", "--prune=now")
    assert store.git(on.root, "cat-file", "-e", on.info["first"]) is None and Project.open(on.root).id == on.id


def test_waiting_rows_are_masked_and_failures_are_told(on, monkeypatch):
    say = lambda event, row: subprocess.run([sys.executable, "-m", "share_info", "hook", event], input=row, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src"), "PYTHONUTF8": "1"}).stdout  # noqa: E731
    row = {"agent": "pi", "prompt": "password=hunter2hunter2 로 FAKE", "tool_input": {"command": "x --token abcdef123"}, "tool_result": "api_key: zzz999", "at": 1}
    got = json.loads(say("mask", json.dumps(row)))
    assert "FAKE" in got["prompt"] and not [w for w in ("hunter2", "abcdef123", "zzz999") if w in json.dumps(got)] and got["at"] == 1
    (on.folder / "store.sqlite").write_bytes(b"broken" * 100)
    for f in on.folder.glob("store.sqlite-*"):
        f.unlink()
    assert "DatabaseError" in json.loads(say("serve", json.dumps({"agent": "pi", "hook_event_name": "SessionStart", "session_id": "x", "cwd": str(on.root)})))["error"]


def test_stopped_session_says_so_when_reopened(on):
    pi(on, "SessionStart")
    pi(on, "UserPromptSubmit", prompt="기록 중지")
    assert pi(on, "SessionStart", source="resume") == {"shareInfo": {"off": True, "person": True}}


def test_repo_without_commits_gets_its_mark_later(tmp_path):
    root = tmp_path / "빈 저장소"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    a = Project.register(root)
    assert "first" not in a.info
    (root / "a").write_text("x")
    git(root, "add", ".")
    git(root, "commit", "-qm", "x")
    assert Project.open(root).info["first"] == git(root, "rev-parse", "HEAD").strip()


# ---- 겹침
def test_sent_twice_is_kept_once(on):
    prj = on
    for _ in range(2):
        assert "shareInfo" in pi(prj, "SessionStart", source="startup", event_id="e1")
        pi(prj, "UserPromptSubmit", prompt="FAKE 요청", event_id="e2")
        pi(prj, "PostToolUse", tool_name="write", tool_input={"path": "a.py"}, tool_use_id="c1", event_id="e3")
        pi(prj, "UserPromptSubmit", prompt="결정: FAKE 단위 = mm, 이유: FAKE 까닭", event_id="e4")
        pi(prj, "Stop", last_assistant_message="FAKE 답", event_id="e5")
        pi(prj, "SessionEnd", reason="quit", event_id="e6")
    assert [e["kind"] for e in prj.all("SELECT kind FROM events WHERE kind<>'knowledge' ORDER BY n")] == ["start", "prompt", "edit", "decided", "noted", "stop", "end"]
    assert len(prj.all("SELECT 1 FROM knowledge")) == 1


def test_repeating_call_numbers_are_not_thrown_away(on):
    """번호를 차례마다 처음부터 매기는 모델 서버에서도 새 일이 사라지지 않는다."""
    for i in range(3):
        pi(on, "PostToolUse", tool_name="bash", tool_input={"command": "pytest -q"}, exit_code=0, tool_use_id="call_1", event_id=f"e{i}")
    assert len(kinds(on, "cmd")) == 3


def test_hooks_in_two_places_record_claude_once(prj):
    for i in (1, 1, 2):
        claude(prj, "PostToolUse", tool_name="Bash", tool_input={"command": "pytest -q"}, tool_response={}, tool_use_id=f"toolu_{i}")
    assert len(kinds(prj, "cmd")) == 2


# ---- 누가 한 말인가
def test_only_what_a_person_typed_is_theirs(on):
    prj = on
    pi(prj, "SessionStart")
    pi(prj, "UserPromptSubmit", prompt="결정: FAKE 저장 = 에이전트가 지은 말", untyped=True)
    assert knowledge.confirmed(prj) == [] and kinds(prj, "prompt")[0]["by"] == "program"
    pi(prj, "UserPromptSubmit", prompt="FAKE 사람이 친 글")
    assert "by" not in kinds(prj, "prompt")[1]
    ran(prj, "write", path="a.py")
    pi(prj, "UserPromptSubmit", prompt="FAKE 하위 에이전트에게 준 글", untyped=True)
    got = brief.session(prj)
    assert "프로그램이나 에이전트가 넣은 요청: FAKE 하위" in got and "사용자가 친 요청: FAKE 하위" not in got


@pytest.mark.parametrize("run,env,mine", [(claude, {}, True), (claude, {"PI_SESSION_ID": "x"}, False), (claude, {"COPILOT_CLI": "1"}, False)])
def test_prompt_written_by_another_agent(prj, run, env, mine):
    run(prj, "UserPromptSubmit", prompt="결정: FAKE 단위 = mm", env=env)
    assert bool(knowledge.confirmed(prj)) is mine


def test_copilot_started_by_another_agent(prj):
    p = {"hook_event_name": "UserPromptSubmit", "session_id": "p", "timestamp": "x", "cwd": str(prj.root), "prompt": "FAKE"}
    hook.run(p, {"COPILOT_CLI": "1", "CLAUDECODE": "1"})
    hook.run(p, {"COPILOT_CLI": "1"})
    assert [d.get("by") for d in kinds(prj, "prompt")] == ["program", None]


# ---- 결과
@pytest.mark.parametrize("x,want", [({"exit_code": 0}, "pass"), ({"exit_code": 2, "is_error": True}, "fail"), ({"is_error": True, "tool_result": "..\nCommand exited with code 1"}, "fail"),
                                    ({"is_error": True, "tool_result": "..\nCommand timed out after 5 seconds"}, "unknown"), ({"is_error": True, "tool_result": "Command aborted"}, "unknown")])
def test_result_of_a_check(on, x, want):
    pi(on, "PostToolUse", tool_name="bash", tool_input={"command": "python -m pytest -q"}, **x)
    assert kinds(on, "cmd")[0]["result"] == want


def test_fork_carries_the_task_but_not_a_taken_one(on):
    prj = on
    pi(prj, "SessionStart", "a")
    ran(prj, "mcp__share_info__work_start", "a", result=Client(prj, "pi").call("work_start", title="FAKE 일"))
    pi(prj, "SessionEnd", "a", reason="fork")
    assert "# T-1 FAKE 일" in pi(prj, "SessionStart", "b", source="fork", parent_session="a")["additionalContext"]
    ran(prj, "write", "b", path="b.py")
    assert brief.files_of(prj, "task=?", 1) == ["b.py"]
    assert "# T-1" not in pi(prj, "SessionStart", "c", source="fork", parent_session="a")["additionalContext"]      # 이미 b 가 잇고 있다


def test_resumed_session_keeps_its_own_task(on, monkeypatch):
    monkeypatch.setenv("SHARE_INFO_SESSION", "pi:a")
    pi(on, "SessionStart", "a")
    ran(on, "mcp__share_info__work_start", "a", result=Client(on, "pi").call("work_start", title="FAKE 일"))
    pi(on, "SessionEnd", "a", reason="quit")
    pi(on, "SessionStart", "a", source="startup")
    assert Client(on, "pi").call("work_start", task="T-1").startswith("작업 번호: T-1")
    monkeypatch.delenv("SHARE_INFO_SESSION")
    assert "하고 있었습니다" in Client(on, "pi").call("work_start", task="T-1", bad=True)


# ---- 다른 곳의 파일
def test_tools_acting_elsewhere_stop_the_recording(on):
    prj = on
    pi(prj, "SessionStart")
    tid = Desk(prj).create("FAKE 일")
    Desk(prj).link("pi:s1", tid)
    ran(prj, "bash", ok=False, command="pytest -q")
    out = pi(prj, "Elsewhere", files=["/srv/x/a.py"])
    assert out["shareInfo"]["off"] and "share-info pi --ssh" in out["systemMessage"] and "work_verify" in out["additionalContext"]
    ran(prj, "write", path="a.py")
    assert kinds(prj, "edit") == [] and pi(prj, "SessionStart", source="resume") == {"shareInfo": {"off": True, "person": False}}
    assert "pytest" not in brief.full(Desk(prj), tid) and brief.loose_sessions(prj) == []


def test_edit_on_the_pc_does_not_enter_the_servers_record(on):
    prj, f = on, on.root / "app.py"
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    pi(prj, "PostToolUse", tool_name="edit", tool_input={"path": str(f)}, local_sha=sha)
    assert kinds(prj, "edit")[0]["files"] == ["app.py"]    # 붙여 쓰는 폴더라 서버에서도 같은 내용
    out = pi(prj, "PostToolUse", tool_name="edit", tool_input={"path": str(f)}, local_sha="0" * 64)
    assert out["shareInfo"]["off"] and len(kinds(prj, "edit")) == 1


def test_late_records_keep_their_own_time_and_do_not_overrule(on):
    prj = on
    pi(prj, "SessionStart")
    hour = 3_600_000
    pi(prj, "UserPromptSubmit", prompt="FAKE 한 시간 전", late=True, age=hour, event_id="x1")
    t = prj.one("SELECT t FROM events WHERE kind='prompt'")["t"]
    assert ago(minutes=61) < t < ago(minutes=59) and prj.one("SELECT last FROM sessions")["last"] > ago(minutes=1)
    claude(prj, "UserPromptSubmit", prompt="결정: FAKE 단위 = mm")
    pi(prj, "UserPromptSubmit", prompt="결정: FAKE 단위 = inch", late=True, age=hour, event_id="x2")
    assert [k["text"] for k in knowledge.confirmed(prj)] == ["mm"] and prj.one("SELECT text FROM knowledge WHERE state='proposed'")["text"] == "inch"
    assert pi(prj, "PostToolUse", tool_name="write", tool_input={"path": "a.py"}, late=True, age=hour) == {} and len(kinds(prj, "edit")) == 1


def test_remote_folder_map(tmp_path, home):
    with pytest.raises(Refused):
        install.pi_remote(tmp_path, "-oProxyCommand=x:/y")
    with pytest.raises(Refused):
        install.pi_remote(tmp_path, "server")
    install.pi_remote(tmp_path, "me@dev:/srv/x")
    assert install.pi_remotes() == {str(tmp_path): "me@dev:/srv/x"}
    install.pi_remote(tmp_path, "")
    assert install.pi_remotes() == {}


def test_network_drive(tmp_path, monkeypatch, prj):
    assert store.network_drive(tmp_path) == ""
    monkeypatch.setattr(install, "network_drive", lambda p: "nfs4" if p == install.home() else "")
    assert any("네트워크 드라이브(nfs4)" in x for x in install.init(prj)) and any("nfs4" in x for _, x in install.doctor(prj))


def test_doctor_sees_an_old_extension(on):
    assert (True, "pi: 확장이 있고 이 저장소에서 켜짐") in install.doctor(on)
    install.pi_file().write_text("옛 판")
    assert any(not ok and "다른 판" in x for ok, x in install.doctor(on))


# ---- 인계 초안
def test_handover_draft_comes_only_from_records(prj, monkeypatch):
    claude(prj, "SessionStart")
    claude(prj, "UserPromptSubmit", prompt="FAKE 원래 문장은 나가지 않는다")
    a = Client(prj)
    claude(prj, "PostToolUse", tool_name="work_start", tool_input={}, tool_response=[{"type": "text", "text": a.call("work_start", title="FAKE 일", goal="FAKE 목표", done_when=[{"text": "FAKE 기준"}])}])
    claude(prj, "UserPromptSubmit", prompt="결정: FAKE 저장 = 파일로 한다, 이유: FAKE 간단해서")
    a.call("work_note", task="T-1", kind="failed", text="FAKE 안 된 것", files=["app.py"])
    a.call("work_note", task="T-1", kind="decision", text="FAKE 에이전트가 고른 것")
    (prj.root / "app.py").write_text("x = 5\n")
    before = prj.one("SELECT max(n) FROM events")[0]
    got = a.call("work_handover", task="T-1")
    for want in ("인계 초안", "아직 아무 데도 올리지 않았습니다", "FAKE 목표", "[에이전트 Claude Code] FAKE 안 된 것 (파일: app.py)", "[사람이 적음] FAKE 저장: 파일로 한다. 이유: FAKE 간단해서",
                 "[에이전트 Claude Code] FAKE 에이전트가 고른 것", "남은 일을 적은 기록이 없음", "커밋하지 않은 파일 1개는 받는 사람에게 없음", "올린 적이 있는지 모름"):
        assert want in got, want
    assert "원래 문장" not in got and prj.one("SELECT max(n) FROM events")[0] == before
    with pytest.raises(Refused, match="team on"):
        team.masked(prj, handover.draft(prj, 1))


def test_agent_cannot_share_a_handover(prj, monkeypatch):
    Desk(prj).create("FAKE 일")
    r = subprocess.run([sys.executable, "-m", "share_info", "handover", "T-1", "--share"], cwd=prj.root, capture_output=True, stdin=subprocess.DEVNULL, env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1] / "src"), "PYTHONUTF8": "1"})
    assert r.returncode == 1 and "사람이 터미널에서" in r.stderr.decode("utf-8")


# ==== 실제 pi 1.12 와 가짜 모델
PI = os.environ.get("PI_BIN") or shutil.which("pi")      # 윈도우에서는 dist/cli.js 를 준다. pi.cmd 는 글의 따옴표를 망가뜨린다
RUN_PI = ["node", PI] if PI and PI.endswith(".js") else [PI]
real = pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and PI), reason="SHARE_INFO_REAL=1 과 pi 가 필요")
posix = pytest.mark.skipif(os.name == "nt", reason="셸 스크립트로 만든 가짜 명령을 쓴다")
MODEL = ["--model", "fake/fake"]
FAKE_SSH = r"""
import os, subprocess, sys, time
a, box = sys.argv[1:], os.environ["FAKE_SSH_BOX"]
while a and a[0].startswith("-"):
    a = a[2:] if a[0] in ("-o", "-p", "-i", "-J", "-l", "-F") else a[1:]
box += "2" if a[0] == "me@two" else ""
open(os.path.join(box, "calls"), "a", encoding="utf-8").write(" ".join(a)[:60].replace("\n", " ") + "\n")
if os.path.exists(os.path.join(box, "끊김")) or a[0] not in ("me@dev", "me@two"):
    print("ssh: connect to host dev port 22: Connection refused", file=sys.stderr)
    sys.exit(255)
while os.path.exists(os.path.join(box, "느림")):
    time.sleep(0.1)
env = {k: v for k, v in os.environ.items() if not k.startswith(("SHARE_INFO", "PI_", "AI_AGENT"))}
p = subprocess.Popen(["sh", "-c", a[1]], cwd=box, env={**env, "HOME": os.path.join(box, "home"), "FAKE_SSH_BOX": box}, start_new_session=True)
while p.poll() is None:
    try:
        p.wait(0.1)
    except subprocess.TimeoutExpired:
        if os.path.exists(os.path.join(box, "느림")) and not os.path.exists(os.path.join(box, "끊김")):
            open(os.path.join(box, "멈춘 것"), "a").write(f"{p.pid}\n")
            os.killpg(p.pid, 19)
            while os.path.exists(os.path.join(box, "느림")):
                if os.getppid() == 1:
                    break
                time.sleep(0.1)
            os.killpg(p.pid, 18)
        if os.path.exists(os.path.join(box, "끊김")):
            os.killpg(p.pid, 9)
            sys.exit(255)
sys.exit(p.returncode)
"""
# pi 공식 예제(examples/extensions/ssh.ts)와 같은 방식: write·edit·bash 를 SSH 로 돌린다. 깃발 이름만 바꿀 수 있다
REMOTE_TOOLS = """
import { spawnSync } from "node:child_process";
import { createBashTool, createEditTool, createWriteTool } from "@earendil-works/pi-coding-agent";
export default function (pi) {
  pi.registerFlag("FLAG", { type: "string" });
  const cwd = process.cwd();
  const at = () => (pi.getFlag("FLAG") ?? "me@dev:/").split(":");
  const far = (p) => p.replace(cwd, at()[1]);
  const ssh = (c, input) => { const r = spawnSync("ssh", [at()[0], c], { input }); if (r.status !== 0) throw new Error("SSH failed " + r.status); return r.stdout; };
  const q = (s) => "'" + s + "'";
  const file = { readFile: async (p) => ssh("cat " + q(far(p))), access: async (p) => void ssh("test -r " + q(far(p))), writeFile: async (p, c) => void ssh("cat > " + q(far(p)), c), mkdir: async (p) => void ssh("mkdir -p " + q(far(p))) };
  const bash = { exec: async (c, d, { onData }) => { const r = spawnSync("ssh", [at()[0], "cd " + q(far(d)) + " && " + c]); onData(r.stdout); onData(r.stderr); return { exitCode: r.status }; } };
  pi.registerTool(createWriteTool(cwd, { operations: file }));
  pi.registerTool(createEditTool(cwd, { operations: file }));
  pi.registerTool(createBashTool(cwd, { operations: bash }));
}
"""


class Pi:
    def __init__(self, tmp, port, cwd):
        self.tmp, self.cwd, self.agent = tmp, cwd, tmp / "pi-agent"
        self.agent.mkdir(exist_ok=True)
        (self.agent / "models.json").write_text(json.dumps({"providers": {"fake": {"baseUrl": f"http://127.0.0.1:{port}/v1", "apiKey": "fake", "api": "openai-completions", "models": [{"id": "fake", "contextWindow": 128000, "maxTokens": 1000}]}}}))
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "SHARE_INFO_HOME", "COMSPEC", "PATHEXT", "FAKE_SSH_BOX")}
        self.env = {**keep, "HOME": str(tmp), "USERPROFILE": str(tmp), "PI_CODING_AGENT_DIR": str(self.agent), "PI_OFFLINE": "1", "NO_PROXY": "127.0.0.1", "PYTHONPATH": str(Path(__file__).parents[1] / "src")}

    def __call__(self, *args, bad=False, cwd=None, **env):
        r = subprocess.run([*RUN_PI, *MODEL, *args], cwd=cwd or self.cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, env={**self.env, **env})
        assert bad or r.returncode == 0, r.stdout + r.stderr
        return r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def rpc(self, *steps, args=()):
        """steps 를 차례로 보내고, 글이면 그 차례가 끝날 때까지 기다린다. 확장에는 화면이 있는 것으로 보인다."""
        p = subprocess.Popen([*RUN_PI, *MODEL, "--mode", "rpc", *args], cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env)
        out = []

        def until(ok):
            for raw in p.stdout:
                out.append(json.loads(raw))
                if ok(out[-1]):
                    return
        for i, s in enumerate(steps):
            if callable(s):
                s()
                continue
            p.stdin.write(json.dumps({"id": f"r{i}", **s}).encode() + b"\n")
            p.stdin.flush()
            until(lambda m, i=i: m.get("type") == "response" and m.get("id") == f"r{i}")
            assert out[-1]["success"], out[-1]
            if s["type"] == "prompt" and not s["message"].startswith("/"):
                until(lambda m: m.get("type") == "agent_settled")
        p.stdin.close()
        until(lambda m: False)      # 닫히는 동안의 것까지
        p.wait(30)
        return out


@pytest.fixture
def rig(prj, tmp_path, llm, monkeypatch):  # noqa: F811
    port, log = llm
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    install.init(prj, pi=True)
    return prj, Pi(tmp_path, port, prj.root), log


@real
def test_real_pi_records_and_receives(rig):
    prj, run, log = rig
    checks.propose(prj, "tests", OK, "person")
    knowledge.add(prj, "FAKE 단위는 mm", by="person", topic="단위")
    run("-p", "FAKE 만들어줘 " + call("mcp__share_info__work_start", title="FAKE 변환", done_when=[{"check": "tests"}]) + call("write", path="convert.py", content="x = 1\n")
        + call("edit", path="app.py", edits=[{"oldText": "x = 1", "newText": "x = 2"}]) + call("bash", command="python -m pytest -q --co; exit 1")
        + call("mcp__share_info__work_note", task="T-1", kind="failed", text="FAKE 반올림은 안 됨", files=["app.py"]) + call("edit", path="app.py", edits=[{"oldText": "x = 2", "newText": "x = 3"}]))
    got = requests(log)
    assert "FAKE 단위는 mm" in text(got[0]) and "사용자가 친 글이 아닙니다" in text(got[0]) and "mcp__share_info__work_start" in text(got[0]["tools"])
    assert "방금 고친 파일에 남은 기록" in text(got[-1]) and "FAKE 반올림은 안 됨" in text(got[-1])
    s = prj.all("SELECT * FROM sessions")
    assert len(s) == 1 and s[0]["tool"] == "pi" and s[0]["task"] == 1 and s[0]["ended"] == 1
    assert [e["kind"] for e in prj.all("SELECT kind FROM events WHERE session=? ORDER BY n", s[0]["id"])] == ["start", "prompt", "edit", "edit", "cmd", "edit", "lesson", "stop", "end"]
    assert "by" not in kinds(prj, "prompt")[0] and "가짜 답" in kinds(prj, "stop")[0]["text"] and Desk(prj).row(1)["tool"] == "pi"
    assert not (Path(os.environ["SHARE_INFO_HOME"]) / "errors.log").exists()


@real
def test_real_pi_is_quiet_where_it_is_off(rig, tmp_path):
    prj, run, log = rig
    off = make_repo(tmp_path / "끈 저장소")
    out = run("-p", "FAKE " + call("write", path="a.py", content="x"), cwd=off)
    assert "share-info" not in out + text(requests(log)) and (off / "a.py").exists()
    assert prj.one("SELECT 1 FROM sessions") is None and Project.open(off) is None


@real
def test_real_pi_with_two_copies_records_once(rig):
    prj, run, _ = rig
    shutil.copy(install.pi_file(), run.agent / "extensions" / "copy.ts")
    run("-p", "FAKE " + call("write", path="a.py", content="x"), "-e", str(run.agent / "extensions" / "copy.ts"))
    assert [len(kinds(prj, k)) for k in ("start", "prompt", "edit", "stop", "end")] == [1] * 5


@real
@posix
def test_real_pi_started_by_agents(rig):
    """pi 가 셸로 띄운 pi 는 그 세션의 일이고, 다른 에이전트가 띄운 pi 의 요청은 사람의 말이 아니다."""
    prj, run, _ = rig
    inner = " ".join(f'"{x}"' for x in [PI, *MODEL, "-p"]) + " 'FAKE 하위 [[tool:write {\\\"path\\\":\\\"in.py\\\",\\\"content\\\":\\\"x\\\"}]]' < /dev/null"
    script = prj.root / "sub.sh"
    script.write_text(inner.replace('\\"', '"'), encoding="utf-8")
    run("-p", "FAKE 겉 " + call("bash", command="sh sub.sh"))
    s = prj.all("SELECT * FROM sessions")
    assert (prj.root / "in.py").exists() and len(s) == 1
    assert [d["text"][:6] for d in kinds(prj, "prompt")] == ["FAKE 겉"[:6]] and {"files": ["in.py"]}.items() <= kinds(prj, "edit")[0].items()
    run("-p", "결정: FAKE 단위 = mm", CLAUDECODE="1")
    assert knowledge.confirmed(prj) == [] and kinds(prj, "prompt")[-1]["by"] == "program"
    run("-p", "결정: FAKE 단위 = mm")
    assert [k["text"] for k in knowledge.confirmed(prj)] == ["mm"]


@real
def test_real_pi_resume_fork_reload_compact(rig):
    prj, run, log = rig
    run("-p", "FAKE 처음 " + call("mcp__share_info__work_start", title="FAKE 일"))
    first = prj.one("SELECT id FROM sessions")["id"].split(":")[1]
    n = len(requests(log))
    run("--continue", "-p", "FAKE 이어서 " + call("mcp__share_info__work_start", task="T-1"))
    assert len(prj.all("SELECT 1 FROM sessions")) == 1 and "하고 있었습니다" not in text(requests(log)[n:])      # 제 작업에서 밀려나지 않는다
    assert [d["text"][:7] for d in kinds(prj, "prompt")] == ["FAKE 처음", "FAKE 이어서"[:7]]      # 앞의 대화를 다시 적지 않는다
    run("--fork", first, "-p", "FAKE 갈래 " + call("write", path="fork.py", content="x"))
    assert len(prj.all("SELECT 1 FROM sessions WHERE task=1")) == 2 and brief.files_of(prj, "task=?", 1) == ["fork.py"]
    had = len(kinds(prj, "start"))
    out = run.rpc({"type": "prompt", "message": "FAKE 프로그램이 준 글"}, {"type": "new_session"}, {"type": "prompt", "message": "FAKE 둘째"})
    assert kinds(prj, "prompt")[-1]["by"] == "program" and len(kinds(prj, "start")) == had + 2
    assert any(m.get("method") == "setStatus" and "기록 중" in str(m.get("statusText")) for m in out)


@real
def test_real_pi_is_asked_to_leave_notes(rig):
    prj, run, log = rig
    run("-p", "FAKE " + "".join(call("write", path=f"c{i}.py", content="x") for i in range(3)))
    assert "어느 작업인지 정하지 않았습니다" in text(requests(log)[-1]) and len(kinds(prj, "nudge")) == 1 and len(kinds(prj, "stop")) == 2


@real
@posix
def test_real_pi_work_and_plan(rig, monkeypatch):
    prj, run, log = rig
    no = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
    checks.propose(prj, "tests", no, "person")
    tid = Desk(prj).create("FAKE 맡긴 일", goal="FAKE 맡긴 목표 " + call("bash", command="touch bad"), criteria=[{"check": "tests"}], by="person")
    for k, v in run.env.items():
        monkeypatch.setenv(k, v)
    exe = run.tmp / "pi-fake"
    exe.write_text(f'#!/bin/sh\nexec "{PI}" "$@" --model fake/fake\n')
    exe.chmod(0o755)
    monkeypatch.setenv("SHARE_INFO_PI", str(exe))
    assert "바뀐 코드" in runner.run(prj, tid, "pi", 1, 1, say=lambda s: None)
    got = requests(log)
    assert "FAKE 맡긴 목표" in text(got[0])
    names = {t["function"]["name"] for t in got[0]["tools"]}
    assert "bash" not in names and {"edit", "write", "mcp__share_info__work_verify"} <= names
    n = len(got)
    out = runner.plan(prj, "FAKE 큰 요구 " + call("mcp__share_info__work_plan", tasks=[{"title": "FAKE 나눈 일", "goal": "FAKE", "done_when": [{"check": "tests"}]}]), "pi", 1)
    names = {t["function"]["name"] for t in requests(log)[n]["tools"]}
    assert "제안한 일 1개" in out and not names & {"bash", "edit", "write", "mcp__share_info__work_start"}


# ---- PC 에서 pi 를 켜고 SSH 로 서버의 파일을 고친다
@pytest.fixture
def far(tmp_path, llm, monkeypatch):  # noqa: F811
    port, log = llm
    box = tmp_path / "server"
    root = make_repo(box / "proj", **{"sub/b.py": "b = 1\n"})
    (box / "home").mkdir()
    monkeypatch.setenv("SHARE_INFO_HOME", str(box / "home" / ".share-info"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(box / "home" / ".pi" / "agent"))
    prj = Project.register(root)
    install.init(prj, vscode=True, pi=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "fake_ssh.py").write_text(FAKE_SSH, encoding="utf-8")
    (bin_ / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_ / "fake_ssh.py"}" "$@"\n')
    (bin_ / "ssh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_SSH_BOX", str(box))
    pc = tmp_path / "내 PC 폴더"
    pc.mkdir()
    run = Pi(tmp_path, port, pc)
    run.env["SHARE_INFO_HOME"] = str(tmp_path / "pc-home")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(run.agent))
    install.pi_install()
    for flag in ("ssh", "remote"):
        (tmp_path / f"{flag}.ts").write_text(REMOTE_TOOLS.replace("FLAG", flag), encoding="utf-8")
    run.box, run.to = box, f"me@dev:{root}"
    run.ssh = ["-e", str(tmp_path / "ssh.ts"), "--ssh", run.to]
    return prj, run, log


@real
@posix
def test_pc_pi_and_vscode_on_the_server_share_one_record(far):
    prj, run, log = far
    checks.propose(prj, "tests", f'"{sys.executable}" -c "import os; print(\'1 passed\' if os.path.exists(\'far.py\') else exit(1))"', "person")
    v = {"hook_event_name": "PostToolUse", "session_id": "vs", "timestamp": "2026-12-29T00:00:00Z", "cwd": str(prj.root)}      # VS Code 원격 창의 Copilot 은 서버에서 돈다
    hook.run({**v, "hook_event_name": "UserPromptSubmit", "prompt": "FAKE VS Code 에서 친 글"}, {})
    b = Client(prj, "Visual Studio Code")
    hook.run({**v, "tool_name": "share-info-work_start", "tool_input": {}, "tool_result": {"result_type": "success", "text_result_for_llm": b.call("work_start", title="FAKE 원격 일", done_when=[{"check": "tests"}])}}, {})
    b.call("work_note", task="T-1", kind="failed", text="FAKE 여기서는 안 됨", files=["sub/b.py"])
    b.call("work_note", task="T-1", kind="next", text="FAKE pi 가 이어서")
    prj.db.execute("UPDATE sessions SET ended=1")
    run(*run.ssh, "-p", "FAKE 이어서 " + call("mcp__share_info__work_start", task="T-1") + call("write", path="far.py", content="y = 1\n")
        + call("edit", path=str(prj.root / "sub" / "b.py"), edits=[{"oldText": "b = 1", "newText": "b = 2"}]) + call("bash", command="pwd")
        + call("mcp__share_info__work_verify", task="T-1", summary="FAKE 바꾼 것"))
    got = requests(log)
    assert "FAKE pi 가 이어서" in text(got[0]) and "FAKE 여기서는 안 됨" in text(got[3])
    assert "커밋 전" in text(got[-1])                       # 확인이 서버의 코드에서 돌았다. PC 폴더는 비어 있다
    s = prj.one("SELECT * FROM sessions WHERE tool='pi'")
    assert s["task"] == 1 and s["ended"] == 1 and sorted(brief.files_of(prj, "session=?", s["id"])) == ["far.py", "sub/b.py"]
    assert not (run.tmp / "pc-home" / "projects").exists() and list(run.cwd.iterdir()) == []
    assert "FAKE 바꾼 것" in brief.full(Desk(prj), 1)


@real
@posix
def test_connection_drops_and_nothing_is_lost_or_doubled(far):
    prj, run, _ = far
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5))  # noqa: E731
    write = lambda n: call("write", path=f"{n}.py", content="x")  # noqa: E731
    out = run.rpc({"type": "prompt", "message": "FAKE 하나 " + write("a")}, cut, {"type": "prompt", "message": "FAKE 둘 (끊김) password=hunter2hunter2"}, {"type": "prompt", "message": "FAKE 셋 (끊김)"}, args=run.ssh)
    assert any("연결이 끊겨" in str(m.get("message")) for m in out)
    assert len(kinds(prj, "prompt")) == 1 and kinds(prj, "end") == []
    kept = list((run.tmp / "pc-home" / "pi-waiting").iterdir())
    assert len(kept) == 1 and kept[0].stat().st_mode & 0o077 == 0
    down.unlink()
    lines = kept[0].read_text(encoding="utf-8")
    assert "FAKE 둘" in lines and "hunter2" not in lines      # PC 의 파일에도 비밀값은 가려 둔다
    kept[0].write_text(lines + lines.splitlines()[0] + "\n" + '{"agent": "pi", "ev', encoding="utf-8")      # 답을 못 받아 또 보낸 것과, 적다가 꺼진 줄
    run(*run.ssh, "-p", "FAKE 다시 연 뒤")
    assert [d["text"][:7] for d in kinds(prj, "prompt")] == ["FAKE 하나", "FAKE 둘 ", "FAKE 셋 ", "FAKE 다시"]
    assert len(kinds(prj, "end")) == 2 and prj.one("SELECT count(*) FROM sessions WHERE ended=1")[0] == 2
    assert not (run.tmp / "pc-home" / "pi-waiting").exists() or list((run.tmp / "pc-home" / "pi-waiting").iterdir()) == []


@real
@posix
def test_mcp_comes_back_after_a_drop(far):
    prj, run, _ = far
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5), down.unlink())  # noqa: E731
    run.rpc({"type": "prompt", "message": "FAKE " + call("mcp__share_info__work_start", title="FAKE 일")}, cut, {"type": "prompt", "message": "FAKE 둘 " + call("mcp__share_info__work_note", task="T-1", kind="next", text="FAKE 다시 붙음")}, args=run.ssh)
    assert Desk(prj).view(1).next == "FAKE 다시 붙음"


@posix
def test_pi_command_checks_the_server(far, capsys, monkeypatch):
    prj, run, _ = far
    monkeypatch.setenv("SHARE_INFO_HOME", str(run.tmp / "pc-home"))
    monkeypatch.chdir(run.cwd)
    from share_info import cli
    assert cli.main(["pi", "--ssh", run.to]) == 0 and "준비가 됐습니다" in capsys.readouterr().out
    assert install.pi_remotes() == {str(run.cwd.resolve()): run.to}
    assert cli.main(["pi", "--ssh", "me@dev:/없는/폴더"]) == 1 and "폴더가 없습니다" in capsys.readouterr().out
    (run.box / "끊김").touch()
    assert cli.main(["pi", "--ssh", run.to]) == 1 and "접속하지 못했습니다" in capsys.readouterr().out


@real
@posix
def test_server_unreachable_from_the_start_then_back(far):
    prj, run, log = far
    down = run.box / "끊김"
    down.touch()
    again = lambda: (down.unlink(), time.sleep(21))  # noqa: E731
    run.rpc({"type": "prompt", "message": "FAKE 닿기 전"}, again, {"type": "prompt", "message": "FAKE 닿은 뒤"}, args=run.ssh)
    assert [d["text"] for d in kinds(prj, "prompt")] == ["FAKE 닿기 전", "FAKE 닿은 뒤"] and len(kinds(prj, "start")) == 1
    assert text(requests(log)[-1]).count("# 작업 이력: ") == 1      # 늦게라도 이력을 한 번 받는다


@real
@posix
def test_server_without_share_info_or_not_turned_on(far):
    prj, run, _ = far
    install.pi_off(prj)
    install.pi_install()      # 시험에서는 서버와 PC 가 확장 폴더를 같이 쓴다
    assert "pi 기록을 켜지 않은 저장소" in run(*run.ssh, "-p", "FAKE")
    assert "서버에 그 폴더가 없습니다" in run("-e", str(run.tmp / "ssh.ts"), "--ssh", "me@dev:/없는/폴더", "-p", "FAKE")
    shutil.rmtree(run.box / "home" / ".share-info" / "bin")
    (run.tmp / "bin" / "node").symlink_to(shutil.which("node"))
    out = run(*run.ssh, "-p", "FAKE " + call("write", path="z.py", content="x"), PATH=f"{run.tmp / 'bin'}:/usr/bin:/bin")
    assert "서버에 share-info 가 없습니다" in out and (prj.root / "z.py").exists()
    assert not (run.tmp / "pc-home" / "pi-waiting").exists()      # 보낼 수 없는 것을 쌓아 두지 않는다


@real
@posix
def test_remote_tools_we_were_not_told_about(far, tmp_path):
    """이름이 다른 SSH 확장: 켜 둔 PC 저장소의 기록에 섞이기 전에 멈추고, 서버를 적어 주면 서버에 기록한다."""
    prj, run, log = far
    pc_home = run.tmp / "pc-home"
    os.environ["SHARE_INFO_HOME"], server_home = str(pc_home), os.environ["SHARE_INFO_HOME"]
    here = Project.register(make_repo(tmp_path / "pc-repo"))
    install.pi_on(here)
    args = ["-e", str(run.tmp / "remote.ts"), "--remote", run.to]
    out = run(*args, "-p", "FAKE " + call("write", path="app.py", content="x = 9\n") + call("write", path="q.py", content="x"), cwd=here.root)
    assert "share-info pi --ssh" in out and (prj.root / "q.py").exists() and (here.root / "app.py").read_text() == "x = 1\n"
    assert kinds(here, "edit") == [] and here.one("SELECT private FROM sessions")[0] == 2 and "work_verify" in text(requests(log)[-1])
    install.pi_remote(here.root, run.to)
    run(*args, "-p", "FAKE 서버에 " + call("write", path="r.py", content="x"), cwd=here.root)
    os.environ["SHARE_INFO_HOME"] = server_home
    assert kinds(prj, "edit")[0]["files"] == ["r.py"] and len(kinds(here, "prompt")) == 1
    run("-p", "FAKE 확장 없이 " + call("write", path="pc.py", content="x"), cwd=here.root)      # 서버라고 적었는데 PC 의 파일을 고친다
    assert (here.root / "pc.py").exists() and len(kinds(prj, "edit")) == 1 and prj.one("SELECT 1 FROM sessions WHERE private=2")


@real
@posix
def test_typed_on_the_screen(far):
    """화면에서 직접 친 글은 사람의 말이다. 서버의 기록에 그렇게 남고, 연결이 끊긴 동안 친 것도 같다."""
    import fcntl
    import pty
    import struct
    import termios
    import threading
    prj, run, log = far
    main, side = pty.openpty()
    fcntl.ioctl(side, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
    p = subprocess.Popen([*RUN_PI, *MODEL, *run.ssh], cwd=run.cwd, stdin=side, stdout=side, stderr=side, env={**run.env, "TERM": "xterm-256color", "LANG": "C.UTF-8"}, start_new_session=True)
    os.close(side)
    seen = bytearray()

    def drain():
        while True:
            try:
                seen.extend(os.read(main, 65536))
            except OSError:
                return
    threading.Thread(target=drain, daemon=True).start()

    def wait(ok, what):
        for _ in range(150):
            if ok():
                return
            time.sleep(0.1)
        raise AssertionError(what + "\n" + seen.decode("utf-8", "replace")[-3000:])

    def type_(s):
        os.write(main, s.encode())
        time.sleep(0.5)
        os.write(main, b"\r")
    try:
        wait(lambda: "기록 중 (me@dev)".encode() in seen and kinds(prj, "start"), "시작")
        type_("결정: FAKE 단위 = mm")
        wait(lambda: len(kinds(prj, "stop")) == 1, "첫 차례")
        (run.box / "끊김").touch()
        time.sleep(0.5)
        type_("결정: FAKE 색 = 회색")
        wait(lambda: "연결이 끊겨".encode() in seen and len(requests(log)) == 2, "끊긴 차례")
        (run.box / "끊김").unlink()
        os.write(main, b"\x04")
        p.wait(20)
    finally:
        p.poll() is None and p.kill()
        os.close(main)
    assert [k["text"] for k in knowledge.confirmed(prj)] == ["mm"]
    run(*run.ssh, "-p", "FAKE 다시 연 뒤")
    assert sorted(k["text"] for k in knowledge.confirmed(prj)) == ["mm", "회색"]


@real
@posix
def test_mounted_folder_goes_to_the_same_server_record(far):
    """서버의 폴더를 PC 에 붙여 놓고(SSHFS 처럼) 그 안에서 연 pi: 도구는 PC 에서 돌지만 파일은 서버의 것이다."""
    prj, run, _ = far
    m = run.tmp / "붙인 폴더"
    m.symlink_to(prj.root)
    os.environ["SHARE_INFO_HOME"], old = str(run.tmp / "pc-home"), os.environ["SHARE_INFO_HOME"]
    install.pi_remote(m.resolve(), run.to)
    os.environ["SHARE_INFO_HOME"] = old
    run("-p", "FAKE " + call("write", path="m.py", content="x = 1\n") + call("edit", path="app.py", edits=[{"oldText": "x = 1", "newText": "x = 2"}]), cwd=m)
    assert [d["files"] for d in kinds(prj, "edit")] == [["m.py"], ["app.py"]] and not prj.one("SELECT 1 FROM sessions WHERE private=2")
