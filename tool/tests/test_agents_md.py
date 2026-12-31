"""저장소의 안내(AGENTS.md)가 세 도구에 한 번씩 들어가고, 가리키는 것이 실제로 있는지 본다."""
import json
import re
import shutil
from pathlib import Path

import pytest
import test_real_tools as real
from conftest import git
from test_real_tools import llm  # noqa: F401

from share_info.store import Project

ROOT = Path(__file__).parents[2]
SETUP = ROOT / "skills/share-info-setup/SKILL.md"
GUIDE = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_one_guide_and_everything_it_points_to_exists():
    assert not [f for f in ("CLAUDE.md", ".claude/CLAUDE.md", ".github/copilot-instructions.md", "server/CLAUDE.md", "server/AGENTS.md", "tool/AGENTS.md") if (ROOT / f).exists()]
    assert len(GUIDE.splitlines()) < 200
    for f in ("AGENTS.md", "README.md", "docs/PLAN.md", "docs/UNCONFIRMED.md", "tool/README.md", "tool/docs/DESIGN.md", "tool/docs/HOOKCHECK.md", "tool/docs/VSCODE_CHAT.md", "skills/README.md", "server/README.md", "server/docs/DESIGN.md"):
        links = [x for x in re.findall(r"\]\(([^)#]+)\)", (ROOT / f).read_text(encoding="utf-8")) if not x.startswith("http")]
        assert not [x for x in links if not ((ROOT / f).parent / x).exists()], f
    code = {f: (ROOT / f).read_text(encoding="utf-8") for f in ("tool/src/share_info/brief.py", "tool/src/share_info/hook.py", "tool/src/share_info/auto.py", "server/history_server/wiki.py", "server/history_server/history.py")}
    for name, text in zip(("\nHOW = ", "\ndef _nudge(", "\ndef extract(", "\nPROMPT = ", "\nSEE = "), code.values(), strict=True):
        assert name in text, name
    assert "\n## 에이전트가 읽는 안내\n" in (ROOT / "tool/docs/DESIGN.md").read_text(encoding="utf-8") and "\n## AtriMem 에서 가져온 것\n" in (ROOT / "server/docs/DESIGN.md").read_text(encoding="utf-8")


def test_chat_files_match_the_tools():
    """훅이 꺼진 VS Code 채팅에 넣는 지침과 스킬이, 실제 도구의 이름과 종류를 말하는지."""
    from share_info import auto, mcp
    skill = (ROOT / "tool/src/share_info/chat_skill.md").read_text(encoding="utf-8")
    always = (ROOT / "tool/src/share_info/chat_instructions.md").read_text(encoding="utf-8")
    assert re.match(r"---\nname: share-info\ndescription: .{20,1000}\n---\n", skill) and always.startswith('---\napplyTo: "**"\n')
    assert re.findall(r"^\| `(\w+)` \|", skill, re.M) == [k for k in ("decision", "failed", "fact", "done", "next", "blocked") if k in auto.NAMES] and len(auto.NAMES) == 6
    real_names = {t["name"] for t in mcp.TOOLS}
    for text in (skill, always):
        assert set(re.findall(r"record_\w+", text)) == {"record_find", "record_save"} <= real_names
        assert "기록 중지" in text and "# 프로젝트 위키:" in text


def test_guide_names_real_commands(capsys):
    from share_info import cli
    assert cli.main(["guide"]) == 0
    text = capsys.readouterr().out
    known = next(a for a in cli.parser()._actions if a.dest == "cmd").choices
    assert text.startswith("# share-info 쓰는 법") and set(re.findall(r"(?:`|^    )share-info (\w+)", text, re.M)) <= set(known)
    assert "](" not in text                                         # 터미널에서도 읽는 글이라 링크를 넣지 않는다


def test_setup_skill_names_real_commands_and_leaves_secrets_to_people():
    from share_info import cli
    skill = SETUP.read_text(encoding="utf-8")
    assert re.match(r"---\nname: share-info-setup\ndescription: .{20,1000}\n---\n", skill) and SETUP.parent.name == "share-info-setup"
    known = next(a for a in cli.parser()._actions if a.dest == "cmd").choices
    used = set(re.findall(r"(?:`|^)share-info (\w+)", skill, re.M))
    assert {"init", "status", "connect", "on", "find", "remove", "guide"} <= used <= set(known)
    for x in re.findall(r"share-info (\w+) (--\w+)", skill):
        assert x[1] in known[x[0]].format_help(), x
    source = (ROOT / "tool/src/share_info/cli.py").read_text(encoding="utf-8")
    assert 'person("`share-info connect`")' in source and "사람만 합니다" in skill      # 에이전트가 부르면 정말 거절되는 것만 사람에게 부탁한다
    where = "https://raw.githubusercontent.com/tommyhj217/share_info/main/" + SETUP.relative_to(ROOT).as_posix()
    assert all(where in (ROOT / f).read_text(encoding="utf-8") for f in ("README.md", "tool/src/share_info/GUIDE.md", "skills/README.md"))


