"""훅과 MCP 가 요점을 모으고 이어 주는 것. 모두 FAKE."""
import json
import subprocess
import sys

import pytest
from conftest import Client, claude, copilot, ctx, git, kinds, make_repo, said, say

from share_info import auto, cli, hook, install, link, recall
from share_info.store import Project, Refused, ago

DONE = "FAKE 끝냈습니다.\n\n한 일: FAKE 변환 함수를 만듦\n정한 것: FAKE 단위 = mm\n이유: FAKE 도면이 mm\n안 된 것: FAKE app.py 에서 반올림 먼저 하기 (이유: FAKE 오차)\n사실: FAKE 시험은 pytest -q 로 돌린다\n남은 일:\n- FAKE 음수\n- FAKE 문서\n막힘: 없음"


def draft(prj, sid="claude-code:c"):
    return auto.draft(prj, prj.one("SELECT * FROM sessions WHERE id=?", sid))


def got(d, kind):
    return [x["text"] for x in d["items"] if x["kind"] == kind]


def test_labels_become_points(prj):
    claude(prj, "SessionStart")
    claude(prj, "UserPromptSubmit", prompt="FAKE 단위는 어떻게? 단위 = mm 로")
    claude(prj, "Stop", last_assistant_message=DONE)
    d = draft(prj)
    assert [(k, got(d, k)) for k in auto.NAMES] == [("done", ["FAKE 변환 함수를 만듦"]), ("decision", ["FAKE 단위 = mm"]), ("failed", ["FAKE app.py 에서 반올림 먼저 하기"]), ("fact", ["FAKE 시험은 pytest -q 로 돌린다"]), ("next", ["FAKE 음수", "FAKE 문서"]), ("blocked", [])]
    assert d["title"] == "FAKE 변환 함수를 만듦" and not any(x["said"] for x in d["items"]) and d["items"][1]["why"] == "FAKE 도면이 mm"
    now = ctx(claude(prj, "SessionStart", "d"))
    assert "확인 전] FAKE 단위 = mm" in now and "FAKE 음수" in now and "한 일: …" in now and "적지 않은 내용은 모이지 않습니다" in now


