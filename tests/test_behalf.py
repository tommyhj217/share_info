"""사람을 대신해 정리하고 하기: 나누기 → 승인 → 차례로 맡기기 → 내가 정할 것만 보기. 되돌리기와 백업."""
import json
import sqlite3
import sys
import zipfile

import pytest
from conftest import git, make_repo
from test_flow import Client, agent, claude, edit

from share_info import backup, brief, checks, cli, hook, knowledge, runner, today
from share_info.store import SCHEMA_VERSION, Project, Refused, Space, ago
from share_info.work import Desk

OK = f'"{sys.executable}" -c "print(\'3 passed\')"'
QUIET = {"say": lambda s: None}


def has(name):
    """그 파일이 있으면 통과하는 확인."""
    return f'"{sys.executable}" -c "import os,sys; ok=os.path.exists(\'{name}\'); print(\'1 passed\' if ok else \'1 failed\'); sys.exit(not ok)"'


def item(title, check="tests", **kw):
    return {"title": title, "goal": "FAKE 목표", "done_when": [{"text": "시험 통과", "check": check}], **kw}


def answers(*a):
    it = iter(a)
    return lambda q: next(it)


@pytest.fixture
def ready(prj):
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid"), ("commit.gpgsign", "false")):
        git(prj.root, "config", k, v)
    return prj


# ---- 나누고 승인하기
def test_agent_plans_and_a_person_approves(prj):
    checks.propose(prj, "tests", OK, "person")
    c = Client(prj)
    text = c.call("work_plan", tasks=[item("읽기", source="회의에서 정함", priority=1, area=["src"]), item("쓰기", after=["#1"]), item("새 확인", done_when=[{"check": "lint", "command": "FAKE-lint"}])])
    assert "[승인 전] T-1 읽기" in text and "share-info review" in text
    assert "승인하지 않은" in c.call("work_start", bad=True, task="T-1") and "승인하지 않은" in c.call("work_note", bad=True, task="T-1", kind="done", text="")
    assert Desk(prj).suggest(Desk(prj).views()) is None and Desk(prj).ready(Desk(prj).views()) == []
    said = []
    assert "정한 것 3개, 나중으로 둔 것 1개" in today.review(prj, answers("예", "예", "아니오", ""), said.append)
    assert "회의에서 정함" in said[0] and "T-1 다음" in said[1] and "FAKE-lint" in said[3]
    assert [Desk(prj).view(i).state for i in (1, 2, 3)] == ["할 일", "할 일", "그만둠"]
    assert prj.one("SELECT state FROM checks WHERE name='lint'")[0] == "proposed"      # 일을 승인해도 명령은 따로 허락한다
    full = c.call("work_start", task="T-1")
    assert "나온 곳: 회의에서 정함" in full and "고칠 범위: src" in full
    assert "사람이 승인함" in brief.history(prj, 1)


@pytest.mark.parametrize("tasks,word", [
    ([item("a"), item("b", after=["#2"])], "앞에 적은 일"), ([item("a"), item("a")], "같은 제목"), ([item("a"), item("b", after=["T-9"])], "T-9"),
    ([item("a"), item("b", area=["../x"])], "area"), ([item("a"), item("b", priority=5)], "priority"), ([item("a"), item("b", done_when=[])], "완료 기준"), ([], "1개에서 20개")])
def test_a_bad_plan_makes_nothing(prj, tasks, word):
    checks.propose(prj, "tests", OK, "person")
    assert word in Client(prj).call("work_plan", bad=True, tasks=tasks)
    assert prj.one("SELECT count(*) FROM tasks")[0] == 0


def test_priority_comes_first(prj):
    d = Desk(prj)
    for t, p in (("나중", 3), ("보통", 2), ("먼저", 1)):
        d.create(t, by="person", priority=p)
    assert Desk(prj).suggest(Desk(prj).views()).title == "먼저"


def test_dropped_predecessor_does_not_block_forever(prj):
    a = Desk(prj).create("앞", by="person")
    b = Desk(prj).create("뒤", by="person", after=[a])
    Desk(prj).drop(a)
    v = Desk(prj).view(b)
    assert v.waits == [] and "그만둬서" in v.why[0]


