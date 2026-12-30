"""나중에 한 말로 기존 결정이 바뀌는 길. 서버를 띄우고 HTTP 로 붙는다. AI 의 답은 시험이 정한다. 모두 FAKE."""
import re

import pytest
from fake_azure import auto, decision
from test_decisions import Pc, ids, nowhere

pytestmark = pytest.mark.together

J, WHY = "저장은 json으로 하자", "사람이 열어 보기 쉬워서"


def answers(fake, *ds):
    fake.reply = lambda _: {**auto(""), "goal": {"text": "", "lines": []}, "decisions": [decision(**{"topic": "저장", "lines": [1], **d}) for d in ds]}


def start(fake, p, share=False):
    """'저장은 json으로 하자. 이유는 …' 이 든 첫 세션."""
    answers(fake, {"what": J, "said_quote": J, "why": WHY, "why_quote": WHY})
    did, = ids(Pc(p).send(("U", f"{J}. 이유는 {WHY}")))
    if share:
        p.post("/r/do", do="share", pick=f"d{did}")
    return did


def say(fake, p, line, *before, **d):
    """그 뒤의 다른 세션. d 는 AI 가 답한 결정 하나."""
    answers(fake, {"lines": [len(before) + 1], **d})
    pc = Pc(p)
    pc.n = say.n = say.n + 1
    return pc.send(*before, ("U", line))


say.n = 100
Y = "저장은 yaml로 바꾸자"


def look(p, did):
    got = p.call("decision_read", id=f"D-{did}")
    return got["decision"], got["why"], got["state"], [(b["decision"], b["why"]) for b in got["before"]]


def test_a_later_change_goes_into_the_same_decision(team, fake):
    _, a, _ = team
    did = start(fake, a)
    got = say(fake, a, f"{Y}. 이유는 설명을 적을 수 있어서", what=Y, said_quote=Y, of=f"D-{did}", why="설명을 적을 수 있어서", why_quote="설명을 적을 수 있어서")
    assert f"D-{did} (저장) {J} / 이유: {WHY}" in fake.seen[-1]["input"]                       # 모델이 기존 결정을 보고 답한다
    assert [(d["id"], d["changed"]) for d in got["decisions"]] == [(did, True)] and a.call("decision_search")["total"] == 1
    assert look(a, did) == (f"[말한 것] {Y}", "[말한 것] 설명을 적을 수 있어서", "확인 전", [(f"[말한 것] {J}", f"[말한 것] {WHY}")])
    page = a.web.get(f"/d/{did}").text
    assert "내용과 이유의 이력" in page and J in page and "내 말로 바꿈" in page and "바꾸거나 이유를 더한 것" in a.web.get("/r").text
    say(fake, a, Y, what=Y, said_quote=Y, of=f"D-{did}")                                        # 같은 말을 또 해도 이력이 늘지 않고 이유도 남는다
    assert look(a, did)[1] == "[말한 것] 설명을 적을 수 있어서" and len(look(a, did)[3]) == 1
    seq = re.search(r"/changes/(\d+)/undo", a.web.get("/changes").text)[1]
    assert a.post(f"/changes/{seq}/undo").status_code == 303 and look(a, did)[:2] == (f"[말한 것] {J}", f"[말한 것] {WHY}")
    assert look(a, did)[3] == [(f"[말한 것] {Y}", "[말한 것] 설명을 적을 수 있어서")]             # 되돌려도 바꿨던 내용이 이력에 있다


def test_the_old_reason_does_not_stay_on_new_content(team, fake):
    _, a, _ = team
    did = start(fake, a)
    say(fake, a, Y, ("A", "yaml 은 설명을 적을 수 있어서 낫습니다"), what=Y, said_quote=Y, of=f"D-{did}", why="설명을 적을 수 있어서", why_quote="설명을 적을 수 있어서")
    assert look(a, did)[:2] == (f"[말한 것] {Y}", "[이유 미확인]")                               # AI 가 댄 이유로 내 이유를 덮지 않는다


