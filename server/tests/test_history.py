"""이력 받기, 겹침, 가리기, 다시 정한 것, 찾기. 모두 FAKE."""
import json
import re

import httpx
import pytest
from conftest import KEY, at, pack, thing


def test_what_is_received_is_shown(me):
    sid = me.send(thing("done", "FAKE 변환 함수를 만들었다"), thing("decision", "FAKE 단위는 mm", why="FAKE 도면이 mm 라서", said=True), thing("failed", "FAKE 반올림으로는 안 됨", files=["src/a.py"]), thing("next", "FAKE 음수 처리"),
                  title="FAKE 변환 함수를 만들었다", tool="copilot-cli", commits=[{"id": "a1b2c3d4e5f6", "title": "FAKE 커밋"}], checks=[{"name": "pytest", "result": "pass", "at": at()}], files=["src/a.py", "/etc/x", "../y"])
    home, project, page = me.page("/"), me.page(f"/p/{me.pid}?show=log"), me.page(f"/s/{sid}")
    assert "FAKE 변환 함수를 만들었다" in home and "FAKE 프로젝트" in home
    for want in ("FAKE 단위는 mm", "FAKE 도면이 mm 라서", "FAKE 반올림으로는 안 됨", "FAKE 음수 처리", "Copilot CLI", "내가 말함", "확인 전", "나만 보임", "pytest 통과", "a1b2c3d4e"):
        assert want in project, want
    assert "src/a.py" in page and "/etc/x" not in page and "../y" not in page
    wiki = me.page(f"/p/{me.pid}")
    assert all(x in wiki for x in ("FAKE 단위는 mm", "FAKE 음수 처리", "FAKE 반올림으로는 안 됨", "AZURE_OPENAI_ENDPOINT")) and "FAKE 음수 처리" in me.page(f"/p/{me.pid}?show=all")
    got = {x["text"]: x for x in me.api("brief", project=KEY)["items"]}
    assert got["FAKE 단위는 mm"]["basis"] == "사람이 말함" and got["FAKE 단위는 mm"]["why_by"] == "에이전트가 적음" and "확인 전" in got["FAKE 반올림으로는 안 됨"]["basis"] and "FAKE 변환 함수를 만들었다" not in got


def test_sending_again_changes_nothing_and_later_things_are_added(me):
    a, b = thing(text="FAKE 하나"), thing(text="FAKE 둘")
    one = me.send(a)
    assert me.send(a) == one and me.send(a, {**b}, title="FAKE 새 제목", ended=at()) == one
    page = me.page(f"/s/{one}")
    assert page.count(">FAKE 하나<") == 1 and page.count(">FAKE 둘<") == 1 and "FAKE 새 제목" in page
    me.send(a, n=2)
    assert me.texts().count("FAKE 하나") == 1                    # 다른 세션에서 또 한 같은 말은 목록에 한 번만


def test_later_words_fill_in_but_do_not_overwrite(me):
    me.send(thing(text="FAKE 방식"))
    me.send(thing(text="FAKE 방식", why="FAKE 까닭", why_said=True, said=True, files=["a.py"]))
    me.send(thing(text="FAKE 방식", why="FAKE 다른 까닭"))
    x = me.api("brief", project=KEY)["items"][0]
    assert (x["why"], x["why_by"], x["basis"], x["files"]) == ("FAKE 까닭", "사람이 말함", "사람이 말함", ["a.py"])


def test_deciding_again_replaces_only_my_own_words(me):
    me.send(thing(text="FAKE 단위 = mm", said=True, at=at(hours=2)))
    me.send(thing(text="FAKE 단위 = cm", at=at(hours=1)), n=2)      # AI 만 한 말
    assert set(me.texts()) == {"FAKE 단위 = mm", "FAKE 단위 = cm"}
    me.send(thing(text="FAKE 단위 = inch", said=True, at=at(minutes=1)), n=3)
    assert me.texts() == ["FAKE 단위 = inch"]
    page = me.page(f"/p/{me.pid}?show=all")
    assert page.count("바뀜") == 2 and "FAKE 단위 = mm" in me.page(f"/i/{me.item('FAKE 단위 = inch')}")
    me.send(thing(text="FAKE 단위 = 늦게 온 옛말", said=True, at=at(hours=3)), n=4)
    assert me.texts() == ["FAKE 단위 = inch"]


def test_secrets_never_reach_the_disk(me, server):
    me.send(thing(text="FAKE 서버 비밀번호: hunter2hunter2", why="메일 fake.kim@example.com"), title="FAKE token=abcdEFGH12345678", commits=[{"id": "abcdef1", "title": "password=qwer1234!"}])
    assert not [w for w in (b"hunter2", b"fake.kim", b"abcdEFGH", b"qwer1234") if w in server.stored()]
    assert "[가림" in me.texts()[0]