def test_editing_outside_the_agreed_area_needs_a_person(prj):
    checks.propose(prj, "tests", OK, "person")
    tid = Desk(prj).create("범위", criteria=[{"check": "tests"}], by="person", area=["src", "tests/*.py"])
    claude(prj, "SessionStart")
    Desk(prj).claim(tid, "h", "claude-code")
    Desk(prj).link("claude-code:c1", tid)
    for f in ("src/a.py", "tests/test_b.py"):
        edit(prj, f)
    assert Desk(prj).view(tid).cautions == []
    edit(prj, "other/c.py")
    Desk(prj).note(tid, "done", "")
    Desk(prj).verify(tid)
    v = Desk(prj).view(tid)
    assert v.state == "사람 확인 필요" and "밖의 파일 1개를 고침: other/c.py" in v.cautions[0]


def test_plan_command_gives_the_wish_to_the_agent(prj, tmp_path, monkeypatch):
    checks.propose(prj, "tests", OK, "person")
    body = ("assert 'FAKE 큰 요구' not in ' '.join(sys.argv) and os.environ['SHARE_INFO_PLAN'].startswith('FAKE 큰 요구')\n"
            f"sys.path.insert(0, {str(cli.Path(cli.__file__).parents[1])!r})\nfrom share_info.store import Project\nfrom share_info.work import Desk\n"
            "Desk(Project.open()).plan([{'title': '나눈 일', 'done_when': [{'check': 'tests'}]}])")
    agent(tmp_path, monkeypatch, body)
    out = runner.plan(prj, "FAKE 큰 요구 & \"따옴표\"", "claude", 1)
    assert "제안한 일 1개" in out and "주의" not in out and Desk(prj).view(1).state == "승인 전"
    got = hook.run({"session_id": "z", "cwd": str(prj.root), "hook_event_name": "SessionStart"}, {"SHARE_INFO_PLAN": "FAKE 큰 요구"})
    assert "## 나눌 요구 [사람]\nFAKE 큰 요구" in got["hookSpecificOutput"]["additionalContext"]
    agent(tmp_path, monkeypatch, "open('app.py','a').write('#')")
    out = runner.plan(prj, "x", "claude", 1)
    assert "제안한 일 0개" in out and "코드가 바뀌었습니다" in out


# ---- 차례로 맡기기
MAKE = "t = os.environ['SHARE_INFO_TASK']; pathlib.Path({'T-1': 'a.txt', 'T-2': 'b.txt', 'T-3': 'c.txt'}[t]).write_text('x')"


def two_jobs(prj):
    for n in "ab":
        checks.propose(prj, n, has(f"{n}.txt"), "person")
        Desk(prj).create(f"{n} 만들기", criteria=[{"check": n}], by="person", after=[1] if n == "b" else [])


def test_queue_does_every_approved_job_in_order(ready, tmp_path, monkeypatch):
    two_jobs(ready)
    Desk(ready).create("사람이 볼 일", criteria=[{"text": "보기 좋다"}], by="person")          # 확인 명령이 없으면 맡기지 않는다
    agent(tmp_path, monkeypatch, MAKE)
    out = runner.queue(ready, "claude", 2, 1, commit=True, **QUIET)
    assert "맡길 수 있는 일이 더 없습니다" in out and "T-1: 완료" in out and "T-2: 완료" in out and "T-3" not in out
    assert git(ready.root, "log", "--format=%s").splitlines()[:2] == ["T-2 b 만들기", "T-1 a 만들기"]
    assert "커밋함" in brief.history(ready, 1)


def test_queue_stops_when_changes_are_left(ready, tmp_path, monkeypatch):
    two_jobs(ready)
    agent(tmp_path, monkeypatch, MAKE)
    out = runner.queue(ready, "claude", 2, 1, **QUIET)                     # --commit 을 켜지 않으면 커밋하지 않는다
    assert "커밋되지 않고 남았습니다" in out and "T-1: 커밋 전" in out and Desk(ready).view(2).state == "할 일"
    with pytest.raises(Refused, match="커밋하지 않은 변경"):
        runner.queue(ready, "claude", commit=True, **QUIET)


