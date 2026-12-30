"""PC 쪽의 공통 기록: 무엇이 나가고 무엇이 안 나가나, 끊겼을 때, 구성원에서 빠졌을 때. 팀 서버는 흉내이고 글은 모두 FAKE. 실제 서버와 이어 보는 것은 test_shared_work.py."""
import json
import sqlite3
import threading

import pytest
from conftest import git
from test_team import TOKEN, Fake, Talk, given

from share_info import cli, common, team
from share_info.mcp import Server as Mcp
from share_info.store import SCHEMA_VERSION, Project, Refused, now
from share_info.work import Desk

NAME = "mcp__team-knowledge__"


class New(Fake):
    """공통 기록이 있는 새 서버."""

    def __init__(self):
        super().__init__()
        self.deny, self.summary, self.n, self.seen = [], False, 0, {}

    def reply(self, path, body):
        path = path.split("?")[0]
        if self.deny and path in ("/api/records", "/api/evidence", "/api/said", self.deny[0][2:3] and self.deny[0][2]):
            return self.deny[0][:2] if len(self.deny) == 1 else self.deny.pop(0)[:2]
        if path == "/api/project":
            return 200, {"id": "P-1", "name": body["name"], "same_name": False, "summary": self.summary}
        if path == "/api/decisions":
            return 200, {"id": "P-1", "name": "FAKE", "summary": self.summary, "items": self.items, "tried": []}
        if path == "/api/brief":
            return 200, {"id": "P-1", "works": [{"id": "C-7", "title": "FAKE 남의 일", "state": "하는 중"}], "checked": {"results": []}, "notes": {"remaining": [
                {"id": "R-9", "kind": "남은 일", "text": "FAKE 큰 파일 보기", "who_said": "AI가 적음", "by": "FAKE-나", "ai": "pi 1.0", "at": "2026-12-29T01:00:00+00:00", "basis": "확인 필요", "work": "C-7"}]}}
        if path == "/api/records":
            if body["key"] in self.seen:
                return 200, {**self.seen[body["key"]], "again": True}
            saved = []
            for _ in body["call"]["items"]:
                self.n += 1
                saved.append({"id": f"R-{self.n}", "changed": True})
            self.seen[body["key"]] = {"work": body["call"].get("work") or "C-1", "saved": saved}
            return 200, self.seen[body["key"]]
        if path == "/api/said":
            return 200, {"matched": len(body["ids"])}
        return (200, {"work": "C-1"}) if path == "/api/evidence" else super().reply(path, body)

    def bodies(self, path="/api/records"):
        return [b for p, b, _ in self.got if p == path]


@pytest.fixture
def srv(monkeypatch):
    f = New()
    monkeypatch.setattr(team, "kick", lambda force=True: None)
    yield f
    f.srv.shutdown()


@pytest.fixture
def on(prj, srv):
    git(prj.root, "config", "user.name", "FAKE홍길동")
    team.connect(srv.url, TOKEN)
    team.turn_on(prj)
    return Project.open(prj.root)


def left(prj, held=0):
    return prj.one("SELECT count(*) FROM outbox WHERE held=?", held)[0]


def save_args(*items, **kw):
    return {"project": "FAKE", "items": list(items) or [{"kind": "next", "text": "FAKE 남은 일"}], **kw}


def test_notes_go_in_order_and_the_chain_is_kept(on, srv):
    desk = Desk(on)
    t = desk.create("FAKE 일", "FAKE 목표")
    for kind, text in (("next", "FAKE 첫째"), ("failed", "FAKE 안 된 것"), ("next", "FAKE 둘째"), ("blocked", "FAKE 막힘"), ("progress", "FAKE 풀림"), ("done", "")):
        desk.note(t, kind, text, tool="claude-code")
    team.sync()
    got = srv.bodies()
    assert [b["call"]["items"][0]["kind"] for b in got] == ["next", "tried", "next", "blocked", "progress", "done"] and left(on) == 0
    assert got[0]["title"] == "FAKE 일" and "work" not in got[0]["call"] and all(b["call"]["work"] == "C-1" and "title" not in b for b in got[1:])
    assert got[2]["call"]["items"][0]["replaces"] == "R-1" and got[4]["call"]["items"][0]["closes"] == ["R-4"] and got[5]["call"]["items"][0]["closes"] == ["R-3"]
    assert got[0]["app"] == "claude-code" and got[0]["repo"] == on.info["team"]["key"] and len({b["key"] for b in got}) == 6


