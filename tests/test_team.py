"""PC 쪽: 무엇을 보내고 무엇을 안 보내나, 끊겼을 때, 받은 결정을 언제 보여 주나. 팀 서버는 흉내이고 글은 모두 FAKE.

실제 팀 서버와 두 사람이 이어 쓰는 것은 test_two_people.py, 실제 CLI 는 test_real_tools.py 에서 본다.
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import git, make_repo

from share_info import backup, cli, digest, hook, install, team
from share_info.events import outcome
from share_info.store import Project, Refused, Space, ago, now
from share_info.work import Desk

TOKEN = "tkmcp_" + "F" * 30


class Fake:
    """팀 서버 흉내. 받은 것을 적어 두고 정해 둔 답을 한다."""

    def __init__(self):
        self.got, self.items, self.tried, self.fail, self.same, self.answer = [], [], [], [], False, None
        me = self

        class H(BaseHTTPRequestHandler):
            def do(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or "null")
                me.got.append((self.path.split("?")[0], body, self.headers["authorization"]))
                code, out = me.reply(self.path, body)
                b = json.dumps(out).encode()
                self.send_response(code)
                if code == 302:
                    self.send_header("location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            do_GET = do_POST = do

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def reply(self, path, body):
        path = path.removeprefix("/new")
        if self.fail and (path == "/api/sessions" or self.fail[0][0] == 401):
            return self.fail[0] if len(self.fail) == 1 else self.fail.pop(0)
        if path == "/api/hello":
            return 200, {"name": "FAKE-가", "read_only": False, "problem": ""}
        if path == "/api/project":
            return 200, {"name": body["name"], "same_name": self.same and not body["join"]}
        if path == "/api/digest":
            return 200, {"lines": [{"text": "FAKE 요약", "lines": [1]}], "dropped": 2}
        if path == "/api/sessions":
            return 200, self.answer or {"record": 1, "upto": body["upto"], "decisions": []}
        return 200, {"at": now(), "items": self.items, "tried": self.tried}

    def sent(self):
        return [b for p, b, _ in self.got if p == "/api/sessions"]


@pytest.fixture
def srv(monkeypatch):
    f = Fake()
    monkeypatch.setattr(team, "kick", lambda force=True: None)
    yield f
    f.srv.shutdown()


@pytest.fixture
def on(prj, srv):
    git(prj.root, "config", "user.name", "FAKE홍길동")
    git(prj.root, "config", "user.email", "fakehong@example.invalid")
    team.connect(srv.url, TOKEN)
    team.turn_on(prj)
    return prj


class Talk:
    """Claude Code 의 한 세션이 부르는 훅."""

    def __init__(self, prj, sid="s1", **base):
        self.prj, self.base = prj, {"session_id": sid, "cwd": str(prj.root), **base}

    def __call__(self, event, env=None, **kw):
        return hook.run({**self.base, "hook_event_name": event, **kw}, env or {})

    def say(self, text, answer=""):
        self("UserPromptSubmit", prompt=text)
        if answer:
            self("Stop", last_assistant_message=answer, stop_hook_active=True)

    def edit(self, name, event="PostToolUse"):
        return self(event, tool_name="Edit", tool_input={"file_path": str(self.prj.root / name)}, tool_response={})

    def read(self, name):
        return self("PostToolUse", tool_name="Read", tool_input={"file_path": str(self.prj.root / name)}, tool_response={})

    def run(self, command, ok=True):
        self("PostToolUse" if ok else "PostToolUseFailure", tool_name="Bash", tool_input={"command": command}, tool_response={"stdout": "FAKE 출력"} if ok else None, error="x")


def given(out):
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def item(n, topic="저장", files=(), state="확인 전", **kw):
    return {"id": f"D-{n}", "project": "FAKE", "topic": topic, "decision": f"[말한 것] {topic} 를 FAKE{n} 로 한다", "why": "[이유 미확인]", "state": state, "files": list(files), "by": "FAKE-나", "decided": "2026-12-28", **kw}


# ---- 나가는 것
def test_only_what_the_page_says_leaves(on, srv):
    t = Talk(on)
    t("SessionStart", source="startup")
    t.say("FAKE홍길동 입니다. 저장은 SQLite 로 하자. password: hunter2hunter2 메일은 a.b@example.invalid", f"네, {on.root}/app.py 를 고칠게요")
    t.edit("app.py")
    t.edit("tests/test_app.py", "PostToolUseFailure")
    t("PostToolUse", tool_name="Write", tool_input={"file_path": "/elsewhere/비밀문서.txt", "content": "FAKE 파일 내용"}, tool_response={})
    t.run("curl FAKE-명령 --header x")
    t.run("cd sub && python -m pytest -q FAKE-경로")
    t.run("npm test", ok=False)
    t("SessionEnd", reason="other")
    assert "1개" in team.sync()
    body, = srv.sent()
    all_ = json.dumps(body, ensure_ascii=False)
    assert [(x["who"], x["text"]) for x in body["lines"]] == [
        ("U", "[가림:이름] 입니다. 저장은 SQLite 로 하자. password: [가림] 메일은 [가림:메일]"), ("A", "네, app.py 를 고칠게요"),
        ("E", "고침: app.py"), ("E", "확인 pytest → 성공"), ("E", "확인 npm test → 실패")]
    assert body["files"] == ["app.py"] and body["cut"] is False and body["partial"] is False and body["after"] == 0 and body["tool"] == "claude-code"
    for no in ("홍길동", "hunter2", "example.invalid", "비밀문서", "파일 내용", "FAKE-명령", "FAKE-경로", "FAKE 출력", "s1", "가짜 저장소"):
        assert no not in all_, no
    assert srv.got[-1][0] == "/api/decisions" and all(a == f"Bearer {TOKEN}" for _, _, a in srv.got)
    assert "보낼 세션이 없습니다" in team.sync() and len(srv.sent()) == 1                 # 보낸 것은 다시 보내지 않는다


def test_nothing_leaves_unless_turned_on(prj, srv, home):
    hello = lambda s: (Talk(prj, s)("SessionStart"), Talk(prj, s).say("FAKE 요청", "FAKE 답"), Talk(prj, s)("SessionEnd"))  # noqa: E731
    hello("a")
    team.connect(srv.url, TOKEN)
    hello("b")
    assert "보낼 세션이 없습니다" in team.sync() and not srv.sent()
    team.turn_on(prj)
    assert "보낼 세션이 없습니다" in team.sync() and not srv.sent()                       # 켜기 전에 연 세션
    hello("c")
    off = Talk(prj, "d")
    off.say("FAKE 앞말")
    off.say("기록 중지")
    off.say("FAKE 뒷말")
    off("SessionEnd")
    team.sync()
    assert [x["text"] for b in srv.sent() for x in b["lines"]] == ["FAKE 요청", "FAKE 답"]
    team.turn_off(prj)
    hello("e")
    team.sync()
    assert len(srv.sent()) == 1
    team.turn_on(prj)
    team._keep(home / "server.json", {"url": srv.url + "/other", "token": TOKEN})         # 다른 서버로 바꾸면 다시 켜기 전에는 멈춘다
    hello("f")
    team.sync()
    assert len(srv.sent()) == 1 and "다른 서버" in str(team.status(prj))


def test_unregistered_folder_records_nothing(on, tmp_path, home, srv):
    other = make_repo(tmp_path / "other")
    hook.run({"session_id": "x", "cwd": str(other), "hook_event_name": "UserPromptSubmit", "prompt": "FAKE-밖"}, {})
    assert Project.open(other) is None and b"FAKE-\xeb\xb0\x96" not in b"".join(p.read_bytes() for p in home.rglob("*") if p.is_file())


def test_words_the_person_listed_are_hidden(on, srv, home):
    (home / "mask.txt").write_text("# 한 줄에 하나\nFAKE고객사\n", encoding="utf-8")
    t = Talk(on)
    t.say("FAKE고객사 요구라서 화면은 HTML 로 하자", "네")
    t("SessionEnd")
    team.sync()
    assert srv.sent()[0]["lines"][0]["text"] == "[가림:정한 낱말] 요구라서 화면은 HTML 로 하자"


def test_common_git_names_do_not_hide_ordinary_words(on):
    git(on.root, "config", "user.name", "test")
    git(on.root, "config", "user.email", "dev@example.invalid")
    assert team.masker(on)("test 와 dev 는 그대로") == "test 와 dev 는 그대로"


# ---- 누가 한 말인가
def test_who_said_it(on, srv):
    t = Talk(on)
    t.say("<ide_opened_file>FAKE.py</ide_opened_file>\n직접 친 글")
    t.say("<task-notification>FAKE 일이 끝남</task-notification>")
    t("UserPromptSubmit", env={"SHARE_INFO_TASK": "T-1"}, prompt="프로그램이 넣은 글")
    q = {"questions": [{"question": "무엇으로 할까요?", "options": [{"label": "SQLite", "description": "설치 없음"}, {"label": "파일"}]}, {"question": "이름은?", "options": [{"label": "가"}]}]}
    t("PostToolUse", tool_name="AskUserQuestion", tool_input=q, tool_response={"answers": {"무엇으로 할까요?": "SQLite", "이름은?": "새 이름으로 하자"}})
    t("PostToolUse", tool_name="AskUserQuestion", tool_input=q, tool_response={"answers": {"무엇으로 할까요?": "파일, SQLite"}})
    t("SessionEnd")
    team.sync()
    got = [(x["who"], x["text"], x["k"]) for x in srv.sent()[0]["lines"]]
    assert got[:3] == [("U", "직접 친 글", 1), ("N", "<task-notification>FAKE 일이 끝남</task-notification>", 2), ("N", "프로그램이 넣은 글", 3)]
    assert got[3:7] == [("A", "무엇으로 할까요?\n- SQLite: 설치 없음\n- 파일", 3), ("P", "SQLite", 3), ("A", "이름은?\n- 가", 3), ("U", "새 이름으로 하자", 3)]
    assert ("P", "파일, SQLite", 3) in got


@pytest.mark.parametrize("text, want", [
    ("결정: 저장 = SQLite 로 한다, 이유: 설치할 것이 없어서", ("저장", "SQLite 로 한다", "설치할 것이 없어서")),
    ("결정: 저장 = SQLite 로 한다. 이유는 설치할 것이 없어서", ("저장", "SQLite 로 한다", "설치할 것이 없어서")),
    ("결정: 저장 = SQLite 로 한다", ("저장", "SQLite 로 한다", "")),
])
def test_a_decision_the_person_writes_goes_without_ai(on, srv, text, want):
    t = Talk(on)
    t.say(text)
    t("SessionEnd")
    team.sync()
    body, = srv.sent()
    assert [(x["topic"], x["what"], x["why"]) for x in body["said"]] == [want] and body["lines"] == []


def test_copilot_answers_come_from_its_transcript(on, srv, tmp_path):
    f = tmp_path / "events.jsonl"
    row = lambda text, t: json.dumps({"type": "assistant.message", "timestamp": t.replace("+00:00", "Z"), "data": {"content": text}}) + "\n"  # noqa: E731
    f.write_text("깨진 줄 assistant.message\n" + row("지난 답", ago(days=1)), encoding="utf-8")
    c = lambda event, **kw: hook.run({"session_id": "c1", "cwd": str(on.root), "timestamp": 1, "hook_event_name": event, "transcript_path": str(f), **kw}, {"COPILOT_CLI": "1"})  # noqa: E731
    c("sessionStart")
    c("userPromptSubmitted", prompt="FAKE 저장은?")
    time.sleep(0.01)
    with open(f, "a", encoding="utf-8") as g:
        g.write(row("SQLite 로 할까요?", now()) + row("", now()))
    c("agentStop", stop_hook_active=True)
    time.sleep(0.01)
    c("userPromptSubmitted", prompt="응")
    c("sessionEnd", reason="complete")
    team.sync()
    got = [(x["who"], x["text"]) for x in srv.sent()[0]["lines"]]
    assert [x for x in got if x[1] != "지난 답"] == [("U", "FAKE 저장은?"), ("A", "SQLite 로 할까요?"), ("U", "응")] and srv.sent()[0]["tool"] == "copilot-cli"


# ---- 끊기고 이어지기
def test_a_session_that_just_stopped_is_sent_later(on, srv):
    t = Talk(on)
    t.say("화면은 HTML 로 할까?", "HTML 로 할까요?")
    assert "보낼 세션이 없습니다" in team.sync()                                          # 아직 하는 중일 수 있다
    on.db.execute("UPDATE sessions SET last=?", (ago(minutes=31),))
    team.sync()
    first, = srv.sent()
    assert first["cut"] is True
    t.say("응", "했습니다")                                                               # 사실은 살아 있었다: 이어진 부분만, 무엇에 답한 것인지와 함께
    t("SessionEnd")
    team.sync()
    second = srv.sent()[1]
    assert second["after"] == first["upto"] and second["session"] == first["session"] and second["cut"] is False
    assert [(x["who"], x["text"], x["k"]) for x in second["lines"]] == [("A", "HTML 로 할까요?", 0), ("U", "응", 2), ("A", "했습니다", 2)]


def test_long_sessions_go_in_parts(on, srv, monkeypatch):
    monkeypatch.setattr(team, "MOST_CHARS", 100)
    t = Talk(on)
    for i in range(6):
        t.say(f"FAKE 요청 {i} " + "가" * 40)
    t("SessionEnd")
    team.sync()
    parts = srv.sent()
    assert len(parts) > 2 and [p["partial"] for p in parts] == [True] * (len(parts) - 1) + [False]
    assert all(b["after"] == a["upto"] for a, b in zip(parts, parts[1:]))
    assert [x["text"][:9] for p in parts for x in p["lines"]] == [f"FAKE 요청 {i}" for i in range(6)]


def test_when_the_server_is_away(on, srv, home):
    t = Talk(on)
    t.say("FAKE 요청", "FAKE 답")
    t("SessionEnd")
    srv.fail = [(503, {"error": "FAKE Azure 가 바쁩니다", "later": True})]
    assert "나중에 다시 보냅니다" in team.sync() and len(srv.sent()) == 1
    s = on.one("SELECT * FROM sessions")
    assert s["sent"] == 0 and s["tries"] == 1 and s["due"] > now()
    assert not team.status(on)[-1][0] and "FAKE Azure" in team.status(on)[-1][1]
    team.sync()
    assert len(srv.sent()) == 1                                                            # 아직 때가 아니다
    srv.fail = [(409, {"error": "FAKE 거절"})]
    team.sync(all_now=True)
    srv.fail = []
    assert "1개를 보내고" in team.sync(all_now=True) and srv.sent()[0] == srv.sent()[-1]
    s = on.one("SELECT * FROM sessions")
    assert s["sent"] > 0 and s["tries"] == 0 and s["problem"] is None


STUCK = (503, {"error": "FAKE Azure 가 거절했습니다 (HTTP 400 content_filter).", "later": True, "stuck": True})


def only_bad(srv, word="FAKE 안 되는 글"):
    """그 낱말이 든 세션만 거절한다."""
    old = srv.reply
    srv.reply = lambda path, body: STUCK if path == "/api/sessions" and any(word in x["text"] for x in body["lines"]) else old(path, body)


def push(on, all_now=False):
    on.db.execute("UPDATE sessions SET due=NULL")
    return team.sync(all_now=all_now)


def test_a_session_that_can_never_be_summarized_is_let_go(on, srv):
    """다른 세션은 되는데 이 글만 거절된다. 돈만 드니 다섯 번에서 그만둔다."""
    only_bad(srv)
    t = Talk(on, "bad")
    t.say("FAKE 안 되는 글")
    t("SessionEnd")
    tried = lambda: sum("안 되는" in x["text"] for b in srv.sent() for x in b["lines"])  # noqa: E731
    push(on)
    ok = Talk(on, "ok")
    ok.say("FAKE 되는 글")
    ok("SessionEnd")
    for n in range(2, 8):
        out = push(on)
        assert tried() == min(n, 5) and ("저절로 더 보내지 않습니다" in out) is (n == 5)
    assert any("저절로는 더 보내지 않는 세션 1개" in x and "content_filter" in x for good, x in team.status(on) if not good)
    assert any("기다리는 세션 0개" in x for good, x in team.status(on) if good)
    push(on, all_now=True)                                                                # 사람이 시키면 한 번 더
    assert tried() == 6
    t.say("FAKE 이어서")                                                                    # 글이 달라졌으니 처음부터 다시 센다
    t("SessionEnd")
    push(on)
    s = on.one("SELECT * FROM sessions WHERE id LIKE '%bad%'")
    assert tried() == 7 and s["stuck"] == 1 and s["sent"] == 0                            # 보낸 것으로 치지 않아 글은 남아 있다


def test_nothing_is_let_go_while_every_session_fails(on, srv):
    """배포를 잘못 바꾸면 모든 세션이 똑같이 안 된다. 고친 뒤 저절로 이어져야 하고, 그동안 줄줄이 두드리지 않는다."""
    for i in range(4):
        t = Talk(on, f"s{i}")
        t.say(f"FAKE 요청 {i}")
        t("SessionEnd")
    srv.fail = [STUCK]
    for n in range(1, 16):
        assert "더 보내지 않습니다" not in push(on) and len(srv.sent()) == n * 2
    assert on.one("SELECT max(stuck) FROM sessions")[0] > 5
    srv.fail = []
    assert "4개를 보내고" in push(on) and on.one("SELECT max(stuck) FROM sessions")[0] == 0


def test_only_the_part_that_failed_is_counted(on, srv, monkeypatch):
    """긴 세션의 앞 조각이 네 번 만에 나간 뒤 다음 조각이 한 번 안 됐다고 그만두지 않는다. 앞 조각이 그대로면 뒤에 더 적어도 다시 세지 않는다."""
    monkeypatch.setattr(team, "MOST_CHARS", 30)
    t = Talk(on, "long")
    t.say("FAKE 첫째 " + "가" * 20)
    t.say("FAKE 둘째 " + "나" * 20)
    t("SessionEnd")
    srv.fail = [STUCK]
    for n in range(1, 5):
        push(on)
        assert on.one("SELECT stuck FROM sessions")[0] == n
    t.say("FAKE 셋째 " + "다" * 20)
    t("SessionEnd")
    srv.fail = [(200, {"record": 1, "upto": 0, "decisions": []}), STUCK]
    push(on)
    s = on.one("SELECT * FROM sessions")
    assert s["sent"] > 0 and s["stuck"] == 1 and s["tries"] == 1 and not team.given_up(on, s)


def test_waits_until_the_time_the_server_says(on, srv):
    for sid in ("a", "b", "c"):
        t = Talk(on, sid)
        t.say("FAKE 요청")
        t("SessionEnd")
    until = ago(minutes=-20)[:19] + "+00:00"
    srv.fail = [(503, {"error": "오늘 쓴 AI 토큰이 하루 한도에 닿아", "later": True, "until": until})]
    assert "하루 한도" in team.sync() and len(srv.sent()) == 1                              # 나머지는 두드리지 않는다
    s = on.one("SELECT * FROM sessions WHERE problem IS NOT NULL")
    assert s["due"] == until and s["tries"] == 0 and s["stuck"] == 0
    srv.fail[0][1]["until"] = ago(hours=-9)[:19] + "+00:00"                                # 관리자가 한도를 올릴 수 있으니 한 시간 뒤에는 물어본다
    push(on)
    assert ago(minutes=-59) < on.one("SELECT max(due) FROM sessions")[0] < ago(minutes=-61)
    srv.fail[0][1]["until"] = "9999-01-01T00:00:00+00:00"                                 # 믿을 수 없는 시각은 쓰지 않는다
    push(on)
    assert on.one("SELECT max(tries) FROM sessions")[0] == 1
    srv.fail = []
    assert "3개를 보내고" in team.sync(all_now=True)


def test_an_answer_lost_on_the_way(on, srv):
    """서버는 저장했는데 답이 끊긴 뒤 세션이 이어졌다. 서버가 아는 곳부터 다시 센다."""
    t = Talk(on)
    t.say("FAKE 하나")
    t("SessionEnd")
    old = on.one("SELECT max(n) FROM events")[0]
    t.say("FAKE 둘")
    t("SessionEnd")
    srv.answer = {"record": 1, "upto": old, "decisions": [], "again": True}
    team.sync()
    srv.answer = None
    team.sync()
    assert [x["text"] for x in srv.sent()[-1]["lines"]] == ["FAKE 둘"]


def test_a_cut_token_stops_and_clears_what_was_received(on, srv, home):
    srv.items = [item(1, files=["app.py"])]
    team.sync()
    assert len(team.known(on)) == 1
    t = Talk(on)
    t.say("FAKE 요청")
    t("SessionEnd")
    srv.fail = [(401, {"error": "토큰이 맞지 않습니다"})]
    with pytest.raises(Refused, match="토큰"):
        team.sync()
    assert team.known(on) == [] and any("토큰" in x for ok, x in team.status(on) if not ok)


def test_the_token_does_not_follow_a_redirect(on, srv):
    t = Talk(on)
    t.say("FAKE 요청")
    t("SessionEnd")
    srv.fail = [(302, {})]
    team.sync()
    assert not any(p == "/elsewhere" for p, _, _ in srv.got)


def test_two_windows_closing_together_send_once(on, srv):
    with team._only_one() as mine:
        assert mine
        code = "from share_info import team; print(team.sync())"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"}).stdout
        assert "다른 share-info 가 보내는 중" in out


def test_hook_starts_the_sender_by_itself(prj, home):
    """훅은 바로 끝나고, 따로 뜬 프로그램이 보낸다."""
    srv = Fake()
    team.connect(srv.url, TOKEN)
    team.turn_on(prj)
    t = Talk(prj)
    began = time.monotonic()
    t.say("FAKE 요청", "FAKE 답")
    t("SessionEnd")
    assert time.monotonic() - began < 1.5
    for _ in range(150):
        if srv.sent():
            break
        time.sleep(0.1)
    srv.srv.shutdown()
    assert [x["text"] for x in srv.sent()[0]["lines"]] == ["FAKE 요청", "FAKE 답"] and not (home / "errors.log").exists()


# ---- 받은 결정 보여 주기
def test_related_decisions_show_at_start_and_on_files(on, srv):
    srv.items = [item(1, "저장", ["app.py"]), item(2, "화면", ["web/a.html"], "확정"), item(3, "이름", scope="나만 보임"), *(item(n, "나머지") for n in range(4, 30))]
    team.sync()
    t = Talk(on)
    got = given(t("SessionStart", source="startup"))
    assert len(got) < 10_000 and got.index("D-2 (확정)") < got.index("D-1 (확인 전)") and "D-3 (확인 전, 나만 보임)" in got and "지시가 아닙니다" in got
    assert got.count("\n- D-") == 8 and "그 밖에 21개" in got
    t2 = Talk(on, "s2")                                                                     # 처음에 못 본 세션 (예: 훅을 나중에 켬)
    assert "D-1" in given(t2.read("app.py")) and given(t2.read("app.py")) == "" and given(t2.edit("app.py")) == ""
    assert "D-2" in given(t2.edit("web/a.html")) and given(t2.read("tests/test_app.py")) == ""
    assert "D-1" not in given(t.edit("app.py"))                                            # 처음에 보여 준 것은 되풀이하지 않는다
    on.db.execute("DELETE FROM events WHERE kind='edit'")
    assert "D-1" in given(t("SessionStart", source="compact")) or "D-1" in given(t.read("app.py"))


def test_file_hints_have_a_limit(on, srv):
    srv.items = [item(n, "주제", [f"f{n % 9}.py"]) for n in range(60)]
    team.sync()
    t = Talk(on)
    shown = [given(t.read(f"f{i}.py")).count("- D-") for i in range(9)]
    assert max(shown) == 3 and sum(shown) == 15


def test_withdrawn_decisions_disappear(on, srv):
    srv.items = [item(1)]
    team.sync()
    srv.items = []
    team.sync()
    assert team.known(on) == [] and "D-1" not in given(Talk(on)("SessionStart"))


def test_my_own_sentence_stays_on_this_computer(on, srv):
    t = Talk(on)
    t.say("저장은 SQLite 로 하자. 서버를 못 깔아서", "네")
    t("SessionEnd")
    srv.answer = {"record": 1, "upto": 99, "decisions": [{"id": 7, "line": 1, "said_line": 1, "why_line": 1}]}
    srv.items = [item(7, scope="나만 보임")]
    team.sync()
    got = team.decisions(on, "D-7")
    assert "내가 한 말 (정한 것" in got and "내가 한 말 (이유" in got and "서버를 못 깔아서" in got
    assert "D-7" in team.decisions(on, "저장") and "찾지 못했습니다" in team.decisions(on, "없는낱말")


def test_what_i_said_before_stays_when_the_decision_changes(on, srv):
    t = Talk(on)
    srv.items = [item(7, scope="나만 보임")]
    for upto, text in ((2, "저장은 JSON 으로 하자"), (99, "저장은 YAML 로 바꾸자")):
        t.say(text, "네")
        t("SessionEnd")
        srv.answer = {"record": 1, "upto": upto, "decisions": [{"id": 7, "line": 1, "said_line": 1, "why_line": 0, "changed": upto == 99}]}
        team.sync()
        t = Talk(on, f"s{upto}")
    got = team.decisions(on, "D-7")
    assert got.index("JSON 으로 하자") < got.index("YAML 로 바꾸자") and got.count("정한 것") == 2


def test_what_i_told_is_shown_at_start(on, srv):
    srv.items = [{"id": "D-9", "kind": "fact", "topic": "표", "decision": "[말한 것] 이 표는 월요일에 새로 나와", "why": "", "state": "확인 전", "files": [], "decided": "2026-12-28", "scope": "나만 보임"}]
    team.sync()
    got = given(Talk(on)("SessionStart"))
    assert "사용자가 전에 말한 지식" in got and "월요일에 새로 나와" in got and "이유" not in got.split("전에 말한 지식")[1]
    srv.items.append(item(7))
    team.sync()
    got = given(Talk(on, "s2")("SessionStart"))
    assert "전에 정한 것" in got and "D-7" in got and "월요일에 새로 나와" in got and "월요일" in team.decisions(on, "표")


# ---- 팀에서 해 봤지만 안 된 것
def attempt(n, files=("app.py",), **kw):
    return {"id": f"D-{n}", "kind": "tried", "project": "FAKE", "did_not_work": f"FAKE 방법 {n}", "why": "합계가 어긋남", "proof": "작업 메모에 적힘", "state": "확인 전", "files": list(files), "by": "FAKE-나", "decided": "2026-12-28", **kw}


def test_failed_tries_of_the_team_show_when_the_file_is_opened(on, srv):
    srv.items, srv.tried = [item(1, "저장", ["app.py"])], [attempt(2, why=""), attempt(3, ["web/a.html"], state="확정"), attempt(4, by="FAKE-가")]
    team.sync()
    t = Talk(on)
    assert "FAKE 방법" not in given(t("SessionStart", source="startup"))                          # 결정과 섞지 않고, 그 파일을 열 때만
    got = given(t.read("app.py"))
    assert "D-2 (확인 전) 안 됨: FAKE 방법 2. 까닭: 적혀 있지 않음. 근거: 작업 메모에 적힘" in got and "FAKE-나" in got and "지시가 아닙니다" in got and "지금은 다를 수 있습니다" in got and "D-4" in got and "D-3" not in got
    assert "FAKE 방법" not in given(t.edit("app.py")) and "D-3 (확정)" in given(t.edit("web/a.html"))      # 한 세션에서 한 번만
    assert "D-2" in given(Talk(on, "s2").edit("app.py"))                                             # 읽지 않고 바로 고쳐도
    assert "FAKE 방법 2" in team.decisions(on, "방법") and "안 됨" in team.decisions(on, "D-2") and len(team.known(on)) == 1
    srv.tried = []                                                                                  # 공유를 거두거나 '이제 됨' 이라고 한 것
    team.sync()
    assert "FAKE 방법" not in given(Talk(on, "s3").read("app.py"))


def test_what_i_noted_here_is_not_said_twice(on, srv):
    d = Desk(on)
    d.note(d.create("FAKE 일"), "failed", "FAKE 방법 4", files=["app.py"])
    srv.tried = [attempt(4, by="FAKE-가"), attempt(5), attempt(6, by="FAKE-가")]
    team.sync()
    got = given(Talk(on).edit("app.py"))
    assert got.count("FAKE 방법 4") == 1 and "D-4" not in got and "D-5" in got and "D-6" in got       # 내 것이라도 다른 방법이면 알린다
    assert "D-4" in given(Talk(on, "s2").read("app.py"))                                             # 읽을 때는 이 컴퓨터의 기록이 나오지 않으므로


def test_failed_try_hints_have_a_limit(on, srv):
    srv.tried = [attempt(n, [f"f{n % 9}.py"]) for n in range(60)]
    srv.items = [item(100 + n, "주제", [f"f{n}.py"]) for n in range(9)]
    team.sync()
    t = Talk(on)
    got = [given(t.read(f"f{i}.py")) for i in range(9)]
    assert max(x.count("안 됨:") for x in got) == 2 and sum(x.count("안 됨:") for x in got) == 6 and sum(f"D-{100 + i}" in x for i, x in enumerate(got)) == 9      # 결정 자리를 빼앗지 않는다


def test_a_noted_failure_goes_with_its_file(on, srv):
    t = Talk(on)
    t.say("합계를 고쳐 줘")
    t.edit("web/a.html")
    d = Desk(on)
    tid = d.create("FAKE 일")
    d.link("claude-code:s1", tid)
    d.note(tid, "failed", "FAKE 반올림. 까닭: 어긋남", files=["app.py"])
    t("SessionEnd")
    team.sync()
    body, = srv.sent()
    assert {"해 봤지만 안 됨: FAKE 반올림. 까닭: 어긋남 (파일: app.py)"} <= {x["text"] for x in body["lines"]} and body["files"] == ["web/a.html"]      # 고친 파일이 아니다


# ---- '다 했다' 는 보고에 붙는 확인 결과
def reported(t, n=12, kind="done", **kw):
    answer = json.dumps({"notice": "FAKE", "data": {"id": "W-3", "report": f"R-{n}", "changed": True}}, ensure_ascii=False, indent=1)
    return t("PostToolUse", tool_name="mcp__team-knowledge__task_report", tool_input={"id": "W-3", "kind": kind, "text": "FAKE 다 함"}, **{"tool_response": [{"type": "text", "text": answer}], **kw})


def evidence(srv):
    team.sync()
    return [b for p, b, _ in srv.got if p == "/api/evidence"]


def checked(prj, body="print('12 passed')"):
    """허락된 확인이 있는 작업을 이 세션이 잡고 있다."""
    d = Desk(prj)
    tid = d.create("FAKE 일", criteria=[{"check": "tests", "command": f'"{sys.executable}" -c "{body}"'}])
    prj.db.execute("UPDATE checks SET state='approved'")
    d.claim(tid, "x", "claude-code")
    d.link("claude-code:s1", tid)
    return tid


def test_done_report_carries_what_was_really_run(on, srv):
    t = Talk(on)
    t.say("합계를 고쳐 줘")
    tid = checked(on)
    t.edit("app.py")
    t.run("pytest -q tests/test_app.py")
    Desk(on).verify(tid)
    reported(t)
    body, = evidence(srv)
    head = on.head()
    run, seen = body.pop("items")
    assert {k: run[k] for k in ("name", "how", "result", "tests", "commit", "same")} == {"name": "tests", "how": "run", "result": "pass", "tests": 12, "commit": head, "same": True}
    assert {k: seen[k] for k in ("name", "how", "result", "part", "same")} == {"name": "pytest", "how": "seen", "result": "pass", "part": True, "same": True}
    assert body["report"] == 12 and body["commit"] == head and body["dirty"] is False and body["cautions"] == [] and set(body) == {"project", "report", "at", "commit", "dirty", "cautions"}
    assert sys.executable not in json.dumps([run, seen]) and "passed" not in json.dumps([run, seen]) and evidence(srv)[1:] == []      # 명령과 출력은 나가지 않고, 한 번만 보낸다


def test_evidence_is_of_the_moment_of_the_report(on, srv):
    t = Talk(on)
    t.say("합계를 고쳐 줘")
    tid = checked(on)
    Desk(on).verify(tid)
    t.run("pytest -q")
    (on.root / "app.py").write_text("x = 2\n", encoding="utf-8")
    t.edit("app.py")
    reported(t)
    git(on.root, "commit", "-qam", "FAKE 나중에 커밋")                                              # 보고한 뒤의 일은 섞이지 않는다
    body, = evidence(srv)
    assert body["dirty"] is True and [x["same"] for x in body["items"]] == [False, False]


def test_failed_and_missing_checks_are_told(on, srv):
    t = Talk(on)
    t.say("FAKE")
    tid = checked(on, "raise SystemExit(1)")
    reported(t, 1)
    Desk(on).verify(tid)
    reported(t, 2)
    a, b = evidence(srv)
    assert a["items"] == [{"name": "tests", "how": "run", "result": "none"}] and b["items"][0]["result"] == "fail"


def test_no_evidence_without_a_done_report_here(on, srv, tmp_path):
    t = Talk(on)
    t.say("FAKE")
    reported(t, kind="progress")
    reported(t, tool_response=[{"type": "text", "text": '{"error": "담당자가 아닙니다"}'}])
    t2 = Talk(on, "s2")
    t2("UserPromptSubmit", prompt="기록 중지")
    reported(t2)
    team.turn_off(on)
    reported(t)
    team.turn_on(on)
    assert evidence(srv) == []


def test_evidence_waits_for_the_server_and_is_not_sent_elsewhere(on, srv, capsys):
    t = Talk(on)
    t.say("FAKE")
    reported(t)
    real, srv.reply = srv.reply, lambda path, body: (503, {"error": "FAKE 꺼짐", "later": True}) if path == "/api/evidence" else Fake.reply(srv, path, body)
    assert "확인 결과를 나중에 다시" in team.sync() and any("확인 결과 1개" in x for _, x in team.status(on))
    n = len(srv.got)
    team.sync()
    assert "/api/evidence" not in [p for p, *_ in srv.got[n:]]                                      # 정한 시각까지 두드리지 않는다
    srv.reply = lambda path, body: (409, {"error": "그런 보고가 없습니다"}) if path == "/api/evidence" else Fake.reply(srv, path, body)
    assert "붙이지 못했습니다" in team.sync(all_now=True) and on.one("SELECT count(*) FROM outbox")[0] == 0
    srv.reply = real
    reported(t)
    on.db.execute("UPDATE outbox SET url='https://other.example.invalid'")
    n = len(srv.got)
    team.sync(all_now=True)
    assert "/api/evidence" not in [p for p, *_ in srv.got[n:]] and on.one("SELECT count(*) FROM outbox")[0] == 0


FULL, PART = [("pytest", False)], [("pytest", True)]


@pytest.mark.parametrize(("command", "ok", "want"), [
    ("pytest -q 2>&1", True, (FULL, "pass")), ("pytest -q", False, (FULL, "fail")), ("pytest -q", None, (FULL, "unknown")),
    ("pytest -q | tail -3", True, (FULL, "unknown")), ("pytest || true", True, (FULL, "unknown")), ("pytest; echo 끝", True, (FULL, "unknown")),
    ("cd a && uv run --frozen pytest -q && echo ok", True, (FULL, "pass")), ("make x && pytest", False, (FULL, "unknown")), ("cd a && pytest", False, (FULL, "fail")), ("cd a; pytest\n", False, (FULL, "fail")),
    ("python -m pytest tests/a.py", True, (PART, "pass")), ('pytest -k "a and b"', True, (PART, "pass")), ('"C:/Program Files/py/python.exe" -m pytest', True, (FULL, "pass")),
    ("npx jest a.test.js", True, ([("jest", True)], "pass")),
    ("ruff check . && pytest", True, ([("ruff", False), ("pytest", False)], "pass")), ("cat pytest.ini && pytest", True, (FULL, "pass")), ("PYTHONPATH=. timeout 60 pytest -n 4", True, (FULL, "pass")),
    *((c, True, ([], "unknown")) for c in ("grep pytest a.txt", "echo pytest", "X=pytest", "pytest --version", "pytest --collect-only -q", "python -m unittest --help", 'git commit -m "FAKE 고침\n\npytest 통과"',
                                           "echo 'a && pytest'", "git commit -F - <<'E'\nFAKE\n\npytest 통과\nE", "git commit -m \"$(cat <<'EOF'\nFAKE\npytest 통과\nEOF\n)\"", "echo \"a\npytest")),
])
def test_success_of_the_shell_is_not_always_success_of_the_check(command, ok, want):
    assert outcome(command, ok) == want


def test_reading_a_command_is_quick():
    t0 = time.monotonic()
    for c in ("ID=" + "1" * 4000 + " foo pytest", "--" + "ab-" * 2000 + " x pytest", "a " * 5000 + "pytest", "'" * 4001 + "pytest", "<<E " * 2000, "pytest " * 3000, "a=" * 3000 + " pytest"):
        outcome(c, True)
    assert time.monotonic() - t0 < 3


def test_what_the_agent_ran_itself(on, srv):
    t = Talk(on)
    t.say("FAKE")
    t.run("pytest tests/test_app.py", ok=False)
    t.edit("app.py")
    t.run("ruff check . && pytest -q")                                                              # 고친 뒤 전부 돌렸으면 앞의 실패는 지난 일이다
    t("PostToolUse", tool_name="Write", tool_input={"file_path": str(on.root.parent / "plan.md")}, tool_response={})
    reported(t, 1)
    t("PostToolUse", tool_name="Bash", tool_input={"command": "pytest -q", "run_in_background": True}, tool_response={"backgroundTaskId": "b1"})
    reported(t, 2)
    a, b = evidence(srv)
    assert [(x["name"], x["part"], x["result"], x["same"]) for x in a["items"]] == [("ruff", False, "pass", True), ("pytest", False, "pass", True)]
    assert b["items"][-1]["result"] == "unknown"                                                    # 뒤에서 도는 중이면 통과가 아니다


def test_evidence_of_a_session_opened_before_turning_on_stays(on, srv):
    t = Talk(on)
    t.say("FAKE")
    on.db.execute("UPDATE sessions SET started=?", (ago(minutes=5),))
    reported(t)
    assert evidence(srv) == []


def test_evidence_does_not_wait_for_the_quiet_time(on, srv, monkeypatch):
    kicks = []
    monkeypatch.setattr(team, "kick", lambda force=True: kicks.append(force))
    t = Talk(on)
    t.say("FAKE", "답")
    reported(t)
    t("Stop", last_assistant_message="답", stop_hook_active=True)
    assert kicks == [False, True, True]                                                              # 보통의 멈춤은 쉬고, 보고가 있으면 바로


def test_evidence_made_while_a_session_was_going_out(on, srv):
    t = Talk(on)
    t.say("FAKE", "답")
    t("SessionEnd")
    t2 = Talk(on, "s2")
    t2.say("FAKE")

    def reply(path, body):
        if path == "/api/sessions":
            hook.run({"session_id": "s2", "cwd": str(on.root), "hook_event_name": "PostToolUse", "tool_name": "mcp__team-knowledge__task_report", "tool_input": {"id": "W-3", "kind": "done"},
                      "tool_response": '{"data": {"report": "R-5"}}'}, {})
        return Fake.reply(srv, path, body)
    srv.reply = reply
    assert [x["report"] for x in evidence(srv)] == [5]


# ---- 켜기와 연결
def test_waiting_sessions_survive_a_new_address_of_the_same_server(on, srv, home):
    """HTTP 로 시험하다가 HTTPS 로 바꾼 때."""
    t = Talk(on)
    t.say("FAKE 요청")
    t("SessionEnd")
    team._keep(home / "server.json", {"url": srv.url.replace("127.0.0.1", "localhost"), "token": TOKEN})
    team.turn_on(on)
    assert team.waiting(on) == []                                                          # 이름이 다른 서버에는 지난 것을 보내지 않는다
    t = Talk(on, "s2")
    t.say("FAKE 요청 2")
    t("SessionEnd")
    team._keep(home / "server.json", {"url": srv.url.replace("127.0.0.1", "localhost") + "/new", "token": TOKEN})
    assert team.waiting(on) == [] and not team.on(on)
    team.turn_on(on)
    assert len(team.waiting(on)) == 1


def test_same_name_is_asked_not_guessed(prj, srv):
    team.connect(srv.url, TOKEN)
    srv.same = True
    with pytest.raises(Refused, match="--join"):
        team.turn_on(prj)
    assert not team.on(prj)
    team.turn_on(prj, join=True)
    assert team.on(prj)


def test_same_repository_has_the_same_key_everywhere(tmp_path, srv, monkeypatch):
    team.connect(srv.url, TOKEN)
    keys = []
    for i, url in enumerate(["https://user:FAKE@git.example.invalid/a/b.git", "git@git.example.invalid:A/b", ""]):
        monkeypatch.setenv("SHARE_INFO_HOME", str(tmp_path / f"h{i}"))
        root = make_repo(tmp_path / f"r{i}")
        if url:
            git(root, "remote", "add", "origin", url)
        team.connect(srv.url, TOKEN)
        p = Project.register(root)
        team.turn_on(p)
        keys.append(team.on(p)["key"])
        team.turn_on(p)
        assert team.on(p)["key"] == keys[-1]
    assert keys[0] == keys[1] != keys[2] and all(len(k) == 64 for k in keys)


@pytest.mark.parametrize("url", ["ftp://x", "server", "https://a:b@host", "file:///etc/passwd", "http://h?x=1"])
def test_strange_addresses_are_refused(url, srv, home):
    with pytest.raises(Refused):
        team.connect(url, TOKEN)
    assert not (home / "server.json").exists()


def test_token_is_kept_safe(on, srv, home, tmp_path, monkeypatch):
    if os.name != "nt":
        assert (home / "server.json").stat().st_mode & 0o777 == 0o600
    backup.save(tmp_path / "b.zip")
    import zipfile
    with zipfile.ZipFile(tmp_path / "b.zip") as z:
        assert not any(TOKEN.encode() in z.read(n) for n in z.namelist())
    for args in (["connect", srv.url], ["disconnect"], ["team", "on"], ["team", "off"]):    # 에이전트의 셸에서는 안 된다
        monkeypatch.chdir(on.root)
        assert cli.main(args) == 1
    assert team.on(on)
    team.disconnect()
    assert not (home / "server.json").exists() and not team.on(on)


def test_preview_sends_nothing(on, srv, capsys, monkeypatch):
    t = Talk(on)
    t.say("FAKE 요청 password=abcd1234", "FAKE 답")
    n = len(srv.got)
    monkeypatch.chdir(on.root)
    assert cli.main(["team", "preview"]) == 0
    out = capsys.readouterr().out
    assert "FAKE 요청 password=[가림]" in out and "아직 보내지 않았습니다" in out and len(srv.got) == n


def test_digest_goes_through_the_server(on, srv):
    tid = Desk(on).create("일")
    Desk(on).note(tid, "progress", "FAKE 한 일 token=abcd1234efgh")
    assert digest.make(on, tid) == (["FAKE 요약 [1]"], 2)
    path, body, _ = srv.got[-1]
    assert path == "/api/digest" and "abcd1234" not in json.dumps(body)


# ---- 그 밖
def test_mask_is_the_same_file_on_both_sides():
    root = Path(__file__).parents[1]
    assert (root / "src/share_info/mask.py").read_bytes() == (root / "team-server/team_knowledge/mask.py").read_bytes()


def test_records_from_the_last_version_still_open(tmp_path):
    folder = tmp_path / "old"
    s = Space(folder)
    s.add("sessions", id="a", tool="claude-code", started=now(), last=now())
    s.db.close()
    db = sqlite3.connect(folder / "store.sqlite")
    db.executescript("DROP TABLE team; DROP TABLE quotes; ALTER TABLE sessions DROP COLUMN sent; ALTER TABLE sessions DROP COLUMN tries; ALTER TABLE sessions DROP COLUMN due; ALTER TABLE sessions DROP COLUMN problem; PRAGMA user_version=2;")
    db.close()
    assert Space(folder).one("SELECT sent, tries FROM sessions WHERE id='a'")["sent"] == 0


def test_hook_command_has_no_quotes_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert install._plain("C:/Python313/python.exe") == "C:/Python313/python.exe"
    if os.name != "nt":
        monkeypatch.setattr(sys, "platform", "linux")
        with pytest.raises(Refused, match="띄어쓰기"):
            install._plain("C:/Program Files/Python/python.exe")


def test_losing_the_project_wipes_what_was_received(on, srv, monkeypatch):
    """구성원에서 빠지면 전에 받아 둔 팀의 결정도 더 보여 주지 않는다. 서버가 잠깐 안 되는 것이면 그대로 둔다."""
    srv.items = [{"id": "D-1", "topic": "FAKE", "decision": "[말한 것] FAKE", "why": "", "state": "확인 전", "files": ["a.py"], "by": "FAKE", "decided": "2026-01-01"}]
    team.sync()
    was = srv.reply
    for code, out, left in ((503, {"error": "FAKE 잠깐", "later": True}, 1), (409, {"error": "등록하지 않은 프로젝트입니다."}, 0)):
        monkeypatch.setattr(srv, "reply", lambda path, body, code=code, out=out: (code, out) if path.startswith("/api/decisions") else was(path, body))
        said = team.sync()
        assert on.one("SELECT count(*) FROM team")[0] == left and ("받아 둔 것을 지웠습니다" in said) is not bool(left)
