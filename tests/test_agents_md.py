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

ROOT = Path(__file__).parents[1]
GUIDE = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


def test_one_guide_and_everything_it_points_to_exists():
    assert not [f for f in ("CLAUDE.md", ".claude/CLAUDE.md", ".github/copilot-instructions.md", "team-server/CLAUDE.md", "team-server/AGENTS.md") if (ROOT / f).exists()]
    assert len(GUIDE.splitlines()) < 200
    links = re.findall(r"\]\(([^)#]+)\)", GUIDE)
    assert len(links) >= 6 and not [x for x in links if not (ROOT / x).exists()]
    server = ROOT / "team-server"
    for f in ("test_samples.py", "test_summarize.py", "test_changes.py", "test_facts.py"):
        assert f in GUIDE and (server / "tests" / f).exists()
    summarize, decisions = ((server / "team_knowledge" / f).read_text(encoding="utf-8") for f in ("summarize.py", "decisions.py"))
    assert "\nPROMPT = " in summarize and "\nclass Check:" in summarize and "    def place(" in summarize and "\ndef collect(" in decisions
    design = [(ROOT / f).read_text(encoding="utf-8") for f in ("docs/DESIGN.md", "team-server/docs/DESIGN.md")]
    assert all(f"\n## {h}\n" in design[0] for h in ("코드 지도", "팀 서버로 보내기", "에이전트가 읽는 안내")) and "\n## 정한 것과 이유\n" in design[1]


def pi(tmp_path, prj, port, prompt):
    import test_pi
    if not test_pi.PI:
        pytest.skip("pi 가 필요")
    test_pi.Pi(tmp_path, port, prj.root)("-p", prompt)


@pytest.mark.skipif(real.pytestmark.args[0], reason=real.pytestmark.kwargs["reason"])
@pytest.mark.parametrize("tool", [real.claude, real.copilot, pi])
@pytest.mark.parametrize("folder", [".", "team-server"])
def test_each_tool_reads_the_guide_once(tmp_path, llm, tool, folder):  # noqa: F811
    port, log = llm
    root = tmp_path / "repo"
    (root / "team-server").mkdir(parents=True)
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
    """docs/DESIGN.md 의 표와 `share-info doctor` 가 권하는 방법. CLAUDE.md 로 부르면 Copilot 은 두 번 싣는다."""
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