def test_queue_hands_a_persons_turn_over_and_goes_on(ready, tmp_path, monkeypatch):
    for n in "ab":
        checks.propose(ready, n, has(f"{n}.txt"), "person")
    Desk(ready).create("막히는 일", criteria=[{"check": "a"}], by="person")
    Desk(ready).create("되는 일", criteria=[{"check": "b"}], by="person")
    body = (f"sys.path.insert(0, {str(cli.Path(cli.__file__).parents[1])!r})\nfrom share_info.store import Project\nfrom share_info.work import Desk\n"
            "if os.environ['SHARE_INFO_TASK'] == 'T-1': Desk(Project.open()).note(1, 'blocked', 'FAKE 권한 없음')\nelse: pathlib.Path('b.txt').write_text('x')")
    agent(tmp_path, monkeypatch, body)
    out = runner.queue(ready, "claude", 2, 1, commit=True, **QUIET)
    assert "T-1: 막힘" in out and "T-2: 완료" in out


def test_touched_tests_are_not_committed_for_you(ready, tmp_path, monkeypatch):
    two_jobs(ready)
    agent(tmp_path, monkeypatch, "pathlib.Path('a.txt').write_text('x'); pathlib.Path('tests/test_app.py').write_text('')")
    head = ready.head()
    out = runner.queue(ready, "claude", 1, 1, commit=True, **QUIET)
    assert "T-1: 커밋 전" in out and ready.head() == head