def test_ordinary_talk_leaves_nothing(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE 이게 뭐야?")
    assert claude(prj, "Stop", last_assistant_message="FAKE 설명입니다. 요약하면 이렇습니다.\n```\n한 일: 코드 안의 글\n```") == {} and draft(prj) is None


def test_only_words_i_typed_are_mine(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE 저장은 파일 하나로 하자. 이유: FAKE 옮기기 쉬워서")
    claude(prj, "Stop", last_assistant_message="정한 것: FAKE 저장은 파일 하나로 하자\n이유: FAKE 옮기기 쉬워서\n정한 것: FAKE 표는 쓰지 않는다")
    x, y = draft(prj)["items"]
    assert (x["said"], x["why_said"], y["said"]) == (True, True, False)


def test_typed_labels_and_later_changes(prj):
    out = claude(prj, "UserPromptSubmit", prompt="결정: FAKE 단위 = mm, 이유: FAKE 도면")
    assert "적었습니다" in out["systemMessage"]
    claude(prj, "UserPromptSubmit", prompt="지식: FAKE 시험은 pytest 로")
    claude(prj, "Stop", last_assistant_message="정한 것: FAKE 단위 = cm")      # 에이전트의 말로 사람의 말을 바꾸지 않는다
    assert set(said(prj)) == {"FAKE 단위 = mm", "FAKE 시험은 pytest 로"} and "FAKE 단위 = cm" not in [x["text"] for x in link.known(prj)]
    say(prj, "FAKE 단위 = inch", "e")
    assert "FAKE 단위 = inch" in said(prj) and "FAKE 단위 = mm" not in said(prj)


def test_left_work_is_the_last_one_written(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE 하나")
    claude(prj, "Stop", last_assistant_message="한 일: FAKE 하나\n남은 일: FAKE 옛 일")
    claude(prj, "UserPromptSubmit", prompt="FAKE 둘")
    claude(prj, "Stop", last_assistant_message="한 일: FAKE 둘\n남은 일: FAKE 새 일")
    d = draft(prj)
    assert got(d, "next") == ["FAKE 새 일"] and got(d, "done") == ["FAKE 하나", "FAKE 둘"]


def test_commits_files_and_checks_are_seen_by_the_tool(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE")
    claude(prj, "PostToolUse", tool_name="Edit", tool_input={"file_path": str(prj.root / "app.py")}, tool_response={})
    claude(prj, "PostToolUse", tool_name="Edit", tool_input={"file_path": "/etc/FAKE-outside"}, tool_response={})
    claude(prj, "PostToolUse", tool_name="Bash", tool_input={"command": "pytest -q"}, tool_response={})
    git(prj.root, "commit", "-q", "--allow-empty", "-m", "FAKE 커밋")
    claude(prj, "PostToolUse", tool_name="Bash", tool_input={"command": "git commit -m x"}, tool_response={})
    d = draft(prj)
    assert d["files"] == ["app.py"] and [c["title"] for c in d["commits"]] == ["FAKE 커밋"] and d["checks"][0]["result"] == "pass" and d["title"] == "FAKE 커밋"


# ---- 정리 부탁
def test_asks_once_and_not_when_already_written(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE")
    for i in range(3):
        claude(prj, "PostToolUse", tool_name="Write", tool_input={"file_path": f"f{i}.py"}, tool_response={})
    out = claude(prj, "Stop", last_assistant_message="FAKE 끝")
    assert out["decision"] == "block" and "정한 것: …" in out["reason"] and "지어내지" in out["reason"]
    assert claude(prj, "Stop", last_assistant_message="FAKE 끝", stop_hook_active=True) == {} == claude(prj, "Stop", last_assistant_message="FAKE 끝")
    for i in range(3):
        claude(prj, "PostToolUse", "d", tool_name="Write", tool_input={"file_path": f"g{i}.py"}, tool_response={})
    assert claude(prj, "Stop", "d", last_assistant_message="한 일: FAKE") == {}


def test_asks_when_something_was_decided_only_in_words(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE 표 말고 파일로 하자")
    assert "정한 것이 있어 보이지만" in claude(prj, "Stop", last_assistant_message="FAKE 네")["reason"]
    claude(prj, "UserPromptSubmit", prompt="FAKE 색은 회색으로 하자")
    assert claude(prj, "Stop", last_assistant_message="FAKE 네") == {}      # 세션에 한 번만
    prj.configure(nudge=False)
    claude(prj, "UserPromptSubmit", "q", prompt="FAKE 표 말고 파일로 하자")
    assert claude(prj, "Stop", "q", last_assistant_message="FAKE") == {}


# ---- Copilot
def test_our_own_request_is_not_taken_for_the_users_words(prj):
    copilot(prj, "UserPromptSubmit", prompt="FAKE 표 말고 파일로 하자")
    ask = copilot(prj, "Stop")["reason"]
    assert copilot(prj, "UserPromptSubmit", prompt=ask) == {} and len(kinds(prj, "prompt")) == 1
    copilot(prj, "UserPromptSubmit", "other", prompt=ask)      # 부탁한 적 없는 세션에서 사람이 붙여 넣은 것은 그대로
    assert len(kinds(prj, "prompt")) == 2


def test_copilot_answers_come_from_its_transcript(prj, tmp_path):
    f = tmp_path / "events.jsonl"
    copilot(prj, "UserPromptSubmit", prompt="FAKE", transcript_path=str(f))
    t = prj.one("SELECT t FROM events WHERE kind='prompt'")["t"]
    f.write_text(json.dumps({"type": "assistant.message", "timestamp": t[:-9] + "999Z", "data": {"content": DONE}}) + "\n", encoding="utf-8")
    copilot(prj, "Stop", transcript_path=str(f))
    assert got(draft(prj, "copilot-cli:p"), "decision") == ["FAKE 단위 = mm"]


def test_which_copilot_it_was(prj):
    copilot(prj, "SessionStart", "a")
    copilot(prj, "SessionStart", "b", env={})
    assert {s["tool"] for s in prj.all("SELECT tool FROM sessions")} == {"copilot-cli", "copilot-vscode"}
    copilot(prj, "SessionStart", "d", env={"COPILOT_CLI": "1", "AI_AGENT": "github_copilot_vscode_agent"})      # VS Code 채팅은 CLI 와 같은 실행부로 돈다
    assert prj.one("SELECT tool FROM sessions WHERE id LIKE '%:d'")["tool"] == "copilot-vscode"


def test_each_vscode_chat_is_recorded_once(prj, monkeypatch, capsysbinary):
    """VS Code 의 Local 은 .claude 의 훅을 Enable 을 눌러야 부른다. 눌러도 안 눌러도 한 번만 적고, 다른 곳에서도 한 번만 적는다."""
    import io
    install.init(prj)
    d = json.loads((prj.root / install.LOCAL_HOOKS).read_text(encoding="utf-8"))["hooks"]
    assert set(d) == set(install.LOCAL_EVENTS) and all(h["command"].endswith("hook local") for v in d.values() for h in v)
    p = {"hook_event_name": "UserPromptSubmit", "cwd": str(prj.root), "timestamp": "2026-12-31T00:00:00Z", "prompt": "FAKE 표 말고 파일로 하자"}

    def both(sid, env, **x):
        for k in ("COPILOT_CLI", "AI_AGENT"):
            monkeypatch.setenv(k, env[k]) if k in env else monkeypatch.delenv(k, raising=False)
        for event in ("", "local"):
            monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps({**p, "session_id": sid, **x}).encode())))
            hook.main(event)
        return capsysbinary.readouterr().out
    both("local", {})
    both("chat", {"COPILOT_CLI": "1", "AI_AGENT": "github_copilot_vscode_agent"})
    both("cli", {"COPILOT_CLI": "1"})
    assert len(kinds(prj, "prompt")) == 3 and {s["id"] for s in prj.all("SELECT id FROM sessions")} == {"copilot-vscode:local", "copilot-vscode:chat", "copilot-cli:cli"}
    raw = both("local", {}, hook_event_name="Stop")
    ask = json.loads(raw)
    assert raw.isascii()                                           # 중간의 셸이 한글을 바꾸어도 깨지지 않게
    assert ask["hookSpecificOutput"]["decision"] == "block" and ask["hookSpecificOutput"]["reason"] == ask["reason"]      # Local 은 안쪽 칸만 읽는다
    (prj.root / install.LOCAL_HOOKS).unlink()                      # 전에 켜 둔 저장소. Enable 을 누른 사람은 하던 대로 기록된다
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps({**p, "session_id": "old"}).encode())))
    hook.main("")
    assert prj.one("SELECT 1 FROM sessions WHERE id='copilot-vscode:old'")


