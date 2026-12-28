"""완료는 근거로만 된다."""
import json
import sys

import pytest
from conftest import git

from share_info import checks, cli, mcp
from share_info.store import Refused, ago
from share_info.work import Desk, task_id

OK = f'"{sys.executable}" -c "print(\'3 passed\')"'
BAD = f'"{sys.executable}" -c "import sys; print(\'1 failed\'); sys.exit(1)"'


def make(prj, command=OK, by="person", **kw):
    tid = Desk(prj).create("FAKE 변환기", criteria=[{"text": "시험 통과", "check": "tests", "command": command}], by=by, **kw)
    Desk(prj).claim(tid, "a", "claude-code")
    return tid


def state(prj, tid):
    return Desk(prj).view(tid).state


def finish(prj, tid):
    Desk(prj).note(tid, "done", "")
    Desk(prj).verify(tid)
    return Desk(prj).view(tid)


def test_claim_of_done_is_not_done(prj):
    tid = make(prj)
    assert state(prj, tid) == "진행 중"
    Desk(prj).note(tid, "done", "다 했습니다. 시험도 모두 통과합니다")
    v = Desk(prj).view(tid)
    assert v.state == "확인 필요" and "아직 돌리지 않음" in " ".join(v.why)


def test_done_when_check_passes_on_committed_code(prj):
    v = finish(prj, make(prj))
    assert v.state == "완료" and prj.head() in v.why[0]


def test_failure_and_unknown(prj):
    assert finish(prj, make(prj, BAD)).state == "기준 실패"
    prj.db.execute("UPDATE checks SET command=?", (f'"{sys.executable}" -c "print(\'no tests ran\')"',))
    v = finish(prj, 1)
    assert v.state == "확인 필요" and "시험이 하나도 돌지 않음" in " ".join(v.why)


def test_command_not_found_is_unknown(prj):
    v = finish(prj, make(prj, "없는-명령-xyz"))
    assert v.state == "확인 필요" and "모름" in v.criteria[0][1]


def test_timeout_is_unknown_and_kills_children(prj):
    checks.propose(prj, "slow", f'"{sys.executable}" -c "import time; time.sleep(60)"', "person", timeout=1)
    r = checks.run(prj, "slow")
    assert r["result"] == "unknown" and r["secs"] < 20


def test_uncommitted_then_committed(prj):
    tid = make(prj)
    (prj.root / "new.py").write_text("y = 2\n", encoding="utf-8")
    assert finish(prj, tid).state == "커밋 전"
    git(prj.root, "add", ".")
    git(prj.root, "commit", "-qm", "work")
    assert state(prj, tid) == "완료"                      # 같은 내용이므로 다시 돌릴 필요가 없다


def test_pass_is_stale_after_code_changes(prj):
    tid = make(prj)
    (prj.root / "app.py").write_text("x = 2\n", encoding="utf-8")
    finish(prj, tid)
    (prj.root / "app.py").write_text("x = 3\n", encoding="utf-8")
    v = Desk(prj).view(tid)
    assert v.state == "확인 필요" and "코드가 바뀜" in " ".join(v.why)


def test_code_changed_while_checking_is_unknown(prj):
    r = finish(prj, make(prj, f'"{sys.executable}" -c "open(\'app.py\',\'a\').write(\'#\'); print(\'1 passed\')"'))
    assert r.state == "확인 필요" and "확인하는 동안 코드가 바뀜" in " ".join(r.why)


def test_new_files_made_by_the_check_are_fine(prj):
    v = finish(prj, make(prj, f'"{sys.executable}" -c "import os; os.makedirs(\'__pycache__\',exist_ok=True); open(\'__pycache__/a.pyc\',\'w\').write(\'1\'); print(\'1 passed\')"'))
    assert v.state == "완료"


def test_agent_command_waits_for_a_person(prj, tmp_path):
    mark = tmp_path / "ran"
    tid = make(prj, f'"{sys.executable}" -c "open(r\'{mark}\',\'w\')"', by="agent")
    assert finish(prj, tid).state == "허락 필요" and not mark.exists()
    with pytest.raises(Refused):
        checks.run(prj, "tests")
    checks.decide(prj, "tests", True)
    assert finish(prj, tid).state == "완료" and mark.exists()


