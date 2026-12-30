"""세션의 기록에서 업무 요약을 뽑아 보내고, 다음 세션에 이어 주고, 채팅에서 어떻게 정했는지 찾기. 팀 서버는 흉내이고 글은 모두 FAKE.

실제 팀 서버와 이어 보는 것은 test_auto_server.py, 실제 도구가 훅을 부르는지는 test_real_tools.py 에서 본다.
"""
import json
import threading

import pytest
from conftest import git
from data_answers import ANSWERS
from test_common import New, left
from test_flow import claude, edit
from test_team import TOKEN, Talk, given

from share_info import auto, brief, cli, hook, recall, team
from share_info.mcp import Server as Mcp
from share_info.store import Project, ago
from share_info.work import Desk

SECRET = "sk-FAKEfakeFAKEfake1234567890"


class Auto(New):
    """자동 요약을 받는 새 서버."""

    def __init__(self):
        super().__init__()
        self.recent, self.records, self.off = [], {}, False

    def reply(self, path, body):
        code, out = super().reply(path, body)
        path = path.split("?")[0]
        if path == "/api/auto":
            if self.off:
                return 503, {"error": "FAKE 쉬는 중", "later": True}
            k = (body["session"], body["after"])
            again = k in self.records
            self.records.setdefault(k, len(self.records) + 1)
            return 200, {"record": self.records[k], "upto": body["upto"], "decisions": [], "again": again}
        if path in ("/api/project", "/api/decisions") and code == 200:
            out["auto"] = True
        if path == "/api/brief":
            out["notes"]["recent_sessions"] = self.recent
        return code, out

    def sent(self):
        return self.bodies("/api/auto")


@pytest.fixture
def srv(monkeypatch):
    f = Auto()
    monkeypatch.setattr(team, "kick", lambda force=True: None)
    yield f
    f.srv.shutdown()


@pytest.fixture
def on(prj, srv):
    git(prj.root, "config", "user.name", "FAKE홍길동")
    git(prj.root, "config", "user.email", "fakehong@example.invalid")
    team.connect(srv.url, TOKEN)
    team.turn_on(prj)
    return Project.open(prj.root)


ANSWER = f"""FAKE 설명입니다. 비공개 이야기.

```python
FAKE_코드 = 1
```
## 한 일
- **가져오기**에서 표가 둘인 파일도 읽음
- 키 {SECRET} 를 지움
diff --git a/x b/x

정한 것: 저장은 SQLite 로 한다
이유: 설치할 것이 없어서
안 된 것: app.py 를 통째로 읽기. 이유: 메모리가 모자람
막힘: 없음
### 남은 일
1. 큰 파일로 재 보기

이 뒤의 글은 뽑지 않음"""


def commit(prj, name, title):
    (prj.root / name).write_text(title, encoding="utf-8")
    git(prj.root, "add", "-A")
    git(prj.root, "commit", "-qm", title)


# ---- 뽑기
def test_only_labelled_lines_are_taken():
    got = auto.extract(ANSWER)
    assert [x["text"] for x in got["done"]] == ["가져오기에서 표가 둘인 파일도 읽음", f"키 {SECRET} 를 지움"]
    assert got["decision"] == [{"text": "저장은 SQLite 로 한다", "why": "설치할 것이 없어서"}] and got["tried"] == [{"text": "app.py 를 통째로 읽기", "why": "메모리가 모자람"}]
    assert got["blocked"] == [] and [x["text"] for x in got["remaining"]] == ["큰 파일로 재 보기"]
    assert not any(auto.extract("다음 파일을 고쳤습니다: a.py\n결정적인 오류입니다.\n이유는 모릅니다\n완료했습니다").values())


