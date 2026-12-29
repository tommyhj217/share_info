"""바뀐 줄 확인과 안내 글 세기. 자료는 모두 지어낸 것."""
import os
import sys

import pytest
from conftest import git, make_repo

from share_info import cli, guide, lines
from share_info.store import Refused

APP = '''"""FAKE 환산."""


def to_mm(cm):
    return cm * 10
'''
TEST = "import app\n\n\ndef test_mm():\n    assert app.to_mm(2) == 20\n"
RUN = ["-m", "pytest", "-q", "-p", "no:cacheprovider"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    pytest.importorskip("coverage")
    r = make_repo(tmp_path / "가짜 저장소", **{"app.py": APP, "tests/test_app.py": TEST, "conftest.py": ""})
    git(r, "checkout", "-qb", "work")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.setattr(lines, "_python", lambda name: sys.executable)
    return r


def write(root, name, text):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def test_untested_new_lines_are_shown_and_fail(repo):
    write(repo, "app.py", APP + "\n\ndef to_cm(mm):\n    if mm < 0:\n        raise ValueError(mm)\n    return mm / 10\n")
    ok, text = lines.check(repo, RUN)
    assert not ok and "바뀐 줄 4줄 가운데 1줄" in text and "(25%, 기준 80%)" in text and "- app.py: 4줄 가운데 3줄이 안 돎 (9-11)" in text
    assert text.startswith("1 passed") and lines.check(repo, RUN, least=25)[0]
    write(repo, "tests/test_app.py", TEST + "\n\ndef test_cm():\n    assert app.to_cm(20) == 2\n")
    ok, text = lines.check(repo, RUN)                         # 시험 파일의 줄은 세지 않는다
    assert not ok and "3줄이 시험에서 돌았습니다 (75%" in text and "(10)" in text
    git(repo, "commit", "-qam", "커밋해도 갈라진 곳부터 본다")
    assert lines.check(repo, RUN)[1].splitlines()[1:] == text.splitlines()[1:]      # 첫 줄에는 걸린 시간이 들어 있다


def test_a_new_file_that_no_test_opens(repo):
    write(repo, "도구/new.py", '"""설명."""\n\n# 주석\nX = 1\n\n\ndef f():\n    """설명."""\n    return X\n')
    ok, text = lines.check(repo, RUN)
    assert not ok and "- 도구/new.py: 3줄 가운데 3줄이 안 돎 (4, 7, 9) · 시험이 이 파일을 열지 않음" in text and "설치된 사본" in text


def test_nothing_to_check_and_failing_tests(repo):
    ok, text = lines.check(repo, RUN)
    assert ok and text.splitlines()[0].startswith("1 passed") and text.splitlines()[1:] == ["바뀐 코드 줄이 없습니다."]
    write(repo, "app.py", APP.replace("환산", "단위 환산"))
    assert "바뀐 줄에 돌릴 코드가 없습니다." in lines.check(repo, RUN)[1]
    write(repo, "app.py", APP.replace("* 10", "* 100"))
    ok, text = lines.check(repo, RUN)
    assert not ok and "assert 200 == 20" in text and "시험이 실패했습니다 (종료 코드 1)" in text and len(text.splitlines()) <= 41


def test_only_the_folder_it_runs_in_and_its_own_settings(repo):
    """하위 폴더에 따로 환경이 있는 저장소. 설정이 parallel 이어도 읽는다."""
    for f, t in {"server/srv.py": "def a():\n    return 1\n", "server/tests/test_srv.py": "import srv\n\n\ndef test_a():\n    assert srv.a() == 1\n",
                 "server/conftest.py": "", "server/pyproject.toml": "", "server/.coveragerc": "[run]\nparallel = true\n[report]\nfail_under = 100\n", "app.py": APP + "\nY = 1\n"}.items():
        write(repo, f, t)
    ok, text = lines.check(repo, [*RUN, "tests"])             # 위에서 돌리면 세지 않은 것을 알린다
    assert ok and "바뀐 줄 1줄 가운데 1줄이" in text and "그 폴더에서 따로 돌리세요: server" in text
    ok, text = lines.check(repo / "server", RUN)
    assert ok and "바뀐 줄 2줄 가운데 2줄이" in text and "app.py" not in text
    assert not [p for p in (repo / "server").iterdir() if p.name.startswith(".coverage") and p.name != ".coveragerc"]


def test_reads_the_diff_exactly(repo):
    write(repo, "app.py", APP.replace("def to_mm", "A = 1\n++ B\ndef to_mm") + "C = 1\n")
    write(repo, "b.txt", "x\n")
    git(repo, "add", ".")
    got = lines.changed(repo, "main")
    assert got == {"app.py": {4, 5, 8}}
    git(repo, "commit", "-qm", "x")
    git(repo, "mv", "app.py", "app2.py")
    assert lines.changed(repo, "HEAD") == {}                  # 이름만 바꾸면 고친 줄이 없다
    assert lines.spans({1, 2, 3, 7, 9, 10}) == "1-3, 7, 9-10"


def test_where_it_starts(repo):
    first = git(repo, "rev-parse", "HEAD").strip()
    assert lines.base_of(repo) == first
    git(repo, "commit", "-qm", "둘째", "--allow-empty")
    assert lines.base_of(repo) == first and lines.base_of(repo, "HEAD") != first
    with pytest.raises(Refused, match="견줄 곳을 찾지 못했습니다: 없는것"):
        lines.base_of(repo, "없는것")


def test_command_works_in_an_unregistered_repo(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    write(repo, "app.py", APP + "\n\nZ = 1\n")
    assert cli.main(["lines", "--min", "100", "--", *RUN]) == 0 and "바뀐 줄 1줄 가운데 1줄이 시험에서 돌았습니다 (100%, 기준 100%)." in capsys.readouterr().out
    assert cli.main(["lines"]) == 1 and "-- 뒤에 시험 명령을" in capsys.readouterr().err


def test_says_what_to_install(repo, monkeypatch):
    fake = repo.parent / ("py.cmd" if os.name == "nt" else "py")
    fake.write_text("@exit /b 1\n" if os.name == "nt" else "#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setattr(lines, "_python", lambda name: str(fake))
    with pytest.raises(Refused, match="python -m pip install coverage"):
        lines.check(repo, RUN)


# ---- 안내 글
def test_guide_loaded_twice_is_found(tmp_path):
    root = make_repo(tmp_path / "r", **{"AGENTS.md": "가" * 1000, "CLAUDE.md": "@AGENTS.md\n", ".github/copilot-instructions.md": "나" * 100})
    (ok, text), = guide.look(root)
    assert not ok and "Copilot 이 AGENTS.md 를 두 번 싣습니다 (요청마다 약 1,5" in text and ".claude/rules/agents.md" in text
    (root / "CLAUDE.md").unlink()
    write(root, ".claude/rules/agents.md", "@../../AGENTS.md\n")
    assert guide.look(root) == [(True, "안내 글: AGENTS.md, .github/copilot-instructions.md. 한 번씩, 요청마다 약 825토큰")]


def test_guide_imports_that_loop_or_are_missing(tmp_path):
    root = make_repo(tmp_path / "r", **{"CLAUDE.md": "@CLAUDE.md\n@없음.md\n@docs/a.md\n글\n", "docs/a.md": "@../CLAUDE.md\n"})
    assert [p.name for p in guide.loaded(root)] == ["CLAUDE.md", "a.md"]
    assert guide.look(make_repo(tmp_path / "빈")) == []


def test_doctor_shows_the_guide(prj, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    write(prj.root, "AGENTS.md", "가" * 100)
    write(prj.root, "CLAUDE.md", "@./AGENTS.md\n")
    cli.main(["doctor"])
    assert "확인  안내 글: Copilot 이 AGENTS.md 를 두 번 싣습니다" in capsys.readouterr().out