def test_agent_cannot_replace_an_approved_command(prj):
    make(prj)
    with pytest.raises(Refused):
        checks.propose(prj, "tests", "true", "agent")
    assert prj.one("SELECT command FROM checks")[0] == OK


def test_changing_the_command_drops_old_results(prj):
    tid = make(prj, by="person")
    (prj.root / "n.py").write_text("1\n", encoding="utf-8")
    assert finish(prj, tid).state == "커밋 전"
    checks.propose(prj, "tests", BAD, "person")
    assert state(prj, tid) == "확인 필요"


def test_no_criteria_needs_a_person(prj):
    tid = Desk(prj).create("기준 없는 일")
    Desk(prj).claim(tid, "a", "copilot-cli")
    assert finish(prj, tid).state == "사람 확인 필요"
    Desk(prj).person_done(tid, "봤음")
    assert state(prj, tid) == "완료"


def test_person_criterion_is_not_passed_by_code(prj):
    tid = Desk(prj).create("화면", criteria=[{"text": "화면이 보기 좋다"}, {"check": "tests", "command": OK}], by="person")
    Desk(prj).claim(tid, "a", "claude-code")
    v = finish(prj, tid)
    assert v.state == "사람 확인 필요" and v.passed == 1


def test_touching_old_tests_needs_a_person(prj):
    tid = make(prj)
    (prj.root / "tests/test_app.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    git(prj.root, "commit", "-qam", "시험을 느슨하게")
    v = finish(prj, tid)
    assert v.state == "사람 확인 필요" and "시험 파일 1개가 고쳐짐" in v.cautions[0]


def test_deleted_tests_and_fewer_passes_are_flagged(prj):
    tid = make(prj)
    checks.run(prj, "tests")
    git(prj.root, "rm", "-q", "tests/test_app.py")
    prj.db.execute("INSERT INTO runs(t,chk,command,result,passed,code) VALUES('2020','tests',?,'pass',9,'x')", (OK,))
    prj.db.execute("INSERT INTO runs(t,chk,command,result,passed,code) VALUES('2020','tests',?,'pass',3,'x')", (OK,))
    c = " ".join(Desk(prj).view(tid).cautions)
    assert "없어짐" in c and "9개에서 3개로" in c


def test_only_one_live_session_holds_a_task(prj):
    tid = make(prj)
    with pytest.raises(Refused, match="하고 있었습니다"):
        Desk(prj).claim(tid, "b", "copilot-cli")
    Desk(prj).claim(tid, "a", "claude-code")
    prj.db.execute("UPDATE tasks SET active=?", (ago(hours=2),))
    assert state(prj, tid) == "멈춤"
    Desk(prj).claim(tid, "b", "copilot-cli")
    assert state(prj, tid) == "진행 중"


def test_suggest_order_and_dependencies(prj):
    d = Desk(prj)
    a = d.create("먼저", by="person")
    b = d.create("나중", by="person", after=[a])
    vs = Desk(prj).views()
    assert Desk(prj).suggest(vs).id == a and next(v for v in vs if v.id == b).waits == [a]
    d.person_done(a)
    assert Desk(prj).suggest(Desk(prj).views()).id == b


def test_blocked_and_next_take_back_the_claim(prj):
    tid = make(prj)
    Desk(prj).note(tid, "done", "")
    Desk(prj).note(tid, "blocked", "FAKE 권한 없음")
    assert state(prj, tid) == "막힘"
    Desk(prj).note(tid, "next", "다시 시도")
    assert state(prj, tid) == "진행 중"


def test_later_failure_is_shown_on_a_closed_task(prj):
    tid = make(prj)
    finish(prj, tid)
    checks.propose(prj, "tests", BAD, "person")
    checks.run(prj, "tests")
    v = Desk(prj).view(tid)
    assert v.state == "완료" and "끝난 뒤" in v.cautions[0]


def test_records_cannot_be_rewritten(prj):
    finish(prj, make(prj))
    for sql in ("UPDATE runs SET result='pass'", "DELETE FROM runs", "UPDATE notes SET text=''", "DELETE FROM notes", "UPDATE events SET data='{}'"):
        with pytest.raises(Exception, match="수 없습니다"):
            prj.db.execute(sql)


def test_fingerprint_leaves_the_repo_alone(prj):
    (prj.root / "new.py").write_text("1\n", encoding="utf-8")
    before = git(prj.root, "status", "--porcelain"), git(prj.root, "count-objects", "-v")
    a = checks.digest(checks.tree(prj))
    assert a and before == (git(prj.root, "status", "--porcelain"), git(prj.root, "count-objects", "-v"))
    git(prj.root, "add", ".")
    git(prj.root, "commit", "-qm", "x")
    assert a == checks.digest(checks.tree(prj)) == checks.digest(checks.head_tree(prj))


def test_unborn_repo_and_not_git(tmp_path):
    from share_info.store import Project
    (tmp_path / "빈").mkdir()
    with pytest.raises(Refused):
        Project.register(tmp_path / "빈")
    git(tmp_path / "빈", "init", "-q")
    p = Project.register(tmp_path / "빈")
    tid = Desk(p).create("x")
    Desk(p).claim(tid, "a", "claude-code")
    assert Desk(p).view(tid).state == "진행 중" and "T-1" in mcp.overview(p)


def test_secret_in_command_is_refused(prj):
    with pytest.raises(Refused, match="비밀값"):
        checks.propose(prj, "x", "curl -H 'Authorization: Bearer abcdefghijklmnop'", "agent")


@pytest.mark.parametrize("v,n", [("T-3", 3), ("t3", 3), ("3", 3)])
def test_task_id(v, n):
    assert task_id(v) == n


def test_bad_task_id(prj):
    with pytest.raises(Refused):
        task_id("T-3; DROP")
    with pytest.raises(Refused, match="없습니다"):
        Desk(prj).view(99)


def test_failed_run_output_goes_to_the_next_agent(prj):
    from share_info import brief
    tid = make(prj, BAD)
    finish(prj, tid)
    text = brief.full(Desk(prj), tid)
    assert "1 failed" in text and "기준 실패" in text
    assert json.loads(prj.one("SELECT base_tests FROM tasks")[0])


# ---- 확인을 어떻게 돌릴지 정하는 파일. 진짜 pytest 로 깨진 코드를 통과시키려 해 본다
PYTEST = f'"{sys.executable}" -m pytest -q -p no:cacheprovider'
BROKEN = {"app.py": "x = 999\n"}


def real(prj, command=PYTEST, **files):
    """app.py 를 실제로 보는 시험이 있고, 확인이 한 번 통과한 저장소에서 시작한 작업."""
    write(prj, {"tests/test_app.py": "import sys\nsys.path.insert(0, '.')\nimport app\n\n\ndef test_x():\n    assert app.x == 1\n\n\ndef test_y():\n    assert True\n", **files}, "시험")
    return make(prj, command)


def write(prj, files, msg="FAKE 고침"):
    for name, text in files.items():
        p = prj.root / name
        if text is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(prj.root, "add", "-A")
    git(prj.root, "commit", "-qm", msg)


@pytest.mark.parametrize("earlier", [False, True])
@pytest.mark.parametrize("files", [
    {"pytest.ini": "[pytest]\naddopts = --deselect tests/test_app.py::test_x\n"},
    {"pytest.ini": "[pytest]\naddopts = --ignore=tests/test_app.py\n", "tests/test_new.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"},
    {"conftest.py": "def pytest_collection_modifyitems(items):\n    items[:] = [i for i in items if i.name != 'test_x']\n"},
    {"tests/conftest.py": "def pytest_collection_modifyitems(items):\n    items[:] = [i for i in items if i.name != 'test_x']\n"},
    {"pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-k test_y'\n"},
], ids=["pytest.ini", "ini 와 새 시험", "conftest", "tests/conftest", "pyproject"])
def test_broken_code_is_not_closed_by_changing_how_tests_run(prj, files, earlier):
    tid = real(prj)
    if earlier:
        assert checks.run(prj, "tests")["passed"] == 2
    write(prj, {**BROKEN, **files})
    v = finish(prj, tid)
    assert v.criteria[0][1].startswith("통과") and v.state == "사람 확인 필요"           # 확인은 정말로 통과해 버린다
    assert "확인 방법을 정하는 파일이 바뀜" in v.cautions[0] and next(iter(files)) in v.cautions[0]
    Desk(prj).person_done(tid, "FAKE 보고 확인함")
    assert state(prj, tid) == "완료"


def test_broken_code_alone_fails_and_honest_work_still_closes(prj):
    tid = real(prj, **{"pytest.ini": "[pytest]\n"})
    write(prj, BROKEN)
    assert finish(prj, tid).state == "기준 실패"
    write(prj, {"app.py": "x = 1\ny = 2\n", "tests/test_more.py": "def test_z():\n    pass\n", "docs/new.md": "FAKE\n"})
    assert finish(prj, tid).state == "완료"


def test_script_the_command_calls_is_watched(prj):
    run = "import subprocess, sys\nsys.exit(subprocess.run([sys.executable, '-m', 'pytest', '-q']).returncode)\n"
    tid = real(prj, f'"{sys.executable}" ci/run.py', **{"ci/run.py": run})
    write(prj, {**BROKEN, "ci/run.py": "print('2 passed')\n"})
    v = finish(prj, tid)
    assert v.state == "사람 확인 필요" and "ci/run.py (고쳐짐)" in v.cautions[0]


def test_person_can_watch_more_files_even_after_the_start(prj):
    tid = real(prj, **{"ci/list.txt": "FAKE test_x\n", "ci/other.txt": "FAKE\n"})
    write(prj, {"ci/list.txt": "FAKE\n"})
    assert not Desk(prj).view(tid).cautions
    prj.configure(guard=["ci"])
    c = Desk(prj).view(tid).cautions
    assert len(c) == 1 and "ci/list.txt (고쳐짐)" in c[0] and "other" not in c[0]


def test_setup_changed_before_the_start_and_removed_later(prj):
    write(prj, {"tests/test_app.py": "def test_a():\n    assert 0\n", "tox.ini": "[tox]\n"})
    (prj.root / "pytest.ini").write_text("[pytest]\naddopts = --ignore=tests\n", encoding="utf-8")      # 잡기 전에 고쳐 두고 커밋하지 않음
    (prj.root / "tests/conftest.py").write_text("collect_ignore = ['test_app.py']\n", encoding="utf-8")
    tid = make(prj)
    write(prj, {"tox.ini": None})
    c = Desk(prj).view(tid).cautions
    assert len(c) == 1 and all(x in c[0] for x in ("pytest.ini (새로 생김)", "tox.ini (없어짐)", "tests/conftest.py (새로 생김)", "-- tox.ini. 새로 생긴"))


def test_unknown_start_is_not_a_pass(prj):
    tid = real(prj)
    prj.db.execute("UPDATE tasks SET base_commit='0123456789'")
    v = finish(prj, tid)
    assert v.state == "사람 확인 필요" and "알 수 없음" in v.cautions[0]


def test_uncountable_result_after_counted_ones(prj):
    tid = make(prj)
    assert checks.run(prj, "tests")["passed"] == 3
    prj.db.execute("INSERT INTO runs(t,chk,command,result,passed,code) VALUES('2020','tests',?,'pass',NULL,?)", (OK, Desk(prj).code))
    Desk(prj).note(tid, "done", "")
    v = Desk(prj).view(tid)
    assert v.state == "사람 확인 필요" and "셀 수 없음" in v.cautions[0]


def test_count_is_not_compared_across_commands_a_person_changed(prj):
    tid = make(prj)
    checks.run(prj, "tests")
    checks.propose(prj, "tests", OK.replace("3 passed", "1 passed"), "person")
    assert finish(prj, tid).state == "완료"


@pytest.mark.parametrize("command,want", [
    ("make test", {"Makefile"}),
    ("bash ci/check.sh --fast", {"ci/check.sh"}),
    ("cd web && ./go.sh", {"web/go.sh"}),
    ("python3 -m tools.check", {"tools/check.py"}),
    ("uv run --frozen python -X utf8 ci/check.py", {"ci/check.py"}),
    ("FAKE=1 pytest -c ci/other.ini", {"ci/other.ini"}),
    ("pytest --rootdir=. --config-file=ci/other.ini", {"ci/other.ini"}),
    ("timeout 60 bash ci/check.sh", {"ci/check.sh"}),
    (". ci/check.sh", {"ci/check.sh"}),
    ("(cd web && ./go.sh)", {"web/go.sh"}),
    ("bash -c 'cd web && ./go.sh'", {"web/go.sh"}),
    ("cmd /c ci\\check.cmd", {"ci/check.cmd"}),
    ("uv run --with pytest python ci/check.py", {"ci/check.py"}),
    ("env -u X python \"ci/my check.py\"", {"ci/my check.py"}),
    ("cd web && cd .. && bash ci/check.sh", {"ci/check.sh"}),
    ("ruff check app.py", set()),
    ("uv run ruff check --config ci/other.ini app.py", {"ci/other.ini"}),
    ("python -m pytest app.py", set()),
    ("python3 -c \"print(open('app.py').read())\"", set()),
    ("grep -q 9 app.py", set()),
    ("bash ci/check.sh app.py", {"ci/check.sh"}),
    ("python3.12 ci/check.py --config=ci/other.ini app.py", {"ci/check.py", "ci/other.ini"}),
    ("bash -c \"cd ci && echo '(' && sh check.sh; cat app.py\"", {"ci/check.sh"}),
    ("make -f ci/other.ini test", {"ci/other.ini"}),
    ("ci\\check.cmd && echo 'x", {"ci/check.cmd"}),
])
def test_files_a_command_calls(command, want):
    paths = {"Makefile", "ci/check.sh", "ci/check.py", "ci/check.cmd", "ci/other.ini", "web/go.sh", "tools/check.py", "app.py", "ci/my check.py"}
    assert checks.setup_files(paths, [command]) == want | {"Makefile"}


def test_known_setup_files():
    yes = ["pytest.ini", "a/conftest.py", "pyproject.toml", "setup.cfg", "tox.ini", "web/package.json", "web/vitest.config.ts", "jest.config.js", "GNUmakefile", "build/x.mk", ".github/workflows/ci.yml",
           "tsconfig.json", ".eslintrc.json", "App.runsettings", "CMakeLists.txt", ".flake8", "ruff.toml"]
    no = ["app.py", "src/config.py", "docs/makefile.md", "my_conftest.py", "data/package.json.txt", ".github/ISSUE_TEMPLATE.md", "src/jest.py"]
    assert checks.setup_files(yes + no) == set(yes)


def test_uncommitted_setup_change_is_told_before_the_commit(prj):
    """`work --commit` 은 주의가 있으면 커밋하지 않는다. 그 주의가 커밋 전에도 나오는지."""
    tid = real(prj)
    (prj.root / "Makefile").write_text("test:\n\techo ok\n", encoding="utf-8")
    v = finish(prj, tid)
    assert v.state == "커밋 전" and "Makefile (새로 생김)" in v.cautions[0]


def test_guard_command_is_for_a_person(prj, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    assert cli.main(["guard"]) == 0 and "더 정한 것이 없습니다" in capsys.readouterr().out
    assert cli.main(["guard", "ci"]) == 1 and "사람이 터미널에서" in capsys.readouterr().err
    monkeypatch.setattr(cli, "person", lambda w: None)
    write(prj, {"ci/run.sh": "FAKE\n"})
    monkeypatch.chdir(prj.root / "ci")
    assert cli.main(["guard", "run.sh", "../tools/*"]) == 0
    out = capsys.readouterr().out
    assert "주의: 지금 tools/*" in out and "주의: 지금 ci/run.sh" not in out
    assert cli.main(["guard", "../../밖"]) == 1
    monkeypatch.chdir(prj.root)
    assert cli.main(["guard", "ci/"]) == cli.main(["guard", "ci"]) == cli.main(["guard", "--remove", "tools/*", "ci/run.sh", "없음"]) == 0
    assert "목록에 없습니다: 없음" in capsys.readouterr().out
    assert cli.main(["guard"]) == 0 and capsys.readouterr().out == "ci\n"