@pytest.mark.parametrize("text,kind,want", [
    ("**Decisions made**\n- Use FAKE queue because it is simple", "decision", ("Use FAKE queue", "it is simple")), ("Next steps:\n* FAKE measure", "remaining", ("FAKE measure", "")),
    ("✅ 한 일: FAKE 고침", "done", ("FAKE 고침", "")), ("- 정한 것: FAKE 캐시를 쓴다 (이유: 느려서)", "decision", ("FAKE 캐시를 쓴다", "느려서")), ("## 막힌 점 (1)\nFAKE 권한이 없음", "blocked", ("FAKE 권한이 없음", ""))])
def test_other_shapes(text, kind, want):
    assert [(x["text"], x["why"]) for x in auto.extract(text)[kind]] == [want]


@pytest.mark.parametrize("name,text,want", ANSWERS, ids=[a[0] for a in ANSWERS])
def test_many_ways_to_end_an_answer(name, text, want):
    assert {k: len(v) for k, v in auto.extract(text).items() if v} == want, auto.extract(text)


def test_reasons_stay_with_their_decision_under_nested_lists():
    text = next(a[1] for a in ANSWERS if a[0] == "결정과 이유")
    assert auto.extract(text)["decision"] == [{"text": "FAKE 저장은 SQLite 로 한다", "why": "FAKE 설치할 것이 없어서"}]


# ---- 표지로 적지 않았으면 끝내기 전에 한 번 부탁한다
def stop(prj, text="", **kw):
    return claude(prj, "Stop", last_assistant_message=text, **kw)


def test_asks_once_when_nothing_was_written_down(on, srv):
    claude(on, "SessionStart")
    for i in range(3):
        edit(on, f"n{i}.py")
    asked = stop(on, "FAKE 고쳤습니다.")
    assert asked["decision"] == "block" and "한 일:" in asked["reason"] and "지어내지" in asked["reason"]
    assert stop(on, "한 일: FAKE 셋을 고침\n남은 일: FAKE 재 보기", stop_hook_active=True) == {} and stop(on, "끝") == {}
    claude(on, "SessionEnd")
    team.sync(on)
    assert [(b["done"], b["remaining"]) for b in srv.sent()] == [(["FAKE 셋을 고침"], ["FAKE 재 보기"])]


def test_does_not_ask_when_it_is_already_there_or_small(on):
    claude(on, "SessionStart")
    edit(on, "a.py")
    assert stop(on, "FAKE 하나 고침") == {}
    for i in range(3):
        edit(on, f"n{i}.py")
    assert stop(on, "## 무엇이 달라졌나\n- FAKE 셋을 고침") == {}


def test_a_commit_waits_for_the_answer_it_asked_for(on, srv):
    claude(on, "SessionStart")
    claude(on, "UserPromptSubmit", prompt="FAKE 고쳐 줘")
    commit(on, "a.py", "FAKE 커밋")
    claude(on, "PostToolUse", tool_name="Bash", tool_input={"command": "git commit -m x"}, tool_response={})
    assert stop(on, "FAKE 커밋했습니다.")["decision"] == "block" and not on.one("SELECT 1 FROM outbox WHERE kind='auto'")
    assert stop(on, "한 일: FAKE 정리함", stop_hook_active=True) == {}
    team.sync(on)
    b, = srv.sent()
    assert b["done"] == ["FAKE 정리함"] and b["commits"][0]["title"] == "FAKE 커밋"


