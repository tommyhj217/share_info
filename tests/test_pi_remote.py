"""pi 의 세션이 바뀌거나, 서버가 적지 못하거나, 연결과 폴더가 도중에 바뀔 때. 다른 세션이나 프로젝트에 섞이지 않고, 잃거나 겹치지 않는다.

    SHARE_INFO_REAL=1 python -m pytest -q tests/test_pi_remote.py

pi 는 실제 것, 모델과 ssh 와 pi-ssh-remote 는 가짜다 (fake_pi_ssh_remote.ts). 실제 확장으로 볼 것은 docs/CHECKLIST.md 의 SI-25~27 에 있다.
"""
import contextlib
import json
import os
import signal
import sqlite3
import time
from pathlib import Path

import pytest
from conftest import make_repo
from test_pi import far, kinds, on, pi, posix, real, rig  # noqa: F401
from test_real_tools import call, llm, requests, text  # noqa: F401

from share_info import hook, install, knowledge
from share_info.store import Project
from share_info.work import Desk

STUB = str(Path(__file__).with_name("fake_pi_ssh_remote.ts"))
WAITING = "pi-waiting"


def say(t):
    return {"type": "prompt", "message": t}


def write(n):
    return call("write", path=f"{n}.py", content="x = 1\n")


def told(out):
    return " / ".join(str(m.get("message")) for m in out if m.get("method") == "notify")


def shown(out):
    """share-info 가 마지막으로 보인 상태."""
    return [m.get("statusText") for m in out if m.get("method") == "setStatus" and m.get("statusKey") == "share-info"][-1:]


def prompts(prj):
    return [d["text"].split(" [[")[0] for d in kinds(prj, "prompt")]


def edits(prj):
    return [f for d in kinds(prj, "edit") for f in d["files"]]


def kept(run):
    d = run.tmp / "pc-home" / WAITING
    return "".join(p.read_text(encoding="utf-8") for p in sorted(d.glob("*.jsonl"))) if d.is_dir() else ""


def tools(req):
    return {t["function"]["name"] for t in req["tools"]}


@pytest.fixture
def two(far, tmp_path):  # noqa: F811
    """me@dev 에 켠 프로젝트 둘과 켜지 않은 것 하나, me@two 에 하나. PC 폴더도 켠 저장소다."""
    prj, run, log = far
    knowledge.add(prj, "FAKE 첫째의 규칙", by="person", topic="규칙")
    b = Project.register(make_repo(run.box / "둘째"))
    install.pi_on(b)
    knowledge.add(b, "FAKE 둘째의 규칙", by="person", topic="규칙")
    make_repo(run.box / "끈 것")
    box2 = Path(str(run.box) + "2")
    old = os.environ["SHARE_INFO_HOME"]
    os.environ["SHARE_INFO_HOME"] = str(box2 / "home" / ".share-info")
    c = Project.register(make_repo(box2 / "셋째"))
    install.init(c, pi=True)
    knowledge.add(c, "FAKE 셋째의 규칙", by="person", topic="규칙")
    os.environ["SHARE_INFO_HOME"] = str(run.tmp / "pc-home")
    here = Project.register(make_repo(tmp_path / "pc 저장소"))
    install.pi_on(here)
    knowledge.add(here, "FAKE PC 의 규칙", by="person", topic="규칙")
    install.pi_install()
    os.environ["SHARE_INFO_HOME"] = old
    run.cwd = here.root
    for p in (prj, b, c, here):
        p.db                                    # 저마다 제 자리의 파일을 열어 둔다
    run.a, run.b, run.c, run.here = prj, b, c, here
    return run, log


def link(host="me@dev"):
    return say(f"/remote ssh {host}")


def cd(prj):
    return say(f"/remote cd {prj.root if isinstance(prj, Project) else prj}")


class broken:
    """저장 파일을 열 수 없게 했다가 되돌린다."""

    def __init__(self, prj):
        self.f = prj.folder / "store.sqlite"
        self.db = prj

    def start(self):
        self.db.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.db.db.close()
        self.db._db = None
        self.f.rename(self.f.with_name("old"))
        self.f.mkdir()

    def stop(self):
        self.f.rmdir()
        self.f.with_name("old").rename(self.f)