def test_init_puts_the_chat_files_and_keeps_what_a_person_changed(prj):
    """훅이 꺼진 VS Code 채팅을 위한 지침과 스킬. 우리 것만 넣고 바꾸고 지운다."""
    rule, skill = (prj.root / f for f in install.CHAT_FILES)
    other = prj.root / ".github/skills/other/SKILL.md"
    other.parent.mkdir(parents=True)
    other.write_text("FAKE", encoding="utf-8")
    install.init(prj, mcp=False)
    assert not rule.exists() and not skill.exists()                # MCP 가 없으면 부를 도구도 없다
    said = "\n".join(install.init(prj))
    assert "record_save" in rule.read_text(encoding="utf-8") and skill.is_file() and "/share-info" in said
    assert "share-info" not in (prj.git("status", "--porcelain", "-uall") or "")
    assert (True, "VS Code 채팅의 지침과 스킬: 있음") in install.doctor(prj)
    rule.write_bytes(rule.read_bytes().replace(b"\n", b"\r\n"))    # 줄 끝만 다른 것은 고친 것이 아니다
    skill.write_text("FAKE 내가 고침", encoding="utf-8")
    assert "그대로 둠" in "\n".join(install.init(prj)) and skill.read_text(encoding="utf-8") == "FAKE 내가 고침"
    install.remove(prj)
    assert not rule.parent.exists() and skill.is_file() and other.is_file()
    skill.unlink()
    install.init(prj)
    git(prj.root, "add", "-f", str(rule))
    install.remove(prj)
    assert rule.is_file() and not skill.parent.exists() and other.is_file()      # 커밋한 것은 동료의 것이기도 하다
    git(prj.root, "rm", "-q", "--cached", "-f", str(rule))
    rule.unlink()
    rule.parent.rmdir()
    prj.info = {**prj.info, "chat": [install._print("FAKE 전의 판".encode())]}
    skill.parent.mkdir()
    skill.write_text("FAKE 전의 판", encoding="utf-8")
    install.init(prj)
    assert "record_save" in skill.read_text(encoding="utf-8")        # 전의 판은 새것으로 바꾼다