# ---- 나가는 것
def test_a_finished_session_leaves_a_summary_without_being_asked(on, srv):
    t = Talk(on)
    t("SessionStart", source="startup")
    t.say("FAKE비밀요청 가져오기를 고쳐 줘. 저장은 SQLite 로 한다. 이유는 설치할 것이 없어서")
    t.edit("app.py")
    t("PostToolUse", tool_name="Write", tool_input={"file_path": "/elsewhere/비밀문서.txt", "content": "x"}, tool_response={})
    t.run("cat FAKE-명령")
    t.run("python -m pytest -q", ok=False)
    t.run("python -m pytest -q")
    commit(on, "app.py", "FAKE 가져오기 고침")
    t.run("git commit -qm 'FAKE 가져오기 고침'")
    t("Stop", last_assistant_message=ANSWER, stop_hook_active=True)
    t("SessionEnd", reason="other")
    team.sync()
    team.sync()
    b, = srv.sent()
    all_ = json.dumps(b, ensure_ascii=False)
    assert b["title"] == b["done"][0] == "가져오기에서 표가 둘인 파일도 읽음" and b["remaining"] == ["큰 파일로 재 보기"] and b["blocked"] == [] and b["files"] == ["app.py"]
    assert b["decisions"][0]["what"] == "저장은 SQLite 로 한다" and b["decisions"][0]["said"] is True and b["decisions"][0]["why_said"] is True
    assert b["tried"] == [{"what": "app.py 를 통째로 읽기", "why": "메모리가 모자람", "files": ["app.py"]}]
    assert [(c["title"], len(c["id"])) for c in b["commits"]] == [("FAKE 가져오기 고침", 12)] and [(c["name"], c["result"]) for c in b["checks"]] == [("pytest", "pass")]
    for no in ("비밀요청", "비공개 이야기", "FAKE_코드", "FAKE-명령", "FAKE 출력", "비밀문서", SECRET, "홍길동", "diff --git", "뽑지 않음", '"s1"'):
        assert no not in all_, no
    assert left(on) == 0 and not srv.bodies("/api/sessions")


def test_a_commit_is_sent_at_the_end_of_the_answer_and_the_rest_later(on, srv):
    t = Talk(on)
    t("SessionStart", source="startup")
    t.say("FAKE 하나")
    t.edit("a.py")
    commit(on, "a.py", "FAKE 첫 커밋")
    t.run("git add -A && git commit -m x")
    t.say("FAKE 답", "한 일: FAKE 첫째")
    assert left(on) == 1
    t.edit("b.py")
    t.say("FAKE 둘", "한 일: FAKE 둘째")                                     # 커밋이 없으면 끝날 때까지 기다린다
    assert left(on) == 1
    t("SessionEnd", reason="other")
    team.sync()
    a, b = srv.sent()
    assert (a["title"], b["title"]) == ("FAKE 첫째", "FAKE 둘째") and a["after"] == 0 and b["after"] == a["upto"] and a["session"] == b["session"] and a["files"] == ["a.py"] and b["files"] == ["b.py"] and b["commits"] == []


def test_offline_keeps_it_and_a_lost_answer_does_not_double(on, srv):
    t = Talk(on)
    t.edit("a.py")
    t.say("FAKE", "한 일: FAKE 오프라인")
    t("SessionEnd", reason="other")
    srv.off = True
    team.sync()
    assert left(on) == 1 and "FAKE 쉬는 중" in str(team.status(on))
    team.sync()
    assert len(srv.sent()) == 1                                              # 다시 보낼 때가 되기 전에는 두드리지 않는다
    srv.off = False
    team.sync(all_now=True)
    team.sync(all_now=True)
    x, y = srv.sent()
    assert x == y and len(srv.records) == 1 and left(on) == 0


def test_two_syncs_queue_once(on, srv):
    t = Talk(on)
    t.edit("a.py")
    t("SessionEnd", reason="other")
    go = threading.Barrier(4)
    ts = [threading.Thread(target=lambda: (go.wait(), auto.idle(Project.open(on.root)))) for _ in range(4)]
    for x in ts:
        x.start()
    for x in ts:
        x.join()
    assert left(on) == 1


def test_a_cut_session_goes_after_a_while(on, srv):
    t = Talk(on)
    t.edit("a.py")
    team.sync()
    assert not srv.sent()
    on.db.execute("UPDATE sessions SET last=?", (ago(minutes=31),))
    team.sync()
    assert srv.sent()[0]["cut"] is True