# ---- 1. 세션이 바뀌거나 끝날 때
@real
@posix
def test_stopped_session_lets_go_of_everything(far):  # noqa: F811
    prj, run, log = far
    knowledge.add(prj, "FAKE 단위는 mm", by="person", topic="단위")
    out = run.rpc(say("FAKE 하나"), say("기록 중지"), say("FAKE 둘 " + write("off")), {"type": "new_session"}, say("FAKE 새 세션"), args=run.ssh)
    got = requests(log)
    assert "mcp__share_info__work_start" in tools(got[0]) and "mcp__share_info__work_start" not in tools(got[2]) and "mcp__share_info__work_start" in tools(got[-1])
    assert prompts(prj) == ["FAKE 하나", "FAKE 새 세션"] and edits(prj) == []
    assert "기록을 멈췄습니다" in told(out)


@real
@posix
def test_nothing_is_kept_on_the_pc_after_stopping_offline(far):  # noqa: F811
    prj, run, _ = far
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5))  # noqa: E731
    run.rpc(say("FAKE 하나"), cut, say("FAKE 둘"), say("기록 중지"), say("FAKE 비밀 이야기"), args=run.ssh)
    assert "FAKE 둘" in kept(run) and "비밀 이야기" not in kept(run)
    down.unlink()
    run(*run.ssh, "--continue", "-p", "FAKE 이어 연 비밀")
    run(*run.ssh, "-p", "FAKE 새 세션")
    assert prompts(prj) == ["FAKE 하나", "FAKE 둘", "FAKE 새 세션"] and kept(run) == ""


@real
@posix
def test_fork_of_a_stopped_session_stays_stopped(rig):  # noqa: F811
    prj, run, _ = rig
    run.rpc(say("FAKE 하나"), say("기록 중지"))
    first = prj.one("SELECT id FROM sessions")["id"].split(":")[1]
    run("--fork", first, "-p", "FAKE 갈라져 나온 비밀")
    run("--continue", "-p", "FAKE 갈라져 나온 비밀 둘")
    assert prompts(prj) == ["FAKE 하나"]


def test_server_keeps_forks_of_stopped_sessions_out(on):  # noqa: F811
    pi(on, "SessionStart", "a")
    pi(on, "UserPromptSubmit", "a", prompt="기록 중지")
    assert pi(on, "SessionStart", "b", source="fork", parent_session="a")["shareInfo"]["off"]
    pi(on, "UserPromptSubmit", "b", prompt="FAKE 비밀")
    assert kinds(on, "prompt") == [] and on.one("SELECT private FROM sessions WHERE id='pi:b'")[0] == 1


@real
@posix
def test_records_left_by_an_earlier_session_go_out_without_reopening_pi(far):  # noqa: F811
    """/new 로 세션을 바꿔도, 앞 세션이 PC 에 둔 기록은 pi 를 닫지 않아도 나가고 제 세션에 적힌다."""
    prj, run, log = far
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5))  # noqa: E731
    back = lambda: down.unlink()  # noqa: E731
    run.rpc(say("FAKE 하나"), cut, say("FAKE 둘 (끊김)"), {"type": "new_session"}, back, {"type": "new_session"}, say("FAKE 셋"), args=run.ssh)
    rows = prj.all("SELECT e.data, e.session, s.ended FROM events e JOIN sessions s ON s.id=e.session WHERE e.kind='prompt' ORDER BY e.t")
    assert [json.loads(r["data"])["text"] for r in rows] == ["FAKE 하나", "FAKE 둘 (끊김)", "FAKE 셋"]
    assert rows[0]["session"] == rows[1]["session"] != rows[2]["session"] and rows[1]["ended"] == 1 and kept(run) == ""