def test_both_sides_mask_the_same():
    assert (ROOT / "tool/src/share_info/mask.py").read_bytes() == (ROOT / "server/history_server/mask.py").read_bytes()


def pi(tmp_path, prj, port, prompt):
    import test_pi
    if not test_pi.PI:
        pytest.skip("pi 가 필요")
    test_pi.Pi(tmp_path, port, prj.root)("-p", prompt)


@pytest.mark.skipif(real.pytestmark.args[0], reason=real.pytestmark.kwargs["reason"])
@pytest.mark.parametrize("tool", [real.claude, real.copilot, pi])
@pytest.mark.parametrize("folder", [".", "server"])
def test_each_tool_reads_the_guide_once(tmp_path, llm, tool, folder):  # noqa: F811
    port, log = llm
    root = tmp_path / "repo"
    (root / "server").mkdir(parents=True)
    shutil.copy(ROOT / "AGENTS.md", root)
    git(root, "init", "-q", "-b", "main")
    prj = Project.register(root)
    prj.root = root / folder
    tool(tmp_path, prj, port, "안녕")
    line = next(x for x in GUIDE.splitlines() if x.startswith("5. "))
    assert [json.dumps(r, ensure_ascii=False).count(line) for r in real.requests(log)] == [1]


@pytest.mark.skipif(real.pytestmark.args[0], reason=real.pytestmark.kwargs["reason"])
@pytest.mark.parametrize("tool", [real.claude, real.copilot])
@pytest.mark.parametrize("extra,folder,times", [(".claude/rules/agents.md", ".", 1), (".claude/rules/agents.md", "sub", 1), ("CLAUDE.md", ".", None)])
def test_a_rules_file_does_not_load_the_guide_twice(tmp_path, llm, tool, extra, folder, times):  # noqa: F811
    """docs/DESIGN.md 의 '에이전트가 읽는 안내'. CLAUDE.md 로 부르면 Copilot 은 두 번 싣는다."""
    port, log = llm
    root = tmp_path / "repo"
    (root / extra).parent.mkdir(parents=True, exist_ok=True)
    (root / "sub").mkdir()
    (root / extra).write_text("@../../AGENTS.md\n" if times else "@AGENTS.md\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("FAKE-안내-한-줄\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    prj = Project.register(root)
    prj.root = root / folder
    tool(tmp_path, prj, port, "안녕")
    assert [json.dumps(r, ensure_ascii=False).count("FAKE-안내-한-줄") for r in real.requests(log)] == [times or (2 if tool is real.copilot else 1)]


@pytest.mark.skipif(real.pytestmark.args[0], reason=real.pytestmark.kwargs["reason"])
@pytest.mark.parametrize("tool,folder", [(real.claude, "toolhome/.claude/skills"), (real.copilot, "toolhome/.copilot/skills"), (pi, "pi-agent/skills")])
def test_each_tool_opens_the_setup_skill(tmp_path, llm, tool, folder):  # noqa: F811
    """skills/README.md 에 적은 자리에 두면 진짜 도구가 찾아 모델에게 알리고, 이름으로 부르면 본문이 간다."""
    port, log = llm
    shutil.copytree(SETUP.parent, tmp_path / folder / "share-info-setup")
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    tool(tmp_path, Project.register(root), port, "안녕")
    seen = json.dumps(real.requests(log), ensure_ascii=False)
    assert "share-info 를 이 컴퓨터와 프로젝트에 설치하고 켠다" in seen and "토큰, 비밀번호, 키를 채팅에 쓰라고 하지 않습니다" not in seen
    by_name = {real.claude: "/share-info-setup 설정해 줘", pi: "/skill:share-info-setup 설정해 줘",
               real.copilot: real.call("skill", skill="share-info-setup")}      # copilot -p 는 모델이 skill 도구로 연다
    tool(tmp_path, Project.register(root), port, by_name[tool])
    assert "토큰, 비밀번호, 키를 채팅에 쓰라고 하지 않습니다" in json.dumps(real.requests(log), ensure_ascii=False)