# ---- MCP
def test_tool_alone_and_with_hooks(prj):
    c = Client(prj, "Visual Studio Code")
    out = c.call("record_save", items=[{"kind": "decision", "text": "FAKE 표 = 하나", "why": "FAKE", "files": ["app.py"]}])
    s = prj.one("SELECT * FROM sessions")
    assert s["id"].startswith("mcp:") and s["tool"] == "copilot-vscode"
    prj.db.execute("DELETE FROM events")
    claude(prj, "UserPromptSubmit", prompt="FAKE 표 = 하나")
    out = c.call("record_save", items=[{"kind": "decision", "text": "FAKE 표 = 하나", "why": "FAKE", "files": ["app.py"]}])
    claude(prj, "PostToolUse", tool_name="mcp__share-info__record_save", tool_input={}, tool_response=[{"type": "text", "text": out}])
    claude(prj, "Stop", last_assistant_message="정한 것: FAKE 표는 하나로")      # 도구로 적은 대목의 답은 또 뽑지 않는다
    assert [x["id"] for x in prj.all("SELECT id FROM sessions")] == ["claude-code:c"] and got(draft(prj), "decision") == ["FAKE 표 = 하나"] and draft(prj)["items"][0]["said"]
    assert "FAKE 표 = 하나" in c.call("record_find", query="하나") and "사용자가 친 글 [사람]" in c.call("chat_find", query="표 하나")
    c.call("record_save", bad=True, items=[{"kind": "x", "text": "FAKE"}])
    c.call("record_save", bad=True, items=[])


def test_mcp_has_no_way_to_share_or_judge():
    from share_info.mcp import TOOLS
    assert {t["name"] for t in TOOLS} == {"record_save", "record_find", "chat_find"}