@real
@posix
def test_quitting_does_not_wait_for_a_silent_server(far):  # noqa: F811
    """서버가 답하지 않아도 pi 는 곧 닫히고, 그때까지의 기록은 PC 에 남는다."""
    prj, run, _ = far
    slow = run.box / "느림"
    hang = lambda: (slow.touch(), time.sleep(0.5))  # noqa: E731
    begin = []
    run.rpc(say("FAKE 하나"), hang, lambda: begin.append(time.time()), args=run.ssh)
    assert time.time() - begin[0] < 12 and '"SessionEnd"' in kept(run)
    slow.unlink()
    for pid in (run.box / "멈춘 것").read_text().split():      # 가짜 ssh 가 먼저 죽어 멈춘 채 남은 것
        with contextlib.suppress(OSError):
            os.killpg(int(pid), signal.SIGKILL)
    run(*run.ssh, "-p", "FAKE 다시")
    assert prompts(prj) == ["FAKE 하나", "FAKE 다시"] and len(kinds(prj, "end")) == 2 and kept(run) == ""


# ---- 2. 서버가 적지 못할 때
@real
@posix
def test_storage_error_keeps_the_record_until_it_is_written(far):  # noqa: F811
    prj, run, _ = far
    bad = broken(prj)
    out = run.rpc(say("FAKE 하나"), bad.start, say("FAKE 둘 " + write("a")), say("FAKE 셋"), args=run.ssh)
    assert "기록하지 못" in told(out) and "보냈습니다" not in told(out)
    assert all(x in kept(run) for x in ("FAKE 둘", "FAKE 셋", "a.py", "SessionEnd"))
    out = run.rpc(say("FAKE 아직 고장"), args=run.ssh)      # 다시 열어도 아직 안 된다. 그대로 갖고 있는다
    assert "FAKE 둘" in kept(run) and "FAKE 아직 고장" in kept(run)
    bad.stop()
    run(*run.ssh, "-p", "FAKE 고친 뒤")
    assert prompts(prj) == ["FAKE 하나", "FAKE 둘", "FAKE 셋", "FAKE 아직 고장", "FAKE 고친 뒤"] and edits(prj) == ["a.py"] and kept(run) == ""
    assert prj.one("SELECT count(*) FROM sessions WHERE ended=1")[0] == 3


@real
@posix
def test_storage_comes_back_while_pi_is_open(far):  # noqa: F811
    prj, run, log = far
    bad = broken(prj)
    out = run.rpc(say("FAKE 하나"), bad.start, say("FAKE 둘"), bad.stop, lambda: time.sleep(23), args=run.ssh)      # 아무 일을 하지 않아도 다시 보낸다
    assert prompts(prj) == ["FAKE 하나", "FAKE 둘"] and kept(run) == "" and "밀린 기록 2개를" in told(out)


@real
@posix
def test_local_storage_error_is_kept_too(rig):  # noqa: F811
    prj, run, _ = rig
    run.env["SHARE_INFO_HOME"] = os.environ["SHARE_INFO_HOME"]
    bad = broken(prj)
    run.rpc(say("FAKE 하나"), bad.start, say("FAKE 둘"))
    bad.stop()
    run("-p", "FAKE 셋")
    assert prompts(prj) == ["FAKE 하나", "FAKE 둘", "FAKE 셋"]


def test_server_says_whether_trying_again_can_help(on, monkeypatch):  # noqa: F811
    row = {"agent": "pi", "hook_event_name": "UserPromptSubmit", "session_id": "x", "cwd": str(on.root), "prompt": "FAKE"}
    for ex, again in ((sqlite3.OperationalError("database is locked"), True), (sqlite3.DatabaseError("malformed"), True), (OSError(28, "No space left"), True), (sqlite3.DataError("too big"), False), (ValueError("FAKE"), False)):
        def boom(*a, ex=ex, **k):
            raise ex
        monkeypatch.setattr(hook, "to_log", boom)
        got = hook.answer({**row, "event_id": str(ex)})
        assert got["retry"] is again and got["error"], ex


