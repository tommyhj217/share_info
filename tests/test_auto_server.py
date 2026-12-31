"""업무 요약이 저절로 모여 다음 세션에 이어지는가. 진짜 팀 서버(대화 요약은 꺼짐), 컴퓨터마다 다른 홈과 복제본, 끊을 수 있는 통로. 글은 모두 FAKE.

    TEAM_SERVER=1 python -m pytest -q tests/test_auto_server.py                       (uv 가 있어야 한다)
    TEAM_SERVER=1 SHARE_INFO_REAL=1 COPILOT_BIN=… PI_BIN=… 를 더하면 진짜 Claude Code · Copilot CLI · pi 로도 (모델은 가짜)
"""
import os
import re

import pytest
from conftest import git
from test_real_tools import call, llm, requests, text  # noqa: F401
from test_shared_work import hooked, pcs, pytestmark, real, say, server  # noqa: F401
from test_two_people import invite

SECRET = "sk-FAKEfakeFAKEfake1234567890"


def session(who, sid, answer, prompt="FAKE요청원문", name="app.py", title=""):
    got = who.hook("SessionStart", sid, source="startup") + who.hook("UserPromptSubmit", sid, prompt=prompt)
    who.edit(name, sid)
    if title:
        (who.root / name).write_text(title, encoding="utf-8")
        git(who.root, "add", "-A")
        git(who.root, "commit", "-qm", title)
        who.hook("PostToolUse", sid, tool_name="Bash", tool_input={"command": "git commit -qm x"}, tool_response={"stdout": "FAKE출력원문"})
    who.hook("Stop", sid, last_assistant_message=answer, stop_hook_active=True)
    who.hook("SessionEnd", sid, reason="other")
    return got


def page(who, path="/t"):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", who.web(path)))


def test_it_piles_up_and_comes_back_without_being_asked(server, pcs):  # noqa: F811
    a, a2, b = pcs
    session(a, "s1", f"FAKE답변원문\n한 일: 결제 재시도 간격을 늘림 {SECRET}\n정한 것: 결제 재시도는 세 번까지\n이유: 중복 결제가 나서\n막힘: 시험 계정이 없음\n남은 일: 환불 화면 보기", title="FAKE 결제 재시도")
    a.wait(lambda: a.waiting() == 0 and "결제 재시도 간격을 늘림" in page(a))
    got = page(a, f"/t?project=P-{a.pid}")
    for w in ("정한 것", "중복 결제가 나서", "시험 계정이 없음", "환불 화면 보기", "FAKE 결제 재시도", "app.py", "AI 요약 아님", "확인 전", "나만 보임"):
        assert w in got, w
    assert "환불 화면 보기" in page(a, "/t?q=" + "%ED%99%98%EB%B6%88") and "환불 화면 보기" in page(a, f"/p/{a.pid}")
    for word in ("FAKE요청원문", "FAKE답변원문", "FAKE출력원문", SECRET):                    # 원문은 통로에도 서버에도 없다
        assert not any(word.encode() in x for x in server.line.bodies) and not server.has(word)["stored"], word
    a2.cli("sync")
    got = a2.hook("SessionStart", source="startup")
    assert "결제 재시도 간격을 늘림" in got and "[확인 전]" in got and "환불 화면 보기" in got
    got = a2.hook("UserPromptSubmit", "s9", prompt="결제 재시도를 다섯 번으로 바꿔 줘")
    assert "결제 재시도는 세 번까지" in got and "AI 추정" in got and "확인 전" in got
    b.cli("sync")                                                                       # 공유하기 전에는 구성원에게도 안 보인다
    assert "결제 재시도" not in b.hook("SessionStart", source="startup") + page(b) + page(b, f"/p/{a.pid}")
    a.post("/r/do", do="auto", project=a.pid, records="1", decisions="1", tried="1")          # 한 번 켜 두면 다음부터는 묻지 않고 구성원에게
    session(a, "s2", "한 일: 환불 화면을 고침")
    a.wait(lambda: a.waiting() == 0 and "환불 화면을 고침" in page(b))
    b.cli("sync")
    got = b.hook("SessionStart", "s2", source="startup")
    assert "환불 화면을 고침" in got and "FAKE-A" in got and "간격을 늘림" not in got
    invite(a, "FAKE-B", "none")
    b.cli("sync")
    assert "환불 화면을 고침" not in b.hook("SessionStart", "s3", source="startup") + page(b)