def test_what_does_not_go(prj, srv, monkeypatch):
    def work(sid, *say):
        t = Talk(prj, sid)
        t.edit("a.py")
        for x in say or ("FAKE",):
            t.say(x, "한 일: FAKE 일")
        t("SessionEnd", reason="other")
    work("before")
    team.connect(srv.url, TOKEN)
    team.turn_on(prj, summarize=False)
    work("no-auto")
    team.sync()
    assert not srv.sent() and "업무 자동 요약: 꺼짐" in str(team.status(prj)) and not auto.since(prj)
    team.turn_on(prj)
    work("private", "FAKE", "기록 중지")
    t = Talk(prj, "asked")                                                   # 묻고 답하기만 한 세션
    t.say("FAKE 이게 뭐야?", "FAKE 설명입니다")
    t("SessionEnd", reason="other")
    team.sync()
    assert not srv.sent()
    srv.summary = True                                                       # 대화 요약을 켜면 같은 세션이 둘로 모이지 않게 멈춘다
    team.sync()
    work("ai")
    prj = Project.open(prj.root)
    assert not auto.since(prj) and not auto.idle(prj)
    team.turn_off(prj)
    work("off")
    assert not auto.idle(prj) and not srv.sent()


def test_an_old_server_gets_nothing(prj, monkeypatch):
    f = New()
    monkeypatch.setattr(team, "kick", lambda force=True: None)
    team.connect(f.url, TOKEN)
    team.turn_on(prj)
    t = Talk(prj)
    t.edit("a.py")
    t("SessionEnd", reason="other")
    team.sync()
    assert not f.bodies("/api/auto") and left(prj) == 0
    f.srv.shutdown()


def test_what_the_agent_wrote_itself_is_not_taken_again(on, srv):
    t = Talk(on)
    t("SessionStart", source="startup")
    t.edit("a.py")
    tid = Desk(on).create("FAKE 일", "")
    Desk(on).claim(tid, "h", "claude-code")
    Desk(on).link("claude-code:s1", tid)
    Desk(on).note(tid, "decision", "FAKE 적은 결정", tool="claude-code")
    t.say("FAKE", "정한 것: FAKE 답의 결정")
    t("SessionEnd", reason="other")
    team.sync()
    b, = srv.sent()
    assert b["work"] == 1 and b["decisions"] == [] and b["files"] == ["a.py"] and srv.bodies()[0]["call"]["items"][0]["text"] == "FAKE 적은 결정"


def test_private_later_takes_back_what_waits(on, srv):
    t = Talk(on)
    commit(on, "a.py", "FAKE 커밋")
    t.say("FAKE")
    t.run("git commit -m x")
    commit(on, "b.py", "FAKE 커밋 둘")
    t.run("git commit -m y")
    t.say("FAKE 둘", "한 일: FAKE")
    assert left(on) == 1
    t.say("기록 중지")
    assert left(on) == 0


def test_broken_summary_does_not_stop_recording(on, monkeypatch, home):
    monkeypatch.setattr(auto, "at_stop", lambda *a: 1 / 0)
    monkeypatch.setattr(recall, "related", lambda *a: 1 / 0)
    t = Talk(on)
    t.say("FAKE 요청", "FAKE 답")
    assert on.one("SELECT count(*) FROM events WHERE kind IN ('prompt','stop')")[0] == 2 and "ZeroDivisionError" in (home / "errors.log").read_text(encoding="utf-8")


def test_only_new_commits_of_this_session(on):
    t = Talk(on)
    t.say("FAKE")
    t.run("git commit --dry-run", ok=False)
    t.run("git log --oneline")
    assert not on.one("SELECT 1 FROM events WHERE kind='made'")              # 전부터 있던 커밋을 이 세션의 것으로 적지 않는다
    commit(on, "a.py", "FAKE 하나")
    commit(on, "b.py", "FAKE 둘")
    t.run("git -C . commit -m x")
    t.run("git commit --amend")
    made = [json.loads(e["data"])["commits"] for e in on.all("SELECT data FROM events WHERE kind='made'")]
    assert [[c["title"] for c in m] for m in made] == [["FAKE 하나", "FAKE 둘"]]