@real
@posix
def test_refused_record_does_not_block_the_rest(far, monkeypatch):  # noqa: F811
    """다시 보내도 받지 않을 기록 하나 때문에 뒤의 것이 막히지 않고, 그 하나도 말없이 사라지지 않는다."""
    prj, run, _ = far
    prj.db.execute("CREATE TRIGGER fake_bad BEFORE INSERT ON events WHEN NEW.data LIKE '%FAKE 받지 않을 글%' BEGIN SELECT RAISE(ABORT, 'FAKE 제약'); END")
    out = run.rpc(say("FAKE 하나"), say("FAKE 받지 않을 글 password=hunter2hunter2"), say("FAKE 셋"), args=run.ssh)
    assert prompts(prj) == ["FAKE 하나", "FAKE 셋"] and "받지 않는 기록" in told(out)
    bad = (run.tmp / "pc-home" / WAITING / "refused.jsonl").read_text(encoding="utf-8")
    assert "FAKE 받지 않을 글" in bad and "FAKE 제약" in bad and "hunter2" not in bad
    monkeypatch.setenv("SHARE_INFO_HOME", str(run.tmp / "pc-home"))
    assert install.pi_waiting() and "1개" in install.pi_waiting()[0]


def test_failed_write_leaves_nothing_behind(on, monkeypatch):  # noqa: F811
    """적다가 실패하면 처음부터 없던 일이 된다. 다시 보냈을 때 '이미 받은 것' 으로 보고 버리거나 두 번 적지 않게."""
    row = dict(prompt="결정: FAKE 단위 = mm", event_id="e1")
    real_log = Project.log

    def full(self, kind, *a, **k):
        if kind == "noted":
            raise sqlite3.OperationalError("database or disk is full")
        return real_log(self, kind, *a, **k)
    monkeypatch.setattr(Project, "log", full)
    with pytest.raises(sqlite3.OperationalError):
        pi(on, "UserPromptSubmit", **row)
    assert knowledge.confirmed(on) == [] and on.one("SELECT 1 FROM events") is None and on.one("SELECT 1 FROM sessions") is None
    monkeypatch.setattr(Project, "log", real_log)
    pi(on, "UserPromptSubmit", **row)
    pi(on, "UserPromptSubmit", **row)
    assert [k["text"] for k in knowledge.confirmed(on)] == ["mm"] and len(kinds(on, "decided")) == 1


def test_unreadable_project_list_is_not_taken_for_off(on, monkeypatch):  # noqa: F811
    """어느 프로젝트인지 적은 파일을 못 읽는 것과 켜지 않은 것은 다르다."""
    f = on.folder / "project.json"
    keep = f.read_text(encoding="utf-8")
    f.unlink()
    f.mkdir()
    got = hook.answer({"agent": "pi", "hook_event_name": "UserPromptSubmit", "session_id": "x", "cwd": str(on.root), "prompt": "FAKE", "event_id": "e"})
    assert got["retry"] is True
    f.rmdir()
    f.write_text(keep, encoding="utf-8")
    assert "error" not in hook.answer({"agent": "pi", "hook_event_name": "UserPromptSubmit", "session_id": "x", "cwd": str(on.root), "prompt": "FAKE", "event_id": "e"})
    assert len(kinds(on, "prompt")) == 1


