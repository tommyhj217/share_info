"""해 봤지만 안 된 것: 근거와 파일이 맞을 때만 만들고, 본인이 공유한 것만 같은 프로젝트의 팀원에게. 모두 FAKE."""
from __future__ import annotations

import re

import pytest
from test_decisions import SQLITE, Pc

from team_knowledge.summarize import Check, Line

pytestmark = pytest.mark.together

ASK = ("U", "합계를 고쳐 줘")
NOTE = ("N", "해 봤지만 안 됨: 반올림으로 맞추기. 까닭: 합계가 1원 어긋남 (파일: src/store.py)")
TRY = {"what": "반올림으로 맞추기", "why": "합계가 1원 어긋남", "lines": [1], "files": ["src/store.py"]}


def tried(pc):
    return pc.req("GET", f"/api/decisions?project={pc.key}").json()["tried"]


def pick(page):
    return re.search(r'name="pick" value="d(\d+)"[^>]*><a[^>]*>src/store.py', page)[1]


def test_only_what_its_owner_shared_reaches_the_team(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    assert pa.send(ASK, NOTE)["decisions"] == [] and tried(pa) == tried(pb) == []
    mine = a.web.get("/r").text
    did = pick(mine)
    assert mine.count("반올림으로 맞추기") == 1 and "작업 메모에 적힘" in mine                      # 요약의 '실패' 와 겹쳐 보이지 않는다
    for page in ("/d", "/r?team=1", "/changes", "/review"):
        assert "반올림" not in b.web.get(page).text
    assert "tried" not in b.call("decision_search", file="src/store.py") and "없습니다" in b.refused("decision_read", id=f"D-{did}")
    assert b.post(f"/d/{did}/do", do="share").status_code == 409

    assert a.post("/r/do", do="share", pick=f"d{did}").status_code == 303
    got, = tried(pb)
    assert got == {"id": f"D-{did}", "kind": "tried", "project": "FAKE 과제", "did_not_work": "반올림으로 맞추기", "why": "합계가 1원 어긋남", "proof": "작업 메모에 적힘", "state": "확인 전",
                   "files": ["src/store.py"], "by": "FAKE-가", "decided": "2026-12-28"}
    assert pb.known() == []                                                                        # 전의 PC 도구가 결정으로 읽지 않는다
    assert b.call("decision_search", file="src/store.py")["tried"] == [got] and "tried" not in b.call("decision_search")
    assert b.call("decision_read", id=f"D-{did}")["did_not_work"] == "반올림으로 맞추기"
    assert "반올림으로 맞추기" in b.web.get("/d").text and "지금도 안 됨" in b.web.get(f"/d/{did}").text and "공유 거두기" not in b.web.get(f"/d/{did}").text

    assert b.post(f"/d/{did}/do", do="confirmed").status_code == 303 and tried(pa)[0]["state"] == "확정"
    assert b.post(f"/d/{did}/do", do="rejected").status_code == 303 and tried(pa) == []             # 이제 되는 것은 더 알리지 않는다
    assert b.post(f"/d/{did}/do", do="open").status_code == 303 and a.post(f"/d/{did}/do", do="unshare").status_code == 303 and tried(pb) == []


def test_agents_cannot_share_or_settle(team):
    _, a, _ = team
    assert not {t["name"] for t in a.rpc("tools/list").json()["result"]["tools"]} & {"decision_share", "decision_confirm"}


def test_automatic_sharing_is_its_own_switch(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    project = re.search(r'name="project" value="(\d+)"', a.web.get("/r").text)[1]
    a.post("/r/do", do="auto", project=project, decisions=1, records=1)
    pa.send(NOTE, SQLITE)
    assert tried(pb) == [] and len(pb.known()) == 1 and "반올림으로 맞추기 / 까닭" in b.web.get("/r?team=1").text       # 요약에 든 한 줄은 전처럼 요약과 함께 간다
    a.post("/r/do", do="auto", project=project, tried=1)
    pa.send(ASK, ("N", "해 봤지만 안 됨: 캐시 넣기 (파일: src/store.py)"), SQLITE)
    got, = tried(pb)
    assert got["did_not_work"] == "캐시 넣기" and got["why"] == "" and got["state"] == "확인 전" and len(pb.known()) == 1


def test_same_try_shows_once_and_discarding_wipes_the_summary_line_too(team):
    server, a, b = team
    pa = Pc(a)
    pa.send(ASK, NOTE)
    pa.send(ASK, NOTE)
    picks = re.findall(r'value="d(\d+)"', a.web.get("/r").text)
    a.post("/r/do", do="share", pick=[f"d{x}" for x in picks])
    got, = tried(pa)
    assert len(got["also"]) == 1
    b.post(f"/d/{picks[0]}/do", do="rejected")                                                     # 하나만 '이제 됨' 이라고 해도 똑같은 것까지 멈춘다
    assert tried(pa) == [] and a.post(f"/d/{picks[1]}/do", do="open").status_code == 303 and len(tried(pa)[0]["also"]) == 1
    a.post("/r/do", do="unshare", pick=[f"d{x}" for x in picks])
    a.post("/r/do", do="discard", pick=[f"d{x}" for x in picks])
    assert "반올림" not in a.web.get("/r").text and tried(pa) == [] and a.web.get(f"/d/{picks[0]}").status_code == 409


def test_same_words_on_other_files_stay_apart(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    for pc, f in ((pa, "a.py"), (pb, "b.py")):
        pc.send(ASK, ("N", f"해 봤지만 안 됨: 캐시 넣기 (파일: {f})"), files=[])                        # 고치지 않고 메모에만 적은 파일도
        did = re.search(r'value="d(\d+)"', pc.p.web.get("/r").text)[1]
        pc.p.post("/r/do", do="share", pick=f"d{did}")
    assert sorted(x["files"][0] for x in tried(pa)) == ["a.py", "b.py"]
    assert "이유가 빈 내 결정" not in a.web.get("/today").text


def test_every_one_can_be_reached_on_the_web(team):
    _, a, _ = team
    pa = Pc(a)
    for n in range(3):
        pa.send(ASK, *(("N", f"해 봤지만 안 됨: 방법{n}{i:02} 쓰기 (파일: src/store.py)") for i in range(3)))
    page = a.web.get("/d").text
    assert "안 된 것 9건 모두 보기" in page and page.count("해 봤지만 안 됨:") == 5 and a.web.get("/d?tried=1").text.count("해 봤지만 안 됨:") == 9
    assert a.web.get("/d?tried=1&query=방법201").text.count("해 봤지만 안 됨:") == 1 and a.web.get("/d?tried=1&offset=8").text.count("해 봤지만 안 됨:") == 1


def test_is_not_mixed_with_decisions(team):
    _, a, _ = team
    pa = Pc(a)
    d, = (x["id"] for x in pa.send(SQLITE, NOTE)["decisions"])
    did = pick(a.web.get("/r").text)
    assert a.post("/pairs", a=d, b=did, do="same").status_code == 409 and a.post(f"/d/{did}/do", do="why", why="x").status_code == 409 and a.post(f"/d/{did}/do", do="lift").status_code == 409
    assert f"D-{did}" not in a.web.get("/pairs").text and [x["id"] for x in pa.known()] == [f"D-{d}"]


@pytest.mark.parametrize(("lines", "change", "want"), [
    ([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py", k=1)], {}, ("ai", ["src/store.py"], "합계가 1원 어긋남")),
    ([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "확인 pytest → 실패", k=1), Line("E", "고침: src/store.py", k=1)], {"lines": [1, 2]}, ("check", ["src/store.py"], "합계가 1원 어긋남")),
    ([Line("U", "반올림으로 맞추기는 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py", k=1)], {}, ("said", ["src/store.py"], "합계가 1원 어긋남")),
    ([Line("U", "반올림으로 맞추기를 해 줘", k=1), Line("E", "고침: src/store.py", k=1), Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1)], {"lines": [1, 3]}, ("ai", ["src/store.py"], "합계가 1원 어긋남")),      # 시킨 것은 말한 것이 아니다
    ([Line("A", "src/store.py에서 반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py", k=2)], {}, ("ai", ["src/store.py"], "합계가 1원 어긋남")),
    ([Line("A", "반올림으로 맞추기를 했지만 안 됨", k=1), Line("E", "고침: src/store.py", k=1)], {}, ("ai", ["src/store.py"], "")),                       # 근거에 없는 까닭은 버린다
    ([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py", k=2)], {}, None),                                   # 다른 요청에서 고친 파일
    ([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py", k=1)], {"files": ["src/none.py"]}, None),
    ([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남", k=1), Line("E", "고침: src/store.py.bak", k=1)], {}, None),
])
def test_file_must_belong_to_the_try(lines, change, want):
    texts, got = Check(lines, ["src/store.py"]).tried([{**TRY, **change}])
    assert len(texts) == 1                                                                         # 파일이 없어도 내 요약에는 남는다
    assert [(g["proof"], g["files"], g["why"]) for g in got] == ([want] if want else []) and all((g["why_by"] == "said") == (want[0] == "said") for g in got)


def test_a_noted_file_is_only_for_the_try():
    c = Check([Line("N", "해 봤지만 안 됨: 캐시 넣기 (파일: load.py, ../x.py)"), Line("U", "저장은 json 으로 하자")], ["app.py"])
    assert c.tried([{"what": "캐시 넣기", "why": "", "lines": [1], "files": ["load.py", "../x.py"]}])[1][0]["files"] == ["load.py"]
    assert c.decision({"topic": "저장", "what": "저장은 json 으로 하자", "lines": [2], "said_quote": "저장은 json 으로 하자", "agreed_line": 0, "why": "", "why_quote": "", "alternatives": [], "files": ["load.py", "app.py"]})["files"] == ["app.py"]


@pytest.mark.parametrize("bad", [{"lines": []}, {"lines": [9]}, {"what": "전혀 다른 이야기 하나"}, {"what": "반올림으로 7번 맞추기"}, {"what": ""}])
def test_nothing_without_evidence(bad):
    assert Check([Line("A", "반올림으로 맞추기를 했지만 합계가 1원 어긋남 src/store.py")], ["src/store.py"]).tried([{**TRY, **bad}]) == ([], [])


