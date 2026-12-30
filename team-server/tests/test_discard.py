"""본인이 올린 인계 지우기: 누가 지울 수 있나, 글이 정말 없어지나, 무엇이 남나. 모두 FAKE."""
from __future__ import annotations

import re
import sqlite3

import pytest
from test_decisions import nowhere
from test_tasks import do as act, new

pytestmark = pytest.mark.together

WORD = "FAKE지울글자"


def wipe(p, hid=1):
    return p.post(f"/h/{hid}/mark", do="discard").status_code


def full(p, **kw):
    return p.hand(f"{WORD} 요약", project="FAKE 과제", **{k: f"{WORD} {k}" for k in ("goal", "done", "failed", "decided", "remaining")}, **kw)


def test_only_the_writer_erases_and_the_text_is_gone(server, two):
    a, b = two
    full(a)
    a.hand("FAKE 남을 인계")
    assert "내가 올린 인계 지우기" in a.web.get("/h/1").text and "내가 올린 인계 지우기" not in b.web.get("/h/1").text
    assert wipe(b) == 409 and b.call("handover_read", id="H-1")["goal"] == f"{WORD} goal"
    assert WORD.encode() in server.stored() and wipe(a) == 303
    for p in two:                                                                         # 사람에게도 에이전트에게도 없는 번호와 같다
        assert p.refused("handover_read", id="H-1").replace("H-1", "H-9") == p.refused("handover_read", id="H-9")
        assert p.refused("handover_claim", id="H-1").replace("H-1", "H-9") == p.refused("handover_claim", id="H-9")
        assert [x["id"] for x in p.call("handover_list", status="all")["items"]] == ["H-2"]
        assert p.web.get("/h/1").status_code == p.web.get("/h/9").status_code == 409
        for page in ("/", "/h", "/review", "/changes", "/w"):
            assert WORD not in p.web.get(page).text, page
    log = b.web.get("/changes").text
    assert "글을 지움" in log and "H-1" in log                                              # 누가 지웠는지는 남는다
    server.stop()
    nowhere(server, WORD)
    server.start()
    assert a.hand("FAKE 새 인계")["id"] == "H-3" and a.call("handover_read", id="H-2")["summary"] == "FAKE 남을 인계"      # 번호를 다시 쓰지 않는다


def test_erased_handover_cannot_come_back(server, two):
    a, b = two
    full(a)
    assert a.post("/changes/%s/undo" % re.findall(r"/changes/(\d+)/undo", a.web.get("/h/1").text)[0]).status_code == 303      # 거둔 것도 지울 수 있다
    seqs = re.findall(r"/changes/(\d+)/undo", a.web.get("/changes").text)
    assert seqs and wipe(a) == 303
    page = a.web.get("/changes").text
    assert not re.findall(r"/changes/(\d+)/undo", page)
    for s in seqs:
        assert a.post(f"/changes/{s}/undo").status_code == 409
    for p in two:
        for what in ({"do": "hide"}, {"do": "task"}, {"do": "link", "task": ""}, {"do": "discard"}):
            assert p.post("/h/1/mark", **what).status_code == 409, what
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    for sql in ("UPDATE handovers SET summary='FAKE 되살림', gone=0", "UPDATE handovers SET gone=0", "UPDATE handovers SET status='open'", "DELETE FROM handovers"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)


def test_text_is_still_not_editable(server, two):
    full(two[0])
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    for sql in ("summary='x'", "summary='', gone=1", "summary='x', gone=1", "project='',summary='',goal='',done='',failed='',decided='',remaining=''",
                "project='',summary='',goal='',done='',failed='',decided='',remaining='',gone=1,member=2"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f"UPDATE handovers SET {sql}")


def test_taken_handover_and_the_task_it_was_copied_to(two):
    a, b = two
    t = new(a)
    full(a, task=f"W-{t}")
    b.call("handover_claim", id="H-1")
    page = a.web.get("/h/1").text
    assert f"{b.name} 님이 이미 가져간 인계입니다" in page and "옮겨 적힌" not in page
    assert wipe(a) == 303 and a.call("task_read", id=f"W-{t}")["owner"] == b.name and WORD not in a.web.get(f"/w/{t}").text      # 할 일은 그대로 그 사람의 것
    act(a, t, "assign", owner="")
    full(a)
    b.post("/h/2/mark", do="task")
    page = a.web.get("/h/2").text
    assert "옮겨 적힌 목표와 남은 일은 그대로 남습니다" in page and "이미 가져간" not in page
    assert wipe(a, 2) == 303 and f"{WORD} goal" in b.web.get(f"/w/{t + 1}").text


def test_no_tool_erases(two):
    a, _ = two
    a.hand()
    names = {t["name"] for t in a.rpc("tools/list").json()["result"]["tools"]}
    assert not [n for n in names if re.search("discard|delete|remove|erase", n)] and "gone" not in a.call("handover_read", id="H-1")