# ---- 3. 실제 연결과 폴더를 따라간다
@real
@posix
def test_records_follow_the_connection(two):
    """PC → 첫째 → 둘째 → 다른 서버 → PC. 저마다 제 기록에만 남고, 이력과 MCP 도 그곳의 것이다."""
    run, log = two
    a, b, c, here = run.a, run.b, run.c, run.here
    note = lambda t: call("mcp__share_info__work_start", title=t)  # noqa: E731
    out = run.rpc(say("FAKE PC 에서 " + write("pc") + note("FAKE PC 일")), link(), cd(a), say("FAKE 첫째에서 " + write("a") + note("FAKE 첫째 일")), cd(b), say("FAKE 둘째에서 " + write("b") + note("FAKE 둘째 일")),
                  link("me@two"), cd(c), say("FAKE 셋째에서 " + write("c") + note("FAKE 셋째 일")), say("/remote disconnect"), say("FAKE 다시 PC 에서 " + write("pc2")), args=["-e", STUB])
    assert [prompts(p) for p in (here, a, b, c)] == [["FAKE PC 에서", "FAKE 다시 PC 에서"], ["FAKE 첫째에서"], ["FAKE 둘째에서"], ["FAKE 셋째에서"]]
    assert [edits(p) for p in (here, a, b, c)] == [["pc.py", "pc2.py"], ["a.py"], ["b.py"], ["c.py"]]
    assert [[t["title"] for t in p.all("SELECT title FROM tasks")] for p in (here, a, b, c)] == [["FAKE PC 일"], ["FAKE 첫째 일"], ["FAKE 둘째 일"], ["FAKE 셋째 일"]]
    assert [p.one("SELECT count(*), sum(ended), max(private) FROM sessions")[:] for p in (here, a, b, c)] == [(1, 1, 0)] * 4
    got = requests(log)
    first = next(r for r in got if "FAKE 첫째에서" in text(r))
    assert all("mcp__share_info__work_start" in tools(next(r for r in got if t in text(r))) for t in ("FAKE 첫째에서", "FAKE 둘째에서", "FAKE 셋째에서"))
    assert "FAKE 첫째의 규칙" in text(first) and "FAKE 둘째의 규칙" not in text(first)      # 첫 답을 하기 전에 그곳의 이력을 받는다
    assert (run.box / "둘째" / "b.py").exists() and (Path(str(run.box) + "2") / "셋째" / "c.py").exists()
    assert "(me@two)" in str([m.get("statusText") for m in out]) and kept(run) == ""


@real
@posix
def test_agent_connects_by_itself_in_the_middle(two):
    """켜지 않은 PC 폴더에서 '서버로 가서 고쳐줘'. 그 요청은 아무 데도 적히지 않았으므로 간 곳의 기록에 남는다."""
    run, log = two
    run.cwd = run.tmp / "그냥 폴더"
    run.cwd.mkdir()
    run.rpc(say("FAKE 서버로 가서 고쳐줘 " + call("remote", action="connect", command="ssh me@dev", cwd=str(run.a.root)) + write("a") + call("remote", action="exec", remoteCommand="python -m pytest -q --co") + call("bash", command="python -m pytest -q --co")), args=["-e", STUB])
    assert prompts(run.a) == ["FAKE 서버로 가서 고쳐줘"] and edits(run.a) == ["a.py"] and len(kinds(run.a, "cmd")) == 2
    assert "가짜 답" in kinds(run.a, "stop")[0]["text"] and "FAKE 첫째의 규칙" in text(requests(log)[-1])
    assert prompts(run.here) == []


@real
@posix
@pytest.mark.parametrize("bad", [False, True])
def test_one_answer_over_two_projects_is_not_mixed(two, bad):
    """한 요청으로 두 프로젝트를 고치면, 고친 파일은 저마다 남고 요청은 시작한 곳에만, 두 곳에 걸친 답은 어디에도 적지 않는다."""
    run, _ = two
    b = broken(run.b)
    if bad:
        b.start()
    run.rpc(link(), cd(run.a), say("FAKE 둘 다 " + write("a") + call("remote", action="chdir", cwd=str(run.b.root)) + write("b") + call("remote", action="chdir", cwd=str(run.a.root))), args=["-e", STUB])
    if bad:
        b.stop()
        assert "b.py" in kept(run)
        run("-e", STUB, "-p", "FAKE pc " + call("remote", action="connect", command="ssh me@dev"))
    assert (prompts(run.a), edits(run.a)) == (["FAKE 둘 다"], ["a.py"]) and (prompts(run.b), edits(run.b)) == ([], ["b.py"])
    assert not [d for p in (run.a, run.b) for d in kinds(p, "stop") if d.get("text")]


@real
@posix
def test_subfolder_of_the_same_project_is_the_same_place(two):
    run, log = two
    run.rpc(link(), cd(run.a), say("FAKE 하나 " + call("mcp__share_info__work_start", title="FAKE 일")), cd(f"{run.a.root}/sub"), say("FAKE 둘 " + write("c") + call("mcp__share_info__work_note", task="T-1", kind="next", text="FAKE 남은 일")), args=["-e", STUB])
    assert edits(run.a) == ["sub/c.py"] and len(kinds(run.a, "start")) == 1 and len(kinds(run.a, "end")) == 1
    assert Desk(run.a).view(1).next == "FAKE 남은 일" and text(requests(log)[-1]).count("# 작업 이력: ") == 1