def test_copilot_answer_from_its_own_file(on, srv, tmp_path):
    f = tmp_path / "events.jsonl"
    base = {"sessionId": "c1", "cwd": str(on.root), "timestamp": 1}
    env = {"COPILOT_CLI": "1"}
    hook.run({**base, "prompt": "FAKE"}, env, "userPromptSubmitted")
    hook.run({**base, "toolName": "edit", "toolArgs": {"path": str(on.root / "a.py")}, "toolResult": {"resultType": "success"}}, env, "postToolUse")
    hook.run({**base, "transcriptPath": str(f)}, env, "agentStop")
    f.write_text(json.dumps({"type": "assistant.message", "timestamp": ago(seconds=0).replace("+00:00", "Z"), "data": {"content": "한 일: FAKE 코파일럿"}}) + "\n", encoding="utf-8")
    hook.run({**base, "reason": "complete"}, env, "sessionEnd")
    team.sync()
    assert srv.sent()[0]["title"] == "FAKE 코파일럿" and srv.sent()[0]["tool"] == "copilot-cli"


def test_preview_and_status_tell_what_goes(on, srv, capsys, monkeypatch):
    t = Talk(on)
    t.edit("a.py")
    t.say("FAKE", f"한 일: FAKE 미리 보기 {SECRET}")
    monkeypatch.chdir(on.root)
    assert cli.main(["team", "preview"]) == 0
    out = capsys.readouterr().out
    assert "FAKE 미리 보기" in out and SECRET not in out and not srv.sent() and "업무 자동 요약: 켜짐" in str(team.status(on))


# ---- 이어 주기
def test_the_next_session_gets_it_with_who_and_state(on, srv):
    srv.recent = [{"id": "S-4", "title": "FAKE 남의 요약", "state": "확인 전", "how": "규칙으로 뽑음", "by": "FAKE-나", "ai": "pi 1.0", "at": "2026-12-29T01:00:00+00:00", "remaining": ["FAKE 재 보기"], "decisions": ["D-3 [AI 추정] FAKE 캐시를 쓴다"]}]
    t = Talk(on)
    t.edit("a.py")
    t.say("FAKE", "한 일: FAKE 내 일")
    t("SessionEnd", reason="other")
    team.sync()
    got = given(Talk(on, "s2")("SessionStart", source="startup"))
    assert "[확인 전] S-4 FAKE 남의 요약" in got and "FAKE-나 · pi 1.0" in got and "D-3 [AI 추정]" in got and "FAKE 내 일" in got and len(got) < 9000
    srv.recent = [{**srv.recent[0], "id": "S-1", "title": "FAKE 내 일"}]                       # 서버에서 온 것과 이 컴퓨터의 것이 같은 세션이면 한 번만
    team.sync()
    assert given(Talk(on, "s3")("SessionStart", source="startup")).count("FAKE 내 일") == 1


def test_without_a_server_the_last_sessions_are_handed_on(prj):
    t = Talk(prj)
    t.edit("app.py")
    t.say("FAKE 요청", "한 일: FAKE 가져오기 고침\n남은 일: FAKE 큰 파일")
    t("SessionEnd", reason="other")
    got = "\n".join(brief.loose_sessions(prj))
    assert "FAKE 가져오기 고침" in got and "남은 일 [에이전트]: FAKE 큰 파일" in got and "사용자가 친 요청: FAKE 요청" in got