@pytest.mark.parametrize("bad", [{"transcript": "FAKE-원문"}, {"prompts": ["FAKE-원문"]}, {"items": [{**thing(), "output": "FAKE-원문"}]}, {"items": [thing(text="FAKE-원문" * 100)]}, {"items": [thing(kind="chat", text="FAKE-원문")]}, {"items": "FAKE-원문"},
                                 {"items": [thing(at="FAKE-원문")]}, {"session": "x"}, {"tool": "FAKE-원문"}, {"started": None}, {"files": ["x" * 400]}, {"title": ""}, {"items": [thing()] * 301}])
def test_talk_and_odd_shapes_are_not_taken(me, server, bad):
    assert "FAKE-원문" not in me.refused("session", **{**pack(thing()), **bad})
    assert "FAKE-원문".encode() not in server.stored() and me.api("brief", project=KEY)["sessions"] == []


def test_not_json_is_refused_quietly(me, server):
    head = {"Authorization": f"Bearer {me.token}"}
    for body in (b"FAKE-raw", b"[1]", b"\xff", b"[" * 100_000):
        assert httpx.post(f"{server.url}/api/session", content=body, headers=head).status_code == 409
    assert httpx.post(f"{server.url}/api/session", content=b"x" * (1 << 20) + b"xx", headers=head).status_code == 413
    assert b"FAKE-raw" not in server.stored()


def test_find(me):
    other = "0" * 64
    me.turn_on(other, "FAKE 둘째 프로젝트")
    sid = me.send(thing(text="FAKE 저장은 파일로 한다", why="FAKE 설정이 간단해서", files=["src/config.py"]), commits=[{"id": "deadbeef1234", "title": "FAKE 커밋 글"}], files=["src/only.py"])
    me.send(thing(text="FAKE 저장은 표로 한다"), key=other, n=2)
    hits = lambda q: [x["text"] for x in me.api("find", q=q)["items"]]  # noqa: E731
    assert set(hits("저장에서")) >= {"FAKE 저장은 파일로 한다", "FAKE 저장은 표로 한다"} and hits("간단해서") == ["FAKE 저장은 파일로 한다"]
    assert hits("deadbeef") == ["FAKE 세션 1"] == hits("only.py") and hits("없는낱말이다") == [] == hits("  ")
    page = me.page(f"/find?q=저장&p={me.pid}")
    assert "파일로" in page and "표로" not in page and f"/s/{sid}" in me.page("/find?q=deadbeef")
    assert "&lt;b&gt;" in me.page("/find?q=<b>") and "<b>&" not in me.page("/find?q=<b>")


def test_old_leftovers_fade_and_ended_ones_go(me):
    me.send(thing("next", "FAKE 오래된 일", at=at(days=40)), thing("next", "FAKE 할 것"), thing("blocked", "FAKE 막힌 것"))
    assert set(me.texts()) == {"FAKE 할 것", "FAKE 막힌 것"}
    me.do(f"/i/{me.item('FAKE 할 것')}/do", "end")
    assert me.texts() == ["FAKE 막힌 것"]
    me.send(thing("next", "FAKE 할 것"), thing("blocked", "FAKE 막힌 것"))      # 같은 세션을 다시 보내도 끝난 채다
    assert me.texts() == ["FAKE 막힌 것"]


def test_many_sessions_page_by_page(me):
    for n in range(45):
        me.send(thing(text=f"FAKE 것 {n:02}"), n=n, ended=at(minutes=100 - n))
    first = me.page(f"/p/{me.pid}?show=log")
    more = re.search(r'href="(/p/\d+\?show=log&amp;before=[^"]+)"', first)[1]
    assert "FAKE 것 44" in first and "FAKE 것 04" not in first
    second = me.page(more.replace("&amp;", "&"))
    assert all(f"FAKE 것 {n:02}" in second for n in range(5)) and "FAKE 것 05" not in second and json.dumps(second).count("before=") == 0


def test_left_work_ends_when_replaced_or_done(me):
    """세션에서 남은 일을 다시 적으면 앞의 것은 끝난 것이고, 다른 세션에서 같은 말로 했다고 적어도 끝난다."""
    me.send(thing("next", "FAKE 하나"), thing("next", "FAKE 둘"))
    me.send(thing("next", "FAKE 둘"), thing("next", "FAKE 셋"))
    left = lambda: {x["text"] for x in me.api("brief", project=KEY)["items"] if x["kind"] == "next"}  # noqa: E731
    assert left() == {"FAKE 둘", "FAKE 셋"}
    me.send(thing("done", "FAKE 둘", at=at()), n=2)
    assert left() == {"FAKE 셋"}
