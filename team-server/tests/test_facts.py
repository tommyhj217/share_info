"""대화에서 말한 지식이 모이는 길. 서버를 띄우고 HTTP 로 붙는다. AI 의 답은 시험이 정한다. 모두 FAKE."""
import re

import pytest
from fake_azure import auto, decision
from test_decisions import Pc, nowhere

from team_knowledge.summarize import Check, Known, Line

pytestmark = pytest.mark.together

MON, TUE = "이 표는 매주 월요일에 새로 나와", "이 표는 매주 화요일에 새로 나와"


def told(fake, p, line, *before, text=None, quote=None, of="", topic="표 갱신", ds=()):
    fake.reply = lambda _: {**auto(""), "goal": {"text": "", "lines": []}, "decisions": list(ds), "facts": [{"topic": topic, "text": text or line, "said_quote": quote or line, "of": of}]}
    told.pc = Pc(p)
    told.n += 1
    told.pc.n = told.n
    return told.pc.send(*before, ("U", line))["decisions"]


told.n = 500


def mine(p, words="표"):
    return p.call("knowledge_search", query=words).get("only_me", [])


def test_kept_for_me_only_until_i_lift_it(team, fake):
    server, a, b = team
    did = told(fake, a, MON)[0]["id"]
    got, = mine(a)
    assert got["decision"] == f"[말한 것] {MON}" and got["scope"].startswith("나만 보임") and MON in a.web.get("/k").text and MON in a.web.get("/r").text and MON in a.web.get(f"/d/{did}").text
    space = re.search(r'name="project" value="(\d+)"', a.web.get("/r").text)[1]
    a.post("/r/do", do="auto", project=space, decisions="1", records="1")
    told(fake, a, "저장소 이름은 늘 소문자로 적혀 있어", topic="저장소 이름")                       # 자동 공유를 켜도 지식은 나만 본다
    for look in (lambda: str(b.call("knowledge_search")), lambda: str(b.call("decision_search")), lambda: str(told.pc.__class__(b).known()), lambda: b.web.get("/k").text, lambda: b.web.get("/r?team=1").text, lambda: b.web.get("/changes").text):
        assert "월요일" not in look() and "소문자" not in look() and f"D-{did}" not in look()
    assert b.web.get(f"/d/{did}").status_code == 409 and b.post(f"/d/{did}/do", do="lift").status_code == 409
    assert a.call("decision_search")["total"] == 0 and len([x for x in Pc(a).known() if x.get("kind") == "fact"]) == 2      # 결정과 섞이지 않고, 내 PC 는 받는다
    assert a.post(f"/d/{did}/do", do="share").status_code == 409 and a.post(f"/d/{did}/do", do="confirmed").status_code == 409
    k = a.post(f"/d/{did}/do", do="lift").headers["location"]
    assert b.call("knowledge_search", query="표")["proposals_not_shown"] == 1 and "승인" in b.web.get(k).text and MON in b.web.get(k).text      # 팀에는 제안으로
    assert b.post(k + "/decide", do="approve", revision="1").status_code == 303 and b.call("knowledge_search", query="표")["total"] == 1


def test_what_i_correct_later_changes_the_same_fact(team, fake):
    _, a, b = team
    did = told(fake, a, MON)[0]["id"]
    assert told(fake, a, "이 표는 월요일이 아니라 화요일에 새로 나와", text="이 표는 화요일에 새로 나와", of=f"D-{did}") == [{"id": did, "line": 1, "said_line": 1, "why_line": 0, "changed": True}]
    assert f"이미 있는 지식:\nD-{did} (표 갱신) {MON}" in fake.seen[-1]["input"]
    got, = mine(a)
    page = a.web.get(f"/d/{did}").text
    assert got["decision"] == "[말한 것] 이 표는 화요일에 새로 나와" and "내용의 이력" in page and MON in page and a.call("decision_read", id=f"D-{did}")["before"][0]["decision"] == f"[말한 것] {MON}"
    seq = re.search(r"/changes/(\d+)/undo", a.web.get("/changes").text)[1]
    assert a.post(f"/changes/{seq}/undo").status_code == 303 and mine(a)[0]["decision"] == f"[말한 것] {MON}"


def test_lifting_again_changes_only_my_sentence(team, fake):
    _, a, b = team
    did = told(fake, a, MON)[0]["id"]
    k = a.post(f"/d/{did}/do", do="lift").headers["location"]
    b.post(k + "/decide", do="approve", revision="1")
    b.call("knowledge_append", id=f"K-{k[3:]}", base_revision=1, text="FAKE 동료가 덧붙인 글")
    b.post(k + "/decide", do="approve", revision="2")
    assert a.post(f"/d/{did}/do", do="lift").status_code == 409                                  # 이미 있는 내용
    told(fake, a, TUE, of=f"D-{did}")
    assert MON in b.call("knowledge_read", id=f"K-{k[3:]}")["body"]                              # 고쳐 말해도 팀의 글은 그대로
    assert a.post(f"/d/{did}/do", do="lift").headers["location"] == k
    got = b.call("knowledge_read", id=f"K-{k[3:]}", proposal=True)["body"]
    assert TUE in got and MON not in got and "동료가 덧붙인 글" in got and MON in b.call("knowledge_read", id=f"K-{k[3:]}")["body"]