def test_raw_text_never_leaves(on, srv):
    talk = Talk(on)
    talk("SessionStart", source="startup")
    talk.say("FAKE요청원문 이것을 해 줘", "FAKE답변원문")
    (on.root / "a.py").write_text("FAKE파일본문")
    talk.edit("a.py")
    talk.run("echo FAKE명령원문")
    desk = Desk(on)
    t = desk.create("FAKE 일")
    desk.note(t, "progress", f"FAKE 요점, {on.root}/a.py 를 FAKE홍길동 이 고침 token=FAKEsecretvalue\n```\nFAKE붙인출력\n```", files=["a.py", "/etc/hosts"])
    talk("SessionEnd", reason="exit")
    team.sync()
    sent = json.dumps([b for _, b, _ in srv.got], ensure_ascii=False)
    for word in ("FAKE요청원문", "FAKE답변원문", "FAKE파일본문", "FAKE명령원문", "FAKE 출력", "FAKE붙인출력", "FAKE홍길동", "FAKEsecretvalue", str(on.root), "/etc/hosts"):
        assert word not in sent, word
    assert "FAKE 요점" in sent and not srv.sent() and srv.bodies()[0]["call"]["items"][0]["files"] == ["a.py"]


def test_old_works_go_only_after_a_person_sees_the_text(prj, srv, monkeypatch):
    desk = Desk(prj)
    t = desk.create("FAKE 전부터 있던 일")
    desk.note(t, "next", "FAKE 옛 기록")
    team.connect(srv.url, TOKEN)
    team.turn_on(prj)
    on = Project.open(prj.root)
    Desk(on).note(t, "next", "FAKE 켠 뒤에 적은 것")
    team.sync(all_now=True)
    assert not srv.bodies() and left(on) == 0                                            # 옛 작업은 새로 적어도 저절로 나가지 않는다
    text, notes = common.outgoing(on, t)
    assert "FAKE 옛 기록" in text and "FAKE 전부터 있던 일" in text
    common.send(on, t, notes)
    team.sync()
    assert [b["call"]["items"][0]["text"] for b in srv.bodies()] == ["FAKE 옛 기록", "FAKE 켠 뒤에 적은 것"] and srv.bodies()[0]["at"] < srv.bodies()[1]["at"]
    Desk(on).note(t, "progress", "FAKE 다음")
    assert left(on) == 1
    monkeypatch.chdir(prj.root)
    assert cli.main(["team", "send", "T-1"]) == 1 == cli.main(["team", "clear"]) and left(on) == 1        # 에이전트의 셸에서는 안 된다