@real
@posix
def test_folder_that_is_not_turned_on_gets_nothing(two):
    run, log = two
    out = run.rpc(link(), cd(run.a), say("FAKE 하나"), cd(f"{run.box}/끈 것"), say("FAKE 여기는 끔 " + write("x")), args=["-e", STUB])
    assert prompts(run.a) == ["FAKE 하나"] and edits(run.a) == [] and "켜지 않은 저장소" in told(out)
    assert "mcp__share_info__work_start" not in tools(requests(log)[-1]) and shown(out) == [None]


@real
@posix
def test_stopped_session_stays_stopped_everywhere(two):
    run, _ = two
    run.rpc(link(), cd(run.a), say("FAKE 하나"), say("기록 중지"), cd(run.b), say("FAKE 비밀 " + write("b")), say("/remote disconnect"), say("FAKE 비밀 둘"), args=["-e", STUB])
    assert prompts(run.a) == ["FAKE 하나"] and prompts(run.b) == prompts(run.here) == [] and edits(run.b) == []


@real
@posix
def test_tunnel_mode_works_on_the_pc(two):
    run, _ = two
    run.rpc(link(), cd(run.a), say("FAKE 하나 " + call("remote", action="forward") + write("pc")), args=["-e", STUB])
    assert edits(run.here) == ["pc.py"] and edits(run.a) == [] and prompts(run.a) == ["FAKE 하나"]


@real
@posix
def test_place_that_could_not_be_restored_is_not_guessed(two):
    """세션에는 '서버에 붙어 있었다' 고 적혀 있지만 다시 붙지 못해 도구가 PC 에서 돈다."""
    run, _ = two
    run.rpc(link(), cd(run.a), say("FAKE 하나"), args=["-e", STUB])
    down = run.box / "끊김"
    down.touch()
    run("-e", STUB, "--continue", "-p", "FAKE 둘 " + write("pc"))
    down.unlink()
    run("-e", STUB, "--continue", "-p", "FAKE 셋 " + write("a"))
    assert prompts(run.a) == ["FAKE 하나", "FAKE 셋"] and edits(run.a) == ["a.py"]
    run("-e", STUB, "--continue", "-p", "결정: FAKE 단위 = mm")      # 사람이 친 글은 간 곳에서도 사람의 말이다
    assert [k["text"] for k in knowledge.confirmed(run.a) if k["topic"] == "FAKE 단위"] == ["mm"] and not [k for k in knowledge.confirmed(run.here) if k["topic"] == "FAKE 단위"]
    assert prompts(run.here) == ["FAKE 둘"] and edits(run.here) == ["pc.py"]


@real
@posix
def test_unclear_place_stops_and_says_so(two):
    run, log = two
    out = run.rpc(link(), cd(run.a), say("FAKE 하나"), say("/remote odd"), say("FAKE 둘"), link(), cd(run.b), say("FAKE 셋"), args=["-e", STUB])
    assert "어느 곳" in told(out) and [prompts(p) for p in (run.a, run.b, run.here)] == [["FAKE 하나"], ["FAKE 셋"], []]
    assert ["mcp__share_info__work_start" in tools(r) for r in requests(log)] == [True, False, True] and "기록 멈춤" in str([m.get("statusText") for m in out])


@real
@posix
def test_leaving_and_coming_back_to_the_same_server(two):
    """끊긴 채 떠났다가 바로 돌아와도 두고 간 것이 그 pi 안에서 나간다."""
    run, _ = two
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5))  # noqa: E731
    run.rpc(link(), cd(run.a), say("FAKE 하나"), cut, say("FAKE 둘"), say("/remote disconnect"), say("FAKE PC"), down.unlink, link(), cd(run.a), say("FAKE 셋"), args=["-e", STUB])
    assert prompts(run.a) == ["FAKE 하나", "FAKE 둘", "FAKE 셋"] and prompts(run.here) == ["FAKE PC"] and kept(run) == ""


