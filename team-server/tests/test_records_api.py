"""PC 의 보관함이 쓰는 길: 늦게 온 기록, 직접 돌린 확인, 친 글과 맞춰 본 결과. 권한은 부를 때마다 다시 본다. 모두 FAKE."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
import pytest
from conftest import PW, Person, Server
from test_access import NAME, make, role
from test_decisions import Pc
from test_evidence import RUN
from test_works import ai, item, share

AT = "2026-12-29T03:00:00+00:00"


def late(pc, *items, key="fake-key-0001", status=200, **kw):
    call = {"project": NAME, "items": list(items), **kw.pop("call", {})}
    r = pc.req("POST", "/api/records", json={"key": key, "at": AT, "app": "claude-code 9.9", "call": call, **kw})
    assert r.status_code == status, r.text
    return r.json()


def prove(pc, work, *runs, status=200, **kw):
    r = pc.req("POST", "/api/evidence", json={"project": pc.key, "work": work, "at": AT, "commit": "abc1234def", "dirty": False, "items": list(runs or (RUN,)), "cautions": [], **kw})
    assert r.status_code == status, r.text
    return r.json()


def test_a_late_record_keeps_its_time_and_comes_once(two):
    a, b = two
    share(a, b)
    pa = Pc(a, name=NAME)
    got = late(pa, item("next", "FAKE 끊긴 동안 적은 것"))
    assert late(pa, item("next", "FAKE 끊긴 동안 적은 것"))["again"] and late(pa, item("next", "FAKE 바뀐 글"), status=409)
    with ThreadPoolExecutor(6) as ex:
        same = list(ex.map(lambda _: late(pa, item("next", "FAKE 둘이 함께 보냄"), key="fake-key-0002"), range(6)))
    assert len({x["saved"][0]["id"] for x in same}) == 1
    one = b.call("record_find", project=NAME, id=got["saved"][0]["id"])
    assert one["at"] == AT and one["received"] > AT and one["ai"].startswith("claude-code 9.9")
    late(pa, item("next", "FAKE 저장소로 찾음"), key="fake-key-0003", repo=pa.key, call={"project": "아무 이름"})             # 켜 둔 저장소는 지문으로
    assert b.call("record_find", project=NAME)["total"] == 3
    assert late(pa, item(), key="fake-key-0004", call={"project": "FAKE 없는 과제"}, status=409)["error"]


def test_the_same_call_by_mcp_and_by_the_queue_is_one(two):
    a, _ = two
    make(a)
    ai(a, "claude-code")("record_save", key="toolu_FAKE_1234", project=NAME, items=[item("next")])
    assert late(Pc(a, name=NAME), {"kind": "next", "text": item()["text"]}, key="toolu_FAKE_1234")["again"]            # 저장은 됐는데 답이 끊겼던 것


def test_a_late_record_does_not_overwrite_newer_ones(two):
    a, b = two
    share(a, b)
    b.call("work_open", project=NAME, title="FAKE 일")
    b.call("record_save", project=NAME, work="C-1", items=[item("next", "FAKE 새 글")])
    pa = Pc(a, name=NAME)
    assert "나중 것" in late(pa, item("next", "FAKE 옛 글", replaces="R-1"), status=409)["error"]
    late(pa, item("done", "FAKE 옛 보고"), key="fake-key-0005", call={"work": "C-1"})
    assert b.name in b.call("project_open", project=NAME)["works"][0]["working_now"]


def test_removed_while_offline_nothing_gets_in_and_nothing_leaks(server, two):
    a, b = two
    pid = share(a, b)
    pb = Pc(b, name=NAME)
    b.call("work_open", project=NAME, title="FAKE 일")
    first = late(pb, item("next", "FAKE 전에 저장한 것"))
    role(a, pid, b, "none")
    for r in (late(pb, item("next", "FAKE 기다리던 것"), key="fake-key-0009", status=409), late(pb, item("next", "FAKE 전에 저장한 것"), status=409), late(pb, item("next", "FAKE"), key="fake-key-0010", repo=pb.key, status=409), prove(pb, 1, status=409)):
        assert NAME not in json.dumps(r, ensure_ascii=False) and first["saved"][0]["id"] not in str(r) and a.name not in str(r)
    assert pb.req("GET", f"/api/brief?project={pb.key}").text == pb.req("GET", f"/api/brief?project={'9' * 64}").text and pb.req("POST", "/api/said", json={"project": pb.key, "ids": [{"id": "R-1", "what": True}]}).status_code == 409
    assert "기다리던 것" not in str(a.call("record_find", project=NAME)) and "FAKE 기다리던 것".encode() not in server.stored()
    role(a, pid, b, "write")
    late(pb, item("next", "FAKE 기다리던 것"), key="fake-key-0009")                         # 다시 더하면 두었던 것이 들어간다
    assert a.call("record_find", project=NAME, query="기다리던")["total"] == 1


def test_only_the_program_makes_a_checked_result(two):
    a, b = two
    share(a, b)
    pa = Pc(a, name=NAME)
    a.call("work_open", project=NAME, title="FAKE 일")
    a.call("record_save", project=NAME, work="C-1", items=[item("check", "FAKE 시험 12개 모두 통과", basis="FAKE 직접 돌림"), item("done", "FAKE 다 함")])
    w = b.call("project_open", project=NAME)
    assert w["checked"]["results"] == [] and [x["who_said"] for x in w["notes"]["did"]] == ["AI가 적음"] * 2
    prove(pa, 1)
    prove(pa, 1)
    got = b.call("work_open", project=NAME, work="C-1")
    assert len(got["checked"]["results"]) == 1 and got["checked"]["results"][0]["passed"] is True and got["checked"]["results"][0]["commit"] == "abc1234def" and got["state"].startswith("하는 중")
    prove(pa, 1, {**RUN, "result": "fail"}, at="2026-12-29T04:00:00+00:00")
    assert b.call("work_open", project=NAME, work="C-1")["checked"]["results"][0]["passed"] is False and "봐야 함" in a.web.get("/c/1").text
    assert "없습니다" in prove(pa, 99, status=409)["error"] and pa.req("POST", "/api/evidence", json={"project": pa.key, "at": AT, "items": [], "cautions": []}).status_code in (400, 409)


def test_said_is_raised_only_by_the_authors_own_pc(two):
    a, b = two
    share(a, b)
    pa, pb = Pc(a, name=NAME), Pc(b, name=NAME)
    a.call("record_save", project=NAME, items=[item("next", "FAKE 말 하나", by="user"), item("decision", "FAKE 결정", why="FAKE 까닭", by="user"), item("next", "FAKE AI 의 말")])
    up = {"project": pa.key, "ids": [{"id": "R-1", "what": True}, {"id": "D-1", "what": True, "why": False}, {"id": "R-2", "what": True}]}
    assert pb.req("POST", "/api/said", json=up).json() == {"matched": 0} and pa.req("POST", "/api/said", json=up).json() == {"matched": 2}
    got = {x["id"]: x for x in b.call("record_find", project=NAME)["items"]}
    assert got["R-1"]["who_said"] == "사람이 말함" and got["R-2"]["who_said"] == "AI가 적음" and got["D-1"]["why_said"] == "사람이 말했다고 AI가 적음" and got["D-1"]["who_said"] != got["D-1"]["why_said"]
    assert pa.req("POST", "/api/said", json=up).json() == {"matched": 0}


def test_plain_http_does_not_carry_notes_for_two(tmp_path):
    s = Server(tmp_path)
    s.env["TK_BASE_URL"] = f"http://fake-server.test:{s.port}"
    s.start()
    try:
        s.url, real = "http://fake-server.test:1", s.url
        link = re.search(r"/join/\S+", s.cmd("add", "FAKE-가"))[0]
        s.url = real
        httpx.post(real + link, data={"password": PW, "again": PW})
        a = Person(s, "FAKE-가")
        make(a)
        a.call("record_save", project=NAME, items=[item("next")])
        s.cmd("add", "FAKE-나")
        assert "HTTPS" in a.refused("record_save", project=NAME, items=[item("next", "FAKE 둘째")]) and late(Pc(a, name=NAME), item(), status=503)["later"]
        assert a.call("record_find", project=NAME)["total"] == 1
    finally:
        s.stop()


@pytest.mark.parametrize("bad", [{"key": "x"}, {"call": {"project": "x", "items": [], "extra": 1}}, {"member": 1}])
def test_strange_fields_are_refused(two, bad):
    pa = Pc(two[0], name=NAME)
    assert pa.req("POST", "/api/records", json={"key": "fake-key-0001", "at": AT, "call": {"project": NAME, "items": [item()]}, **bad}).status_code in (400, 409)