def test_told_about_a_file_when_it_is_touched(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE")
    claude(prj, "Stop", last_assistant_message=DONE)
    for i in range(30):                                            # 여는 글에 다 들어가지 않게
        say(prj, f"FAKE 다른 것 {i} " + "가" * 150, f"s{i}")
    claude(prj, "SessionStart", "d")
    seen = ctx(claude(prj, "SessionStart", "d"))
    a = ctx(claude(prj, "PostToolUse", "d", tool_name="Read", tool_input={"file_path": str(prj.root / "app.py")}, tool_response={}))
    assert ("반올림" in seen) != ("반올림" in a)
    assert "반올림" not in ctx(claude(prj, "PostToolUse", "d", tool_name="Edit", tool_input={"file_path": str(prj.root / "app.py")}, tool_response={}))


# ---- 끄기, 격리, 지우기
def test_stop_recording(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE 앞")
    assert "멈췄습니다" in claude(prj, "UserPromptSubmit", prompt="기록 중지")["systemMessage"]
    out = Client(prj).call("record_save", items=[{"kind": "done", "text": "FAKE 숨긴 것"}])
    claude(prj, "PostToolUse", tool_name="mcp__share-info__record_save", tool_input={}, tool_response=[{"type": "text", "text": out}])
    claude(prj, "UserPromptSubmit", prompt="FAKE 뒤")
    assert len(kinds(prj, "prompt")) == 1 and kinds(prj, "item") == [] and "FAKE 앞" not in recall.why(prj, "FAKE", every=True)


def test_nothing_where_it_is_off_and_nothing_across_projects(prj, tmp_path):
    other = make_repo(tmp_path / "other")
    assert claude(prj, "SessionStart") and __import__("share_info.hook", fromlist=["run"]).run({"hook_event_name": "SessionStart", "session_id": "z", "cwd": str(other)}, {}) == {}
    b = Project.register(other)
    say(prj, "FAKE 첫째만")
    assert "FAKE 첫째만" not in ctx(claude(b, "SessionStart")) and "찾지 못했습니다" in Client(b).call("record_find", query="첫째만")


def test_history_goes_after_ninety_days(prj):
    claude(prj, "UserPromptSubmit", prompt="FAKE")
    prj.log("prompt", {"text": "FAKE 옛것"}, session="x", t=ago(days=91))
    claude(prj, "SessionStart", "n")
    assert [p["text"] for p in kinds(prj, "prompt")] == ["FAKE"]


def test_secrets_are_masked_before_writing(prj):
    claude(prj, "UserPromptSubmit", prompt="결정: FAKE password=hunter2hunter2 를 쓴다")
    prj.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert b"hunter2" not in (prj.folder / "history.sqlite").read_bytes()


# ---- 켜기
def test_init_turns_all_tools_on_and_remove_takes_back_only_ours(prj, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    f = prj.root / ".claude/settings.local.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "FAKE 남의 훅"}]}]}}))
    for _ in range(2):                                             # 두 번 해도 한 번 넣은 것과 같다
        assert cli.main(["init", "--pi"]) == 0
    d = json.loads(f.read_text(encoding="utf-8"))["hooks"]
    assert len(d) == 8 and len(d["Stop"]) == 2 and len(d["SessionStart"]) == 1
    assert json.loads((prj.root / ".vscode/mcp.json").read_text())["servers"]["share-info"]["args"][-1] == "${workspaceFolder}" and "share-info" in (prj.root / ".mcp.json").read_text()
    assert install.pi_file().is_file() and git(prj.root, "status", "--porcelain") == ""      # 커밋에 섞이지 않는다
    assert "이 컴퓨터에만 기록합니다" in capsys.readouterr().out and cli.main(["status"]) == 0 and "이 저장소에서 켜짐" in capsys.readouterr().out
    assert cli.main(["remove"]) == 0 and json.loads(f.read_text(encoding="utf-8"))["hooks"].keys() == {"Stop"} and not (prj.root / ".mcp.json").exists()
    assert not (prj.root / ".github").exists()


def test_broken_settings_are_left_alone(prj):
    (prj.root / ".mcp.json").write_text("{깨짐")
    with pytest.raises(Refused):
        install.init(prj)
    assert (prj.root / ".mcp.json").read_text() == "{깨짐" and not (prj.root / ".claude").exists()


def test_agents_cannot_connect_or_turn_sending_on(prj, monkeypatch, capsys):
    monkeypatch.chdir(prj.root)
    for a in (["connect", "http://127.0.0.1:1"], ["on"], ["off"], ["disconnect"]):
        assert cli.main(a) == 1 and "사람이 터미널에서" in capsys.readouterr().err


def test_hook_program_reads_stdin_and_never_blocks_work(prj):
    run = lambda s: subprocess.run([sys.executable, "-m", "share_info", "hook"], input=s, capture_output=True)  # noqa: E731
    r = run(json.dumps({"hook_event_name": "SessionStart", "session_id": "x", "cwd": str(prj.root)}).encode())
    assert r.returncode == 0 and "프로젝트 위키" in json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    assert run(b"not json").returncode == 0


def test_another_repo_at_the_same_path_is_another_project(tmp_path):
    root = make_repo(tmp_path / "같은 자리")
    a = Project.register(root)
    say(a, "FAKE 옛 저장소의 규칙")
    root.rename(tmp_path / "옛 저장소")
    make_repo(root, **{"new.py": "다른 저장소\n"})
    assert Project.open(root) is None                              # 짐작해서 잇지 않는다
    b = Project.register(root)
    assert b.id != a.id and "FAKE 옛" not in ctx(claude(b, "SessionStart"))