def test_lifting_to_an_existing_topic_adds_to_it(team, fake):
    _, a, b = team
    b.call("knowledge_propose", scope="project", name="FAKE 과제", topic="표갱신", summary="FAKE 요약", body="FAKE 전부터 있던 글")
    did = told(fake, a, MON)[0]["id"]
    k = a.post(f"/d/{did}/do", do="lift").headers["location"]
    assert b.call("knowledge_read", id=f"K-{k[3:]}", proposal=True)["body"] == f"FAKE 전부터 있던 글\n\n{MON}"
    other = told(fake, a, "이름은 늘 소문자로 적혀 있어", topic="이름")[0]["id"]
    k = a.post(f"/d/{other}/do", do="lift_common").headers["location"]
    assert "공통" in b.web.get(k).text
    b.post(k + "/decide", do="hide")
    third = told(fake, a, "이름은 열 글자를 넘으면 안 돼", topic="이름")[0]["id"]
    assert "민감한 글" not in a.post(f"/d/{third}/do", do="lift").text and a.post(f"/d/{third}/do", do="lift_common").status_code == 409


def test_wiping_facts(team, fake):
    server, a, _ = team
    did = told(fake, a, "이 표는 늘 FAKE지울글자 폴더에 있어")[0]["id"]
    rec = re.search(r'value="r(\d+)"', a.web.get("/r").text)[1]
    assert a.post(f"/d/{did}/do", do="discard").status_code == 303 and a.post("/r/do", do="discard", pick=f"r{rec}").status_code == 303 and mine(a) == []
    server.stop()
    nowhere(server, "FAKE지울글자")
    server.start()


# ---- 무엇이 지식이 되나 (코드가 거르는 것)
def facts(lines, *ds, known=(), used=()):
    c = Check([Line(w, t, "", i) for i, (w, t) in enumerate(lines, 1)], [])
    return c.facts([{"topic": "표", "of": "", **d} for d in ds], [Known(f"D-{i}", "표", t) for i, t in enumerate(known, 1)], list(used))


@pytest.mark.parametrize("line,ok", [
    (MON, True), ("시험은 항상 두 번 돌려 줘", True), ("로그를 보려면 logs 폴더를 열면 돼", True), ("오류가 나면 먼저 로그를 봐", True), ("암호는 절대 화면에 띄우지 마", True),
    ("logs 폴더를 열어 줘", False), ("이번에는 표를 두 번 돌려 줘", False), ("지금은 표가 비어 있어", False), ("오늘은 표가 늦게 나와", False), ("이 표는 월요일에 나오는 것 같아", False),
    ("이 표는 월요일에 나오나요", False), ("이 표는 월요일에 나와?", False), ("아마 이 표는 월요일에 나와", False), ("이 표는 월요일에 나올 수도 있어", False),
])
def test_lasting_words_only(line, ok):
    assert len(facts([("U", line)], {"text": line, "said_quote": line})[0]) == ok


@pytest.mark.parametrize("who,line,d", [
    ("A", MON, {"text": MON, "said_quote": MON}), ("P", MON, {"text": MON, "said_quote": MON}), ("N", MON, {"text": MON, "said_quote": MON}),
    ("U", "표를 봐", {"text": MON, "said_quote": MON}),                                         # 하지 않은 말
    ("U", MON, {"text": "이 표는 매주 화요일에 갱신된다", "said_quote": "월요일에 새로"}),        # 말한 것과 다른 내용을 토막 인용으로
    ("U", "이 표는 새로 나오지 않아", {"text": "이 표는 새로 나와", "said_quote": "이 표는 새로 나오"}),      # 뒤집은 말
])
def test_only_what_i_said(who, line, d):
    assert facts([(who, line)], d) == ([], [])


def test_my_words_win_over_the_paraphrase():
    got, _ = facts([("U", MON)], {"text": "해당 자료는 주간 단위로 갱신됨", "said_quote": MON})
    assert got[0]["what"] == MON


def test_corrections_and_neighbours():
    assert [x["what"] for x in facts([("U", TUE)], {"text": TUE, "said_quote": TUE, "of": "D-1"}, known=[MON])[1]] == [TUE]
    for line in ("이 표는 관리자만 새로 만들어", "로그는 logs 폴더에 있어"):                       # 같은 것의 다른 이야기, 다른 것의 이야기
        new, changed = facts([("U", line)], {"text": line, "said_quote": line, "of": "D-1"}, known=[MON])
        assert not changed and new[0]["what"] == line
    assert facts([("U", MON)], {"text": MON, "said_quote": MON}, known=[MON]) == ([], [])       # 같은 말은 또 쌓지 않는다
    assert facts([("U", MON)], {"text": MON, "said_quote": MON}, used=["이표는매주월요일에새로나와"]) == ([], [])      # 결정이나 이유로 쓴 말
    new, changed = facts([("U", MON), ("U", f"정정할게. {TUE}")], {"text": MON, "said_quote": MON}, {"text": TUE, "said_quote": TUE, "of": "#1"})
    assert [x["what"] for x in new] == [MON] and [(x["of"], x["what"]) for x in changed] == [("#1", TUE)]


def test_decisions_and_facts_together(team, fake):
    _, a, _ = team
    J = "저장은 json으로 하자"
    got = told(fake, a, f"{J}. {MON}", quote=MON, text=MON, ds=[decision(topic="저장", what=J, lines=[1], said_quote=J)])
    assert len(got) == 2 and a.call("decision_search")["total"] == 1 and len(mine(a)) == 1
