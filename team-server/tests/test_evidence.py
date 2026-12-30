"""'다 했다' 는 보고에 붙는 확인 결과: 누가 붙일 수 있나, 무엇이라고 보이나, 상태는 그대로인가. 모두 FAKE."""
from __future__ import annotations

import re
import sqlite3

import httpx2 as httpx
import pytest
from conftest import PW, Person, Server
from test_decisions import Pc
from test_tasks import do, new

RUN = {"name": "tests", "how": "run", "result": "pass", "tests": 12, "at": "2026-12-28T12:00:00.123+00:00", "commit": "abc1234def", "same": True}
SEEN = {"name": "pytest", "how": "seen", "result": "pass", "at": "2026-12-28T11:00:00+00:00", "same": True}


def done(p, tid=None, text="FAKE 다 했습니다"):
    tid = tid or new(p, "FAKE 할 일")
    return tid, int(p.call("task_report", id=f"W-{tid}", kind="done", text=text)["report"][2:])


def send(pc, rid, *items, status=200, **kw):
    r = pc.req("POST", "/api/evidence", json={"project": pc.key, "report": rid, "at": "2026-12-28T12:01:00.500+00:00", "commit": "abc1234def", "dirty": False, "items": list(items), "cautions": [], **kw})
    assert r.status_code == status, r.text
    return r.json()


def test_result_is_shown_beside_the_claim_and_only_a_person_ends_it(two):
    a, b = two
    pa = Pc(a)
    tid, rid = done(a)
    assert "확인 결과가 붙지 않았습니다" in a.web.get(f"/w/{tid}").text and "확인 결과가 붙지 않았습니다" in a.web.get("/review").text
    send(pa, rid, RUN)
    head, line = "확인 1개가 커밋 abc1234def 에서 모두 통과했습니다.", "tests: 통과, 시험 12개 (share-info 가 직접 돌림, 12-28 21:00, 커밋 abc1234def)"
    for p in two:                                                                                  # 보고를 보는 사람은 결과도 본다
        page = p.web.get(f"/w/{tid}").text
        assert head in page and line in page and "FAKE 과제 · 보고할 때의 커밋 abc1234def" in page
    assert head in a.web.get("/review").text and "확인 결과를 붙임" in a.web.get("/changes").text
    got = b.call("task_read", id=f"W-{tid}")
    assert got["reports"][0]["checks"] == [head, line] and got["state"] == "할 일" and got["reported"] == "다 했다고 함"      # 통과해도 끝나지 않는다
    do(a, tid, "done")
    assert b.call("task_read", id=f"W-{tid}")["state"] == "끝" and line in a.web.get(f"/w/{tid}").text


@pytest.mark.parametrize(("items", "kw", "want"), [
    ([], {}, "돌린 확인이 기록에 없습니다"),
    ([{**RUN, "result": "fail"}], {}, "통과했다고 볼 수 없는 확인이 있습니다: tests"),
    ([{**RUN, "result": "unknown"}], {}, "통과했다고 볼 수 없는"),
    ([RUN, {"name": "lint", "how": "run", "result": "none"}], {}, "통과했다고 볼 수 없는 확인이 있습니다: lint"),
    ([{**RUN, "same": False}], {}, "통과한 뒤 코드가 바뀌었거나"),
    ([{**RUN, "same": None}], {}, "지금 코드와 같은지 모르는"),
    ([RUN], {"dirty": True}, "커밋하지 않은 변경이 있습니다"),
    ([RUN], {"dirty": None}, "커밋한 코드와 같은지 모릅니다"),
    ([RUN], {"cautions": ["확인 방법을 정하는 pytest.ini 가 고쳐짐"]}, "사람이 볼 것이 있습니다"),
    ([SEEN], {}, "share-info 가 직접 돌린 것은 없습니다"),
    ([{**SEEN, "result": "fail"}], {}, "통과했다고 볼 수 없는"),
    ([RUN, {**SEEN, "same": False}], {}, "확인 1개가 커밋 abc1234def 에서 모두 통과했습니다"),        # 직접 돌린 것이 있으면 그것으로 본다
])
def test_says_what_is_missing(two, items, kw, want):
    a, _ = two
    tid, rid = done(a)
    send(Pc(a), rid, *items, **kw)
    checks = a.call("task_read", id=f"W-{tid}")["reports"][0]["checks"]
    assert want in checks[0] and ("모두 통과했습니다" in checks[0]) == ("모두 통과했습니다" in want)
    assert ('class="tag said">확인 결과' in a.web.get(f"/w/{tid}").text) == ("모두 통과했습니다" in want)