@pytest.mark.parametrize("line,d", [
    ("저장 부분을 봐줘", {"what": "저장은 yaml로 한다"}),                                        # AI 의 짐작
    ("저장 부분을 봐줘", {"what": Y, "said_quote": Y}),                                          # 하지 않은 말
    ("저장은 yaml로 바꿀까?", {"what": "저장은 yaml로 바꾼다", "said_quote": "저장은 yaml로 바꿀까?"}),
    ("저장은 yaml로 바꿀까?", {"what": "저장은 yaml로 바꿀", "said_quote": "저장은 yaml로 바꿀"}),       # 물음표를 잘라 옴
    ("저장은 yaml로 바꾸자는 말도 있는데 고민이야", {"what": Y, "said_quote": Y}),
    ("저장은 yaml로 바꾸지 말자", {"what": "저장은 yaml로 바꾸", "said_quote": "저장은 yaml로 바꾸"}),
    ("나중에 저장은 yaml로 바꾸자", {"what": Y, "said_quote": Y}),
    ("시험은 yaml로 바꾸자", {"what": "시험은 yaml로 바꾸자", "said_quote": "시험은 yaml로 바꾸자"}),      # 다른 결정 이야기
    ("저장 폴더 이름은 out으로 하자", {"what": "저장 폴더 이름은 out으로 하자", "said_quote": "저장 폴더 이름은 out으로 하자"}),
])
def test_nothing_is_overwritten_without_my_words(team, fake, line, d):
    _, a, _ = team
    did = start(fake, a)
    say(fake, a, line, of=f"D-{did}", **d)
    assert look(a, did) == (f"[말한 것] {J}", f"[말한 것] {WHY}", "확인 전", [])


def test_a_bare_yes_stays_a_separate_decision(team, fake):
    _, a, _ = team
    did = start(fake, a)
    new, = ids(say(fake, a, "응", ("A", "저장은 yaml로 바꿀까요?"), what="저장은 yaml로 바꾼다", lines=[1], agreed_line=2, of=f"D-{did}"))
    assert new != did and look(a, did)[3] == [] and look(a, new)[0].startswith("[동의함]")
    assert "바꿈</button>" in a.web.get("/pairs").text                                          # 사람이 고를 수 있게 나란히 보인다


def test_later_reasons(team, fake):
    _, a, _ = team
    answers(fake, {"what": J, "said_quote": J})
    did, = ids(Pc(a).send(("U", J)))
    assert look(a, did)[1] == "[이유 미확인]"
    say(fake, a, "저장을 json으로 한 이유는 설치할 게 없어서야", ("A", "저장은 빨라서 json이 맞습니다"), what=J, of=f"D-{did}", why="빨라서", why_quote="저장은 빨라서")
    assert look(a, did)[1] == "[이유 미확인]"                                                    # AI 의 이유는 붙지 않는다
    say(fake, a, f"저장을 json으로 한 이유는 {WHY}야", what=J, of=f"D-{did}", why="가독성", why_quote=f"이유는 {WHY}야")
    assert look(a, did)[1] == f"[말한 것] {WHY}야"                                               # 바꿔 적어도 내 말로
    say(fake, a, "저장을 json으로 한 이유는 백업이 쉬워서야", what="백업이 쉬워서야", said_quote="백업이 쉬워서야")        # 이유를 새 결정으로 나눠 와도
    assert look(a, did)[1] == f"[말한 것] {WHY}야, 백업이 쉬워서야" and a.call("decision_search")["total"] == 1
    say(fake, a, "저장을 json으로 한 이유는 그게 아니라 빨라서야", what=J, of=f"D-{did}", why="빨라서야", why_quote="빨라서야")
    assert look(a, did)[1] == "[말한 것] 빨라서야" and len(look(a, did)[3]) == 3                  # 앞의 이유를 거두면 바꾸고, 전의 것은 이력에


def test_an_unplaced_reason_waits_for_a_person(team, fake):
    _, a, _ = team
    H = "화면은 html로 하자"
    answers(fake, {"what": J, "said_quote": J}, {"topic": "화면", "what": H, "said_quote": H, "lines": [2]})
    one, two = ids(Pc(a).send(("U", J), ("U", H)))
    say(fake, a, "그렇게 정한 이유는 관리하기 편해서야", what=J, of=f"D-{one}", why="관리하기 편해서야", why_quote="관리하기 편해서야")
    assert look(a, one)[1] == look(a, two)[1] == "[이유 미확인]" and a.call("decision_search")["total"] == 2
    assert "붙일 결정을 고르지 못한 이유" in a.web.get("/r").text and "관리하기 편해서야" in a.web.get("/r").text
    assert a.post(f"/d/{two}/do", do="why", why="관리하기 편해서야").status_code == 303
    assert look(a, two)[1] == "[말한 것] 관리하기 편해서야" and "붙일 결정을 고르지 못한 이유" not in a.web.get("/r").text


def test_other_peoples_and_confirmed_decisions(team, fake):
    _, a, b = team
    did = start(fake, a, share=True)
    assert b.post(f"/d/{did}/do", do="confirmed").status_code == 303
    new, = ids(say(fake, b, Y, what=Y, said_quote=Y, of=f"D-{did}"))                            # 팀원의 결정은 그대로, 내 새 결정으로
    assert f"D-{did} " not in fake.seen[-1]["input"] and new != did and look(b, did)[2] == "확정"
    say(fake, a, Y, what=Y, said_quote=Y, of=f"D-{did}")
    assert look(b, did)[::2] == (f"[말한 것] {Y}", "확인 전")                                     # 내용이 바뀌면 확정이 풀린다
    seq = re.search(r"/changes/(\d+)/undo", a.web.get("/changes").text)[1]
    assert b.post(f"/changes/{seq}/undo").status_code == 409 and a.post(f"/changes/{seq}/undo").status_code == 303 and look(b, did)[::2] == (f"[말한 것] {J}", "확정")