def test_a_project_turned_on_by_the_old_version_sends_nothing_by_itself(on, srv):
    info = {**on.info, "team": {k: v for k, v in on.info["team"].items() if k not in ("works", "id", "summary")}}
    (on.folder / "project.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    old = Project.open(on.root)
    Desk(old).note(Desk(old).create("FAKE 일"), "next", "FAKE")
    team.sync()
    old = Project.open(on.root)
    assert not srv.bodies() and not srv.sent() and any(not ok and "한 번 더" in s for ok, s in team.status(old))
    team.turn_on(old)
    assert common.since(Project.open(on.root))


def test_records_and_waiting_checks_from_the_last_version_still_open(on, srv):
    """형식 5 의 기록을 새 판이 연다. 옛 작업은 그대로 남고, 기다리던 확인 결과는 전과 같은 곳으로 가고, 옛 작업의 글은 나가지 않는다."""
    desk = Desk(on)
    t = desk.create("FAKE 전부터 있던 일")
    desk.note(t, "next", "FAKE 옛 기록")
    on.db.execute("DELETE FROM outbox")
    on.db.execute("INSERT INTO outbox(t,url,path,body) VALUES(?,?,'/api/evidence',?)", (now(), srv.url, json.dumps({"report": "W-1", "FAKE": 1})))
    on.db.close()
    db = sqlite3.connect(on.folder / "store.sqlite")
    for table, cols in {"tasks": ("common", "common_open", "share"), "outbox": ("kind", "task", "session", "note", "held")}.items():
        for c in cols:
            db.execute(f"ALTER TABLE {table} DROP COLUMN {c}")
    db.execute("PRAGMA user_version=5")
    db.commit()
    db.close()
    info = {**on.info, "team": {k: v for k, v in on.info["team"].items() if k not in ("works", "id", "summary")}}
    (on.folder / "project.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    new = Project.open(on.root)
    assert new.one("PRAGMA user_version")[0] == SCHEMA_VERSION and new.one("SELECT title FROM tasks WHERE id=?", t)[0] == "FAKE 전부터 있던 일"
    Desk(new).note(t, "next", "FAKE 새로 적은 것")
    team.sync()
    assert not srv.bodies() and left(new) == 0 and srv.bodies("/api/evidence") == [{"report": "W-1", "FAKE": 1}]
    team.turn_on(new)                                            # 새 판으로 켠 뒤에도 전부터 있던 작업은 사람이 고를 때까지 그대로다
    new = Project.open(on.root)
    Desk(new).note(t, "next", "FAKE 켠 뒤에 적은 것")
    team.sync(all_now=True)
    assert not srv.bodies() and left(new) == 0


def test_a_failed_save_waits_and_goes_once_with_the_same_number(on, srv):
    talk = Talk(on)
    args = save_args({"kind": "decision", "text": "FAKE 표준만 쓴다", "by": "user"}, {"kind": "next", "text": "FAKE 남은 일"})
    talk.say("FAKE 표준만 쓴다. 나머지는 맡길게")
    out = talk("PostToolUseFailure", tool_name=NAME + "record_save", tool_input=args, tool_use_id="toolu_FAKE_0001", error="fetch failed")
    assert "이 컴퓨터에 두었습니다" in given(out)
    talk("PostToolUseFailure", tool_name=NAME + "record_save", tool_input=args, tool_use_id="toolu_FAKE_0001", error="fetch failed")
    assert left(on) == 1
    srv.deny = [(503, {"error": "FAKE 잠시", "later": True})]
    team.sync(all_now=True)
    assert left(on) == 1 and any("FAKE 잠시" in s for _, s in team.status(on))
    srv.deny = []
    team.sync()
    assert left(on) == 1                                                                 # 아직 다시 보낼 때가 아니다
    team.sync(all_now=True)
    assert [b["key"] for b in srv.bodies() if b["key"] in srv.seen] == ["toolu_FAKE_0001"] * 2 and left(on) == 0
    assert srv.bodies("/api/said")[-1]["ids"] == [{"id": "R-1", "what": True, "why": False}]


@pytest.mark.parametrize("kw", [{"error": '{"error": "그런 프로젝트가 없습니다."}'}, {"error": "x", "is_interrupt": True}])
def test_what_the_server_or_the_user_refused_is_not_queued(on, kw):
    assert given(Talk(on)("PostToolUseFailure", tool_name=NAME + "record_save", tool_input=save_args(), tool_use_id="toolu_FAKE_0002", **kw)) == "" and left(on) == 0


def test_removed_member_keeps_the_text_here_and_is_told(on, srv):
    desk = Desk(on)
    t = desk.create("FAKE 일")
    desk.note(t, "next", "FAKE 끊긴 동안")
    srv.deny = [(409, {"error": "FAKE 그런 프로젝트가 없습니다."})]
    said = team.sync()
    assert "멈춰 두었습니다" in said and left(on, 1) == 1 and any("받지 않아 멈춰 둔 기록 1개" in s and not ok for ok, s in team.status(on))
    srv.deny = []
    team.sync()
    assert not srv.seen                                                                  # 저절로는 다시 보내지 않는다
    team.sync(all_now=True)
    assert len(srv.seen) == 1 and left(on, 1) == 0


def test_revoked_token_keeps_everything(on, srv):
    desk = Desk(on)
    desk.note(desk.create("FAKE 일"), "next", "FAKE")
    srv.deny = [(401, {"error": "FAKE 끊긴 토큰"})]
    with pytest.raises(team.Denied):
        team.sync(all_now=True)
    assert left(on) == 1 and any("FAKE 끊긴 토큰" in s for _, s in team.status(on)) and on.one("SELECT count(*) FROM team")[0] == 0


def test_someone_else_changed_it_so_it_is_added_not_overwritten(on, srv):
    desk = Desk(on)
    t = desk.create("FAKE 일")
    desk.note(t, "next", "FAKE 하나")
    team.sync()
    desk.note(t, "next", "FAKE 둘")
    srv.deny = [(409, {"error": "FAKE R-1 은 그새 바뀜"}), (200, {"work": "C-1", "saved": [{"id": "R-5"}]})]
    team.sync()
    last = srv.bodies()[-1]["call"]["items"][0]
    assert last["text"] == "FAKE 둘" and "replaces" not in last and left(on) == left(on, 1) == 0


def test_private_session_and_off_send_nothing(on, srv):
    talk = Talk(on, "p1")
    talk.say("기록 중지")
    talk("PostToolUseFailure", tool_name=NAME + "record_save", tool_input=save_args(), tool_use_id="toolu_FAKE_0003", error="fetch failed")
    assert left(on) == 0
    desk = Desk(on)
    t = desk.create("FAKE 일")
    desk.note(t, "next", "FAKE")
    team.turn_off(on)
    off = Project.open(on.root)
    assert left(off, 1) == 1
    Desk(off).note(t, "next", "FAKE 끈 뒤")
    assert left(off) == 0 and not srv.bodies()


def test_undone_note_is_not_sent(on, srv):
    desk = Desk(on)
    desk.note(desk.create("FAKE 일"), "next", "FAKE 잘못 적음")
    desk.undo_note(1)
    team.sync()
    assert not srv.bodies()


@pytest.mark.parametrize("typed,part,ok", [
    ("FAKE 저장은 파일로 하자. 이유는 설치가 쉬워서", "FAKE 저장은 파일로 하자", True), ("FAKE 저장은 파일로 하자. 이유는 설치가 쉬워서", "설치가 쉬워서", True), ("FAKE 저장은 파일로 하자고 한 적 없어", "FAKE 저장은 파일로 하자", False),
    ("FAKE 저장은 파일로 할까?", "FAKE 저장은 파일로 할까", False), ("안 FAKE 저장은 파일로 하자", "FAKE 저장은 파일로 하자", False), ("FAKE 저장은\n파일로 하자", "FAKE 저장은 파일로 하자", True), ("응", "응", False)])
def test_only_whole_sentences_count_as_said(typed, part, ok):
    assert common.literally(part, [typed]) is ok


def test_a_successful_save_is_matched_and_counts_as_written(on, srv):
    talk = Talk(on)
    talk.say("FAKE 포트는 9 로 하자")
    for n in range(4):
        talk.edit(f"f{n}.py")
    answer = [{"type": "text", "text": json.dumps({"data": {"saved": [{"id": "D-3"}, {"id": "R-4"}]}})}]
    talk("PostToolUse", tool_name=NAME + "record_save", tool_input=save_args({"kind": "decision", "text": "FAKE 포트는 9 로 하자", "by": "user"}, {"kind": "next", "text": "FAKE 안 한 말", "by": "user"}), tool_response=answer, tool_use_id="toolu_FAKE_0004")
    team.sync()
    assert srv.bodies("/api/said") == [{"project": on.info["team"]["key"], "ids": [{"id": "D-3", "what": True, "why": False}]}]
    assert "decision" not in talk("Stop", last_assistant_message="x")                    # 적었으니 다시 조르지 않는다
    for n in range(4):
        talk.edit(f"g{n}.py")
    assert "모이지 않아" in talk("Stop", last_assistant_message="x")["reason"]
    assert "decision" not in talk("Stop", last_assistant_message="x")                    # 한 번만


def test_typed_decision_goes_without_the_conversation(on, srv):
    Talk(on).say("결정: FAKE 표준만 쓴다. 이유: FAKE 설치가 어려워서")
    team.sync()
    assert srv.bodies()[0]["call"]["items"][0] | {"topic": ""} == {"kind": "decision", "text": "FAKE 표준만 쓴다", "why": "FAKE 설치가 어려워서", "topic": "", "by": "user"} and not srv.sent()
    team.sync()
    assert srv.bodies("/api/said")[0]["ids"] == [{"id": "R-1", "what": True, "why": True}]


def test_turning_summary_on_later_does_not_send_old_talks(on, srv):
    talk = Talk(on)
    talk.say("FAKE 전의 말")
    talk("SessionEnd", reason="exit")
    team.sync(all_now=True)
    srv.summary = True
    team.sync(all_now=True)
    team.sync(all_now=True)
    assert not srv.sent()
    talk = Talk(Project.open(on.root), "s2")
    talk.say("FAKE 켠 뒤의 말")
    talk("SessionEnd", reason="exit")
    team.sync(all_now=True)
    assert len(srv.sent()) == 1 and "FAKE 전의 말" not in json.dumps(srv.sent(), ensure_ascii=False)


def test_start_shows_what_others_left_and_links_the_work(on, srv):
    team.sync()
    talk = Talk(on)
    got = given(talk("SessionStart", source="startup"))
    assert "C-7 FAKE 남의 일" in got and "[확인 전] R-9" in got and "FAKE-나 · pi 1.0" in got and "저절로 모이지 않습니다" in got and "근거 확인 필요" in got
    talk("PostToolUse", tool_name=NAME + "work_open", tool_input={"project": "FAKE", "work": "C-7"}, tool_response='{"data": {"id": "C-7", "title": "x"}}')
    t = Desk(on).create("FAKE 이어서")
    talk("PostToolUse", tool_name="mcp__share-info__work_start", tool_input={"title": "FAKE 이어서"}, tool_response=f"작업 번호: T-{t}")
    Desk(on).note(t, "next", "FAKE")
    team.sync()
    assert srv.bodies()[0]["call"]["work"] == "C-7"                                       # 서버에 같은 일이 둘 생기지 않는다


def test_verify_attaches_what_this_computer_saw(on, srv, monkeypatch):
    monkeypatch.chdir(on.root)
    desk = Desk(on)
    from share_info import checks
    checks.propose(on, "tests", "python -c pass", "person")
    t = desk.create("FAKE 일", criteria=[{"check": "tests"}])
    srv_mcp = Mcp(str(on.root))
    srv_mcp.work_start(task=f"T-{t}")
    srv_mcp.work_note(f"T-{t}", "progress", "FAKE 한 일")
    assert "통과" in srv_mcp.work_verify(f"T-{t}", "FAKE 다 함")
    team.sync(all_now=True)
    e, = srv.bodies("/api/evidence")
    assert e["work"] == 1 and e["items"][0]["name"] == "tests" and e["items"][0]["how"] == "run" and "python -c" not in json.dumps(e)


def test_offline_everything_local_still_works(on, srv):
    srv.srv.shutdown()
    srv.srv.server_close()
    desk = Desk(on)
    t = desk.create("FAKE 일")
    desk.note(t, "next", "FAKE")
    assert "다시 보냅니다" in team.sync() and left(on) == 1 and desk.view(t).next == "FAKE"
    with pytest.raises(Refused):
        common.outgoing(on, 99)


def test_a_person_who_syncs_waits_for_the_one_already_sending(on, srv):
    """도구가 닫히며 뜬 보내기가 아직 도는 순간에 사람이 부른 sync 도 그냥 돌아서지 않는다. 뒤에서 뜬 것은 기다리지 않는다."""
    Desk(on).note(Desk(on).create("FAKE 일"), "next", "FAKE 기다리던 것")
    held, let = threading.Event(), threading.Event()

    def other():
        with team._only_one() as mine:
            assert mine
            held.set()
            let.wait(10)
    t = threading.Thread(target=other)
    t.start()
    assert held.wait(5) and "보내는 중" in team.sync() and not srv.bodies()
    threading.Timer(0.6, let.set).start()
    said = team.sync(all_now=True)
    t.join()
    assert "보내는 중" not in said and [b["call"]["items"][0]["text"] for b in srv.bodies()] == ["FAKE 기다리던 것"] and left(on) == 0