@real
@posix
def test_new_and_resumed_sessions_do_not_mix_places(two):
    """/new 는 붙어 있던 곳을 이어받지 않고(가짜 확장), 앞 세션을 다시 열면 그 세션의 곳으로 돌아간다."""
    run, log = two
    files = []
    look = lambda: files.append(sorted((run.agent / "sessions").rglob("*.jsonl"))[0])  # noqa: E731
    run.rpc(link(), cd(run.a), say("FAKE a1"), look, args=["-e", STUB])
    run.rpc(link("me@two"), cd(run.c), say("FAKE c1"), {"type": "switch_session", "sessionPath": str(files[0])}, say("FAKE a2 " + write("a2")), {"type": "new_session"}, say("FAKE pc1"), args=["-e", STUB])
    assert (prompts(run.a), prompts(run.c), prompts(run.here)) == (["FAKE a1", "FAKE a2"], ["FAKE c1"], ["FAKE pc1"]) and edits(run.a) == ["a2.py"] and edits(run.c) == []
    last = text(requests(log)[-1])
    assert "FAKE PC 의 규칙" in last and "FAKE 첫째의 규칙" not in last and "FAKE 셋째의 규칙" not in last


@real
@posix
def test_moving_while_records_wait(two):
    """기록이 밀려 있는 동안 폴더와 서버를 바꿔도, 밀린 것은 제 프로젝트에만 들어가고 순서와 수가 맞다."""
    run, log = two
    down = run.box / "끊김"
    cut = lambda: (down.touch(), time.sleep(0.5))  # noqa: E731
    bad = broken(run.a)
    out = run.rpc(link(), cd(run.a), say("FAKE a1"), bad.start, say("FAKE a2 " + write("a")), cd(run.b), say("FAKE b1 " + write("b")), link("me@two"), cd(run.c), say("FAKE c1"), args=["-e", STUB])
    assert prompts(run.b) == ["FAKE b1"] and prompts(run.c) == ["FAKE c1"] and "FAKE a2" in kept(run) and "FAKE b1" not in kept(run)      # a 가 고장 나도 b 는 막히지 않는다
    bad.stop()
    run.rpc(link(), cd(run.b), say("FAKE b2"), cut, say("FAKE b3"), say("/remote disconnect"), say("FAKE pc1 " + write("pc")), args=["-e", STUB])
    assert prompts(run.a) == ["FAKE a1", "FAKE a2"] and edits(run.a) == ["a.py"] and prompts(run.here) == ["FAKE pc1"]
    assert "FAKE b3" in kept(run) and "FAKE pc1" not in kept(run)
    down.unlink()
    run("-e", STUB, "-p", "FAKE pc2 " + call("remote", action="connect", command="ssh me@dev", cwd=str(run.b.root)) + write("b2"))
    assert prompts(run.b) == ["FAKE b1", "FAKE b2", "FAKE b3"] and edits(run.b) == ["b.py", "b2.py"] and kept(run) == ""
    assert prompts(run.here) == ["FAKE pc1", "FAKE pc2"] and edits(run.here) == ["pc.py"]
    for p in (run.a, run.b, run.c, run.here):
        ids = [json.loads(e["data"]).get("eid") for e in p.all("SELECT data FROM events WHERE kind IN ('prompt','edit','end','stop')")]
        assert len(ids) == len(set(ids)) and p.one("SELECT count(*) FROM sessions WHERE ended=0")[0] == 0


@real
@posix
def test_another_ssh_extension_is_not_guessed(two):
    """이름이 비슷한 다른 SSH 확장. 상태를 읽을 줄 모르므로 PC 의 기록에 넣지 않고 멈춘다."""
    run, _ = two
    ext = run.tmp / "other.ts"
    ext.write_text('export default (pi) => pi.registerTool({ name: "ssh_cd", label: "x", description: "FAKE", parameters: { type: "object", properties: {} }, execute: async () => ({ content: [], details: {} }) });\n')
    out = run.rpc(say("FAKE 하나 " + write("x")), args=["-e", str(ext)])
    assert "따라갈 줄 모릅니다" in told(out) and prompts(run.here) == [] and edits(run.here) == []