def test_only_my_agents_done_report(two):
    a, b = two
    pa, pb = Pc(a), Pc(b)
    tid, rid = done(a)
    progress = int(a.call("task_report", id=f"W-{tid}", kind="progress", text="FAKE 하는 중")["report"][2:])
    for pc, r in ((pb, rid), (pa, progress), (pa, 999)):
        assert "보고가 없습니다" in send(pc, r, RUN, status=409)["error"]
    assert "등록하지 않았거나 볼 수 없는" in send(pa, rid, RUN, status=409, project="f" * 64)["error"]
    for bad in ({"items": [{**RUN, "result": "great"}]}, {"items": [{**RUN, "output": "x"}]}, {"items": [RUN] * 21}, {"commit": "not-a-commit"}):
        assert pa.req("POST", "/api/evidence", json={"project": pa.key, "report": rid, "at": "x", **bad}).status_code == 400
    assert "checks" not in str(a.call("task_read", id=f"W-{tid}"))


def test_sent_twice_is_kept_once_and_cannot_be_changed(two):
    a, _ = two
    pa = Pc(a)
    tid, rid = done(a)
    send(pa, rid, RUN)
    send(pa, rid, RUN)
    with sqlite3.connect(a.server.folder / "data" / "team.sqlite") as db:
        assert db.execute("SELECT count(*) FROM evidence").fetchone() == (1,)
        for sql in ("UPDATE evidence SET items='[]'", "DELETE FROM evidence"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)
    assert a.call("task_report", id=f"W-{tid}", kind="done", text="FAKE 다 했습니다")["report"] == f"R-{rid}"          # 같은 보고를 또 해도 그 보고에
    send(pa, rid, {**RUN, "result": "fail"}, at="2026-12-28T13:00:00+00:00")
    send(pa, rid, RUN, at="2026-12-28T12:30:00+00:00")                                                                # 늦게 도착한 앞의 것
    assert "볼 수 없는" in a.call("task_read", id=f"W-{tid}")["reports"][0]["checks"][0]                              # 나중에 확인한 것이 보인다


def test_plain_http_is_only_for_one_person(tmp_path):
    s = Server(tmp_path)
    s.env["TK_BASE_URL"] = f"http://fake-server.test:{s.port}"
    s.start()
    try:
        s.url, real = "http://fake-server.test:1", s.url                                    # 초대 링크는 그 주소로 나온다
        link = re.search(r"/join/\S+", s.cmd("add", "FAKE-가"))[0]
        s.url = real
        httpx.post(real + link, data={"password": PW, "again": PW})
        a = Person(s, "FAKE-가")
        _, rid = done(a)
        send(Pc(a), rid, RUN)
        s.cmd("add", "FAKE-나")
        got = send(Pc(a), rid, RUN, status=503)
        assert got["later"] and "HTTPS" in got["error"]                                     # PC 가 두었다가 다시 보낸다
    finally:
        s.stop()


def test_secrets_are_hidden_and_scrubbed(two):
    a, _ = two
    tid, rid = done(a)
    send(Pc(a), rid, RUN, cautions=["고쳐짐: password=FAKEpw12345678 홍길동가짜.ini"])
    assert "FAKEpw12345678" not in a.web.get(f"/w/{tid}").text
    a.server.cmd("scrub", stdin="홍길동가짜\n")
    assert "홍길동가짜" not in a.server.stored().decode("utf-8", "replace") and "[가림:지움]" in a.web.get(f"/w/{tid}").text