def test_history_before_sharing_is_mine_only(team, fake):
    _, a, b = team
    did = start(fake, a)
    say(fake, a, Y, what=Y, said_quote=Y, of=f"D-{did}")
    a.post("/r/do", do="share", pick=f"d{did}")
    assert look(b, did)[3] == [] and J not in b.web.get(f"/d/{did}").text and WHY not in b.web.get(f"/d/{did}").text and len(look(a, did)[3]) == 1
    T = "저장은 toml로 바꾸자"
    say(fake, a, T, what=T, said_quote=T, of=f"D-{did}")
    assert [x[0] for x in look(b, did)[3]] == [f"[말한 것] {Y}"] and len(look(a, did)[3]) == 2      # 공유한 뒤의 것은 팀도 본다


def test_a_judged_pair_is_asked_again_after_a_change(team, fake):
    import time
    _, a, b = team
    did = start(fake, a, share=True)
    S = "저장은 json 파일로 하자"
    answers(fake, {"what": S, "said_quote": S})
    other, = ids(Pc(b).send(("U", S)))
    b.post("/r/do", do="share", pick=f"d{other}")
    assert a.post("/pairs", a=did, b=other, do="same").status_code == 303 and a.call("decision_search")["total"] == 1
    time.sleep(1.1)
    say(fake, a, Y, what=Y, said_quote=Y, of=f"D-{did}")
    assert a.call("decision_search")["total"] == 2                                              # 묶인 채로 바뀐 내용이 가려지지 않는다


def test_parts_resends_and_late_arrivals(team, fake):
    _, a, _ = team
    pa = Pc(a)
    answers(fake, {"what": J, "said_quote": J})
    did, = ids(pa.send(("U", J), session="e" * 16))
    answers(fake, {"what": "틀을 안 깔아도 돼서", "said_quote": "틀을 안 깔아도 돼서"})
    part = {"session": "e" * 16, "after": 10}
    pa.send(("A", "네"), ("U", "이유는 틀을 안 깔아도 돼서"), **part)                              # 나눠 보낸 뒷부분. 이 세션의 결정은 하나뿐이다
    assert look(a, did)[1] == "[말한 것] 틀을 안 깔아도 돼서"
    assert pa.send(("A", "네"), ("U", "이유는 틀을 안 깔아도 돼서"), **part)["again"] and len(look(a, did)[3]) == 1
    answers(fake, {"what": Y, "said_quote": Y, "of": f"D-{did}"})
    late = pa.body(("U", Y))
    late["lines"][0]["t"] = late["started"] = late["ended"] = "2026-12-01T00:00:00+00:00"      # 늦게 도착한 옛 세션
    assert pa.req("POST", "/api/sessions", json=late).status_code == 200 and look(a, did)[0] == f"[말한 것] {J}"


def test_typed_decision_updates_the_same_topic_without_ai(team, fake):
    _, a, _ = team
    pa = Pc(a)
    did, = ids(pa.send(said=[{"topic": "저장 형식", "what": "JSON", "why": "읽기 쉬워서"}]))
    got = pa.send(said=[{"topic": "저장형식", "what": "YAML", "why": "설명을 적을 수 있어서"}])
    assert ids(got) == [did] and look(a, did) == ("[말한 것] YAML", "[말한 것] 설명을 적을 수 있어서", "확인 전", [("[말한 것] JSON", "[말한 것] 읽기 쉬워서")]) and not fake.seen


def test_wiping_reaches_the_history(team, fake):
    server, a, _ = team
    X = "저장은 FAKE지울글자로 바꾸자"
    did = start(fake, a)
    say(fake, a, X, what=X, said_quote=X, of=f"D-{did}")
    say(fake, a, Y, what=Y, said_quote=Y, of=f"D-{did}")
    server.cmd("scrub", stdin="FAKE지울글자\n")
    nowhere(server, "FAKE지울글자")
    assert "yaml로".encode() in server.stored()
    records = [f"r{i}" for i in re.findall(r'value="r(\d+)"', a.web.get("/r").text)]
    assert a.post("/r/do", do="discard", pick=[f"d{did}", *records]).status_code == 303
    server.stop()
    nowhere(server, "yaml로", "json으로")
    server.start()