def test_first_request_brings_related_history(on, srv, tmp_path):
    srv.items = [{"id": "D-5", "project": "FAKE", "topic": "결제 재시도", "decision": "[말한 것] 결제 재시도는 세 번까지", "why": "[말한 것] 중복 결제가 나서", "state": "확정", "files": ["pay/retry.py"], "by": "FAKE-나", "decided": "2026-12-28"}]
    srv.recent = [{"id": "S-9", "title": "FAKE 결제 재시도 간격을 늘림", "state": "확인 전", "by": "FAKE-나", "ai": "pi", "at": "2026-12-29T01:00:00+00:00"}]
    t = Talk(on)
    t.edit("export.py")
    t.say("FAKE 내보내기", "한 일: 엑셀 내보내기 단추를 만듦\n남은 일: 엑셀 날짜 모양")
    team.sync()
    s = Talk(on, "s2")
    assert given(s("UserPromptSubmit", prompt="안녕")) == ""
    got = given(s("UserPromptSubmit", prompt="엑셀 내보내기에서 날짜가 이상해"))
    assert "엑셀 날짜 모양" in got and "D-5" not in got and "확인 전이니" in got
    got = given(s("UserPromptSubmit", prompt="결제 재시도를 다섯 번으로 늘려 줘"))
    assert "D-5" in got and "확정" in got and "S-9" in got and "엑셀" not in got
    assert given(s("UserPromptSubmit", prompt="결제 재시도를 다섯 번으로 늘려 줘")) == ""         # 같은 것은 한 번만
    assert given(Talk(on, "s3")("UserPromptSubmit", prompt="<task-notification>엑셀 내보내기 날짜</task-notification>")) == ""


def test_other_projects_do_not_leak(on, srv, tmp_path, home):
    from conftest import make_repo
    other = Project.register(make_repo(tmp_path / "other"))
    t = Talk(other)
    t.edit("x.py")
    t.say("엑셀 내보내기 하자", "정한 것: 엑셀 내보내기는 FAKE다른과제 로 한다")
    t("SessionEnd", reason="other")
    team.sync()
    assert not srv.sent()
    assert "FAKE다른과제" not in given(Talk(on, "z")("UserPromptSubmit", prompt="엑셀 내보내기 고쳐 줘")) + given(Talk(on, "z")("SessionStart")) + recall.why(on, "엑셀 내보내기")
    assert "FAKE다른과제" in recall.why(other, "엑셀 내보내기")


# ---- 어떻게 정했었나
def test_why_shows_how_it_was_settled(on, srv):
    t = Talk(on)
    t.say("에이전트 이름을 뭘로 할까?", "후보는 FAKE도우미 와 FAKE비서 입니다. 에이전트 이름은 짧은 FAKE비서 를 권합니다.")
    t.say("응 FAKE비서로 하자. 부르기 쉬워서", "정한 것: 에이전트 이름은 FAKE비서\n이유: 부르기 쉬워서")
    t.edit("agent.py")
    commit(on, "agent.py", "FAKE 에이전트 이름을 정함")
    t.run("git commit -m x")
    t.say("하나 더 물어봐")
    t("PostToolUse", tool_name="AskUserQuestion", tool_input={"questions": [{"question": "에이전트 말투는?", "options": [{"label": "존댓말"}, {"label": "반말"}]}]}, tool_response={"answers": {"에이전트 말투는?": "존댓말"}})
    t.say("에이전트 도구 목록을 보여 줘", "FAKE 도구는 셋입니다")
    b = Talk(on, "s2")
    b("UserPromptSubmit", prompt="결정: 에이전트 이름 = FAKE조수 로 바꾼다. 이유: 비서가 이미 있어서")
    got = recall.why(on, "에이전트 이름")
    got = got[got.index("채팅에서 정한 대목"):]
    first, second = got.index("FAKE비서로 하자"), got.index("FAKE조수 로 바꾼다")
    assert first < second and "앞서 한 말 [에이전트]: 후보는" in got and "사용자가 친 글 [사람]: 응" in got and "정한 것 [에이전트가 적음]: 에이전트 이름은 FAKE비서. 이유: 부르기 쉬워서" in got and "FAKE 에이전트 이름을 정함" in got
    assert "존댓말 (보기에서 고름 [사람])" in recall.why(on, "에이전트 말투") and "90일" in got and "말투" not in got
    assert "찾지 못했습니다" in recall.why(on, "없는낱말") and "정한 말은 찾지 못했고" in recall.why(on, "도구 목록")
    assert "말투" in recall.why(on, "에이전트", every=True) and "FAKE 도구는 셋입니다" not in recall.why(on, "에이전트") and "FAKE 도구는 셋입니다" in recall.why(on, "에이전트", 100, every=True)