def test_work_all_is_a_persons_command(prj, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    monkeypatch.setenv("SHARE_INFO_PLAN", "x")
    for args in (["work", "--all", "--with", "claude"], ["review"], ["undo", "N-1"], ["plan", "x", "--with", "claude"], ["backup", "-o", "x"], ["restore", "x"]):
        assert cli.main(args) == 1 and "사람이 터미널에서" in capsys.readouterr().err


# ---- 내가 정할 것
def test_today_gathers_only_what_i_must_decide(tmp_path):
    a, b = Project.register(make_repo(tmp_path / "가")), Project.register(make_repo(tmp_path / "나"))
    assert "내가 정할 것은 없습니다" in today.today()
    checks.propose(a, "tests", OK, "person")
    Desk(a).create("맡길 일", criteria=[{"check": "tests"}], by="person")
    Desk(a).create("확인 없는 일", by="person")
    tid = Desk(a).create("막힌 일", by="person")
    Desk(a).claim(tid, "h", "copilot-cli")
    Desk(a).note(tid, "blocked", "FAKE 권한 없음")
    knowledge.add(b, "FAKE", by="agent", topic="t")
    checks.propose(b, "lint", "FAKE-lint", "agent")
    fin = Desk(b).create("끝난 일", by="person")
    Desk(b).person_done(fin)
    out = today.today()
    assert out.startswith("내가 정할 것 3개") and "[막힘] T-3 막힌 일" in out and "FAKE-lint" in out and "[지식 제안] 1개" in out
    assert "맡길 수 있음 1개: T-1 맡길 일" in out and "확인 명령을 정하면 맡길 수 있음 1개: T-2" in out and "하루 동안 끝남 1개: T-1 끝난 일" in out
    b.db.execute("UPDATE tasks SET closed=?", (ago(days=2),))
    assert "끝난 일" not in today.today()


def test_review_replaces_knowledge_only_after_showing_the_old_one(prj):
    knowledge.add(prj, "단위는 mm", by="person", topic="단위")
    knowledge.add(prj, "단위는 inch", by="agent", topic="단위")
    said = []
    today.review(prj, answers("아니오"), said.append)
    assert "K-1 를 대신합니다: 단위는 mm" in said[0] and "단위는 mm" in brief.session(prj)
    assert today.review(prj, answers()) == "정할 것이 없습니다."


def test_review_sends_unfinished_work_back(prj):
    tid = Desk(prj).create("기준 없음", by="person")
    Desk(prj).claim(tid, "a", "claude-code")
    Desk(prj).note(tid, "done", "")
    today.review(prj, answers("아니오"), lambda s: None)
    v = Desk(prj).view(tid)
    assert v.state == "진행 중" and "완료가 아니라고" in v.next


# ---- 되돌리기
def test_undo_a_note_keeps_history_but_not_the_handover(prj):
    tid = Desk(prj).create("일", by="person")
    Desk(prj).claim(tid, "a", "claude-code")
    Desk(prj).note(tid, "decision", "FAKE 틀린 결정", tool="claude-code")
    Desk(prj).note(tid, "blocked", "FAKE 막힘", tool="claude-code")
    assert "N-1  Claude Code: T-1 에 정한 것 FAKE 틀린 결정" in today.changes(prj)
    today.undo(prj, "N-1")
    today.undo(prj, "n2")
    assert "틀린 결정" not in brief.full(Desk(prj), tid) and knowledge.find(prj, "틀린 결정") == []
    assert "FAKE 틀린 결정 (사람이 거둠)" in brief.history(prj, tid) and "(거둠)" in today.changes(prj)
    assert Desk(prj).view(tid).state == "진행 중"
    with pytest.raises(Refused, match="이미 거뒀"):
        today.undo(prj, "N-1")


def test_undo_an_old_claim_does_not_change_the_state(prj):
    tid = Desk(prj).create("일", by="person")
    Desk(prj).claim(tid, "a", "claude-code")
    Desk(prj).note(tid, "done", "")
    Desk(prj).note(tid, "blocked", "FAKE")
    today.undo(prj, "N-1")
    assert Desk(prj).view(tid).state == "막힘"
    Desk(prj).note(tid, "done", "")
    today.undo(prj, "N-3")
    assert Desk(prj).view(tid).state == "진행 중"


def test_undo_knowledge_brings_back_what_it_replaced(tmp_path):
    a, b = Project.register(make_repo(tmp_path / "a")), Project.register(make_repo(tmp_path / "b"))
    knowledge.add(a, "단위는 mm", by="person", topic="단위")
    knowledge.share(a, 1, ["b"])
    knowledge.add(a, "단위는 inch", by="agent", topic="단위")
    knowledge.decide(a, 2, "confirmed")
    assert knowledge.received(b) == []                                       # 물러난 글은 나눈 곳에서도 사라진다
    with pytest.raises(Refused, match="undo K-2"):
        today.undo(a, "K-1")
    assert "K-1 가 다시 확정됨" in today.undo(a, "K-2")
    assert [r["state"] for r in a.all("SELECT state FROM knowledge ORDER BY id")] == ["confirmed", "proposed"]


def test_undo_never_confirms_a_mere_proposal(prj):
    knowledge.add(prj, "FAKE", by="agent", topic="t")
    knowledge.decide(prj, 1, "retired")
    today.undo(prj, "K-1")
    assert prj.one("SELECT state FROM knowledge")[0] == "proposed"
    knowledge.decide(prj, 1, "confirmed")
    knowledge.decide(prj, 1, "retired")
    today.undo(prj, "K-1")
    assert prj.one("SELECT state FROM knowledge")[0] == "confirmed"


def test_undo_tasks_and_commands(prj):
    tid = Desk(prj).create("에이전트가 만든 일", criteria=[{"check": "tests", "command": OK}])
    today.undo(prj, f"T-{tid}")
    assert Desk(prj).view(tid).state == "그만둠"
    today.undo(prj, f"T-{tid}")
    assert Desk(prj).view(tid).state == "할 일"
    checks.decide(prj, "tests", True)
    today.undo(prj, "tests")
    with pytest.raises(Refused):
        checks.run(prj, "tests")
    mine = Desk(prj).create("내 일", by="person")
    for key, word in ((f"T-{mine}", "직접 만든"), ("없음", "찾지 못했"), ("N-99", "없거나")):
        with pytest.raises(Refused, match=word):
            today.undo(prj, key)


# ---- 백업과 형식 올리기
def test_backup_and_restore_on_another_computer(tmp_path, monkeypatch):
    a = Project.register(make_repo(tmp_path / "pc1" / "일감"))
    git(a.root, "remote", "add", "origin", "https://example.com/x/y")
    a = Project.open(a.root)
    Desk(a).create("옮길 일", by="person")
    knowledge.add(a, "FAKE 공통", by="person")
    knowledge.share(a, 1, ["*"])
    (tmp_path / "home" / ".env").write_text("AZURE_OPENAI_API_KEY=FAKE", encoding="utf-8")
    out = tmp_path / "b.zip"
    assert "프로젝트 1개" in backup.save(out)
    assert not any("env" in n for n in zipfile.ZipFile(out).namelist())
    with pytest.raises(Refused, match="이미 있습니다"):
        backup.save(out)
    Desk(a).create("백업 뒤의 일", by="person")
    assert "그대로 둔 것 2개" in backup.load(out) and Desk(a).view(2).title == "백업 뒤의 일"

    monkeypatch.setenv("SHARE_INFO_HOME", str(tmp_path / "home2"))
    assert "되살린 것 2개" in backup.load(out)
    other = make_repo(tmp_path / "pc2" / "일감")
    git(other, "remote", "add", "origin", "https://example.com/x/y")
    a.root.rename(tmp_path / "없어짐")
    b = Project.register(other)
    assert Desk(b).view(1).title == "옮길 일" and knowledge.confirmed(b)[0]["text"] == "FAKE 공통"
    assert "옮길 일" in today.today()


@pytest.mark.parametrize("name", ["../x/store.sqlite", "projects/../store.sqlite", "projects/a/evil.py", ".env"])
def test_restore_refuses_foreign_files(tmp_path, name):
    p = tmp_path / "x.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(name, "x")
    with pytest.raises(Refused, match="만든 백업이 아닙니다"):
        backup.load(p)


def test_restore_refuses_a_broken_store(tmp_path, home):
    p = tmp_path / "x.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("projects/a/store.sqlite", b"broken" * 100)
        z.writestr("projects/a/project.json", json.dumps({"name": "a"}))
    with pytest.raises(Refused, match="아무것도 바꾸지 않았습니다"):
        backup.load(p)
    assert not (home / "projects" / "a").exists()


def test_old_store_is_upgraded_with_its_history(tmp_path):
    s = Space(tmp_path / "old")
    s.add("tasks", title="예전 일", created="2026")
    s.db.close()
    db = sqlite3.connect(tmp_path / "old" / "store.sqlite")
    db.executescript("DROP VIEW live_notes; DROP TABLE undone; ALTER TABLE tasks DROP COLUMN draft; ALTER TABLE tasks DROP COLUMN priority; ALTER TABLE tasks DROP COLUMN area; PRAGMA user_version=1;")
    db.close()
    r = Space(tmp_path / "old").one("SELECT * FROM tasks")
    assert (r["title"], r["draft"], r["priority"], r["area"]) == ("예전 일", 0, 2, "")
    assert Space(tmp_path / "old").one("PRAGMA user_version")[0] == SCHEMA_VERSION


def test_verify_asks_what_changed(prj):
    checks.propose(prj, "tests", OK, "person")
    (prj.root / "README.md").write_text("FAKE", encoding="utf-8")
    git(prj.root, "add", ".")
    git(prj.root, "commit", "-qm", "r")
    c = Client(prj)
    text = c.call("work_start", title="일", done_when=[{"check": "tests"}])
    claude(prj, "PostToolUse", tool_name="mcp__share-info__work_start", tool_input={}, tool_response=[{"type": "text", "text": text}])
    (prj.root / "new.py").write_text("x", encoding="utf-8")
    edit(prj, "new.py")
    assert "무엇을 바꿨고" in c.call("work_verify", bad=True, task="T-1", summary=" ")
    out = c.call("work_verify", task="T-1", summary="FAKE new.py 를 더함. 화면은 확인 못 함")
    assert "문서는 고치지 않음" in out and "화면은 확인 못 함" in brief.full(Desk(prj), 1)