@pytest.mark.parametrize("mode", ["down", "lose"])
def test_cut_lines_neither_lose_nor_double(server, pcs, mode):  # noqa: F811
    a, *_ = pcs
    server.line.mode, server.line.word, server.line.cut = mode, "/api/auto" if mode == "down" else "FAKE끊긴일", 0
    session(a, "s1", "한 일: FAKE끊긴일 하나")
    a.wait(lambda: server.line.cut and a.waiting() == 1)
    session(a, "s2", "한 일: FAKE끊긴일 둘")
    server.line.mode = "ok"
    a.wait(lambda: (a.cli("sync"), a.waiting())[1] == 0)
    a.cli("sync")
    got = a.mcp("record_find", project=f"P-{a.pid}", limit=50)
    assert sorted(x["text"].split(" /")[0] for x in got["items"] if x["id"].startswith("S-")) == ["FAKE끊긴일 둘", "FAKE끊긴일 하나"], got


def test_a_summary_joins_the_work_it_belongs_to(server, pcs):  # noqa: F811
    a, *_ = pcs
    a.hook("SessionStart", source="startup")
    a.hook("UserPromptSubmit", prompt="FAKE")
    a.hook("PostToolUse", tool_name="Bash", tool_input={"command": "share-info start x"}, tool_response={"stdout": a.cli("start", "FAKE 이을 일")})
    a.edit("app.py")
    a.cli("note", "T-1", "--next", "FAKE 남은 것")
    a.hook("SessionEnd", reason="other")
    a.wait(lambda: a.waiting() == 0 and "FAKE 이을 일" in page(a))
    w = a.mcp("project_open", project=f"P-{a.pid}")
    assert w["notes"]["recent_sessions"][0]["work"] == w["works"][0]["id"]


def test_one_entry_opened_from_the_project_page(server, pcs):  # noqa: F811
    a, _, b = pcs
    session(a, "s1", "한 일: FAKE 보일 일\n정한 것: FAKE 보일 결정")
    session(a, "s2", "한 일: FAKE 숨길 일")
    a.wait(lambda: a.waiting() == 0 and "FAKE 숨길 일" in page(a, f"/p/{a.pid}"))
    html = a.web(f"/p/{a.pid}")
    rid = re.search(r'/s/(\d+)">FAKE 보일 일', html)[1]
    a.post("/open", kind="record", id=rid, on="1", back=f"/p/{a.pid}")
    got = page(b, f"/p/{a.pid}")
    assert "FAKE 보일 일" in got and "FAKE 보일 결정" in got and "FAKE 숨길 일" not in got
    b.cli("sync")
    got = b.hook("SessionStart", "n1", source="startup")
    assert "FAKE 보일 일" in got and "FAKE 숨길 일" not in got
    a.post("/open", kind="record", id=rid, on="0", back="/")
    b.cli("sync")
    assert "FAKE 보일" not in page(b, f"/p/{a.pid}") + b.hook("SessionStart", "n2", source="startup")


@real
@pytest.mark.parametrize("which", ["claude", "copilot", "pi"])
def test_real_tools_are_asked_to_sum_up(server, pcs, tmp_path, llm, which):  # noqa: F811
    """표지 없이 끝내려 하면 진짜 도구가 훅의 부탁을 모델에게 되돌리고, 그 답이 요약에 담긴다. 가짜 모델은 부탁을 늘 따른다."""
    from test_pi import PI, Pi
    a, *_ = pcs
    port, log = llm
    ps = which == "copilot" and os.name == "nt"                  # 윈도우의 Copilot 에는 bash 도구가 없고 powershell 이 있다
    tool = "Bash" if which == "claude" else "powershell" if ps else "bash"
    make = "1..3 | ForEach-Object { 'FAKE' > \"f$_.py\" }" if ps else "for i in 1 2 3; do echo FAKE > f$i.py; done"
    ask = "FAKE 셋을 만들어 줘 " + call(tool, command=make + "; git add -A; git commit -qm 'FAKE 셋을 더함'", description="x")
    git(a.root, "config", "user.email", "noone@example.invalid")
    if which == "pi":
        if not PI:
            pytest.skip("pi 가 없음")
        pi = Pi(tmp_path / "a", port, a.root)
        a.env["PI_CODING_AGENT_DIR"] = str(pi.agent)
        a.cli("init", "--pi")
        pi.env = {**pi.env, "SHARE_INFO_HOME": str(a.home)}
        pi("-p", ask)
    else:
        say(which, a, hooked(a, tmp_path / "a", server, port), ask)
    seen = lambda: a.mcp("project_open", project=f"P-{a.pid}")["notes"].get("recent_sessions") or []  # noqa: E731
    a.wait(lambda: (a.cli("sync"), seen())[1])
    assert "업무 이력에 남을 정리가" in text(requests(log)[-1])
    x, = seen()
    assert x["title"] == "FAKE 부탁받고 정리함" and "FAKE 파일을 셋으로 나눈다" in x["decisions"][0] and x["remaining"] == ["FAKE 큰 자료로 보기"] and "FAKE 셋을 더함" in x["commits"][0]