def test_why_by_decision_number_uses_my_own_words(on, srv):
    t = Talk(on)
    t.say("저장을 어떻게 할까", "SQLite 를 권합니다")
    t.say("그걸로 가자", "네")
    when = on.one("SELECT t FROM events WHERE kind='prompt' ORDER BY n DESC LIMIT 1")["t"]
    srv.items = [{"id": "D-1", "project": "FAKE", "topic": "저장", "decision": "[동의함] 저장은 SQLite 로 한다", "why": "[이유 미확인]", "state": "확인 전", "files": [], "by": "FAKE-가", "decided": "2026-12-28"}]
    team.sync()
    team._quote(on, "D-1", "what", when, "그걸로 가자")
    got = recall.why(on, "D-1")
    assert "지금의 결정" in got and "그걸로 가자" in got and "SQLite 를 권합니다" in got
    with pytest.raises(Exception, match="D-77"):
        recall.why(on, "D-77")


def test_decomposed_hangul_is_found(prj):
    from unicodedata import normalize
    Talk(prj).say(normalize("NFD", "저장 폴더는 data 로 하자"), "네")
    assert "data" in recall.why(prj, "저장 폴더") and "data" in recall.why(prj, normalize("NFD", "저장 폴더"))


def test_why_hides_private_sessions_and_works_from_tools(prj, capsys, monkeypatch):
    t = Talk(prj)
    t.say("FAKE숨김 으로 하자", "네")
    t.say("기록 중지")
    Talk(prj, "s2").say("저장 폴더는 data 로 하자", "네")
    monkeypatch.chdir(prj.root)
    assert cli.main(["why", "FAKE숨김"]) == 0 and "하자" not in capsys.readouterr().out
    assert cli.main(["why", "저장", "폴더", "--full"]) == 0 and "data 로 하자" in capsys.readouterr().out
    r = Mcp(str(prj.root)).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "decision_history", "arguments": {"query": "저장 폴더"}}})["result"]
    assert not r["isError"] and "data 로 하자" in r["content"][0]["text"]


def test_the_local_page_finds_it_and_escapes(prj):
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from urllib.parse import quote

    from share_info import board
    t = Talk(prj)
    t.edit("a.py")
    t.say("저장 폴더는 <script>alert(1)</script> data 로 하자", "한 일: FAKE 폴더")
    s = ThreadingHTTPServer(("127.0.0.1", 0), board.BaseHTTPRequestHandler)
    port = s.server_address[1]
    s.RequestHandlerClass = board.handler(port)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    get = lambda path, **h: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=h)).read().decode()  # noqa: E731
    assert "채팅에서 찾기" in get("/") and "FAKE 폴더" in get("/")
    got = get("/why?project=0&q=" + quote("저장 폴더"))
    assert "모두 보기" in got and "모두 보기" not in get("/why?project=0&all=1&q=" + quote("저장 폴더"))
    assert "data 로 하자" in got and "<script>" not in got and "사용자가 친 글 [사람]" in got
    for odd in ("/why", "/why?project=99&q=x", "/why?project=0&q=%27%3Cb%3E", "/why?project=-1&q=xx"):
        assert "<b>" not in get(odd)
    for path, h in (("/why?project=0&q=xx", {"Host": "evil.invalid"}), ("/x", {})):
        with pytest.raises(urllib.error.HTTPError):
            get(path, **h)
    s.shutdown()