@real
def test_three_real_tools_leave_and_receive_history(server, pcs, tmp_path, llm):  # noqa: F811
    """도구를 부르거나 번호를 적지 않는다. 진짜 도구가 훅을 부르는 것만으로 모이고 이어진다."""
    from test_pi import PI, Pi
    a, a2, _ = pcs
    port, log = llm
    P = f"P-{a.pid}"
    for who in (a, a2):                                          # 도구의 홈이 비어 있어 저장소에 적는다
        git(who.root, "config", "user.email", "noone@example.invalid")

    def commit(who, name, tool, **kw):
        return call(tool, command=f"echo FAKE > {name}; git add {name}; git commit -qm 'FAKE {name} 를 더함'", **kw)

    def told(title):
        a.wait(lambda: any(x.get("title") == title for x in a.mcp("project_open", project=P)["notes"].get("recent_sessions") or []))
        return next(x for x in a.mcp("project_open", project=P)["notes"]["recent_sessions"] if x["title"] == title)
    say("claude", a, hooked(a, tmp_path / "a", server, port), "FAKE요청원문 " + commit(a, "one.txt", "Bash", description="x") + "[[say 한 일: FAKE 클로드가 한 일\n정한 것: FAKE 큐는 하나만 둔다\n이유: FAKE 순서가 섞여서]]")
    x = told("FAKE 클로드가 한 일")
    assert x["ai"].startswith("claude-code") and "FAKE one.txt 를 더함" in x["commits"][0] and "FAKE 큐는 하나만 둔다" in x["decisions"][0]
    a2.cli("sync")
    n = len(requests(log))
    say("copilot", a2, hooked(a2, tmp_path / "a2", server, port), "FAKE 이어서 " + commit(a2, "two.txt", "powershell" if os.name == "nt" else "bash", description="x") + "[[say 한 일: FAKE 코파일럿이 한 일\n남은 일: FAKE 셋째 보기]]")
    assert "FAKE 클로드가 한 일" in text(requests(log)[n:][0])                                  # 세션을 열 때 받는다
    x = told("FAKE 코파일럿이 한 일")
    assert "copilot" in x["ai"] and "two.txt" in x["commits"][0] and x["remaining"] == ["FAKE 셋째 보기"]
    if not PI:
        pytest.skip("Claude Code 와 Copilot 까지 봤고, pi 가 없음")
    pi = Pi(tmp_path / "a", port, a.root)
    a.env["PI_CODING_AGENT_DIR"] = str(pi.agent)
    a.cli("init", "--pi")
    a.cli("sync")
    pi.env = {**pi.env, "SHARE_INFO_HOME": str(a.home)}
    n = len(requests(log))
    pi("-p", "FAKE 큐는 순서가 어떻게 되지 " + commit(a, "three.txt", "bash") + "[[say 한 일: FAKE 파이가 한 일]]")
    got = text(requests(log)[n:][0])
    assert "FAKE 코파일럿이 한 일" in got and "FAKE 큐는 하나만 둔다" in got
    x = told("FAKE 파이가 한 일")
    assert x["ai"].startswith("pi") and "three.txt" in x["commits"][0]
    assert not any("FAKE요청원문".encode() in b for b in server.line.bodies) and not (a.home / "errors.log").exists()
    got = a.cli("why", "큐는 하나만")
    assert "FAKE 순서가 섞여서" in got and "Claude Code" in got
