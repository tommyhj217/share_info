"""공개할 것만 고르기: 새 기록은 본인만, 공개한 것만 구성원에게, 거두면 다시 본인만. 프로젝트 화면과 찾기의 순위. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import json
import re
import sqlite3

from test_access import NAME, WORD, make, open_all, role
from test_backup import old_file
from test_timeline import FULL, Auto
from test_works import item, save

from team_knowledge import store as st
from team_knowledge.atrimem import search


def together(a, b):
    pid = make(a)
    assert role(a, pid, b, "write") == 303
    return pid


def op(p, kind, i, on=1, **kw):
    return p.post("/open", kind=kind, id=i, on=on, back="/p/1", **kw)


def test_new_records_are_mine_until_opened(two):
    a, b = two
    pid = together(a, b)
    a.call("work_open", project=NAME, title=f"{WORD} 작업", goal=f"{WORD} 목표")
    got = save(a, item("next", f"{WORD} 남은 것"), item("decision", f"{WORD} 결정", why="FAKE 까닭"), item("tried", f"{WORD} 시도"), item("next", f"{WORD} 나만"), work="C-1")
    assert "이 사용자만" in got["message"] and a.call("record_find", project=NAME, id="R-1")["scope"].startswith("나만 보임")
    mine = a.call("work_open", project=NAME, work="C-1")["notes"]                          # 적은 사람의 다른 AI 는 공개하지 않아도 이어받는다
    assert len(mine["remaining"]) == 2 and mine["decisions"][0]["scope"].startswith("나만 보임") and mine["did_not_work"]

    def hidden():
        for page in ("/", "/today", "/more", f"/p/{pid}", f"/p/{pid}?show=left", f"/t?q={WORD}", "/changes", "/review", "/d", "/r?team=1", "/c/1", "/n/1", "/n/2", "/d/1"):
            assert WORD not in b.web.get(page).text.replace(f'value="{WORD}"', ""), page
        for tool, args in (("project_open", {"project": NAME}), ("record_find", {"project": NAME}), ("project_list", {}), ("decision_search", {"query": WORD})):
            assert WORD not in json.dumps(b.raw(tool, **args), ensure_ascii=False), tool
        assert b.refused("work_open", project=NAME, work="C-1") == b.refused("work_open", project=NAME, work="C-9").replace("C-9", "C-1")
        assert b.refused("record_find", project=NAME, id="R-1") == b.refused("record_find", project=NAME, id="R-9").replace("R-9", "R-1")
        assert re.sub(r"\d+", "", b.web.get("/c/1").text) == re.sub(r"\d+", "", b.web.get("/c/999").text) and "<b>0</b>세션" in b.web.get(f"/p/{pid}").text
        assert all(b.post(f"/changes/{s}/undo").status_code == 409 for s in re.findall(r"(\d+)번 ·", a.web.get("/changes").text)[:6])
    hidden()
    assert op(b, "note", 1).status_code == 409 and op(b, "decision", 1).status_code == 409                       # 남이 대신 공개하지 못한다
    hidden()
    assert op(a, "note", 1).headers["location"] == "/p/1" and op(a, "decision", 1).status_code == 303
    seen = b.web.get(f"/p/{pid}").text
    assert f"{WORD} 남은 것" in seen and f"{WORD} 결정" in seen and f"{WORD} 나만" not in seen and f"{WORD} 시도" not in seen and "거두기" not in seen
    assert b.call("record_find", project=NAME)["total"] == 2 and f"{WORD} 작업" in b.web.get("/c/1").text and f"{WORD} 나만" not in b.web.get("/c/1").text
    assert op(b, "note", 1, 0).status_code == 409
    seq = re.findall(r"/changes/(\d+)/undo", b.web.get("/changes").text)
    [b.post(f"/changes/{s}/undo") for s in seq]                                            # 구성원이 되돌려도 공개는 본인 것
    assert f"{WORD} 남은 것" in b.web.get("/n/1").text
    assert op(a, "note", 1, 0).status_code == 303 and op(a, "decision", 1, 0).status_code == 303
    hidden()


def test_a_session_opens_with_what_was_decided_in_it(two):
    a, b = two
    pa = Auto(a)
    pid = int(pa.r.json()["id"][2:])
    assert role(a, pid, b, "write") == 303 and pa.send(1, **FULL).status_code == 200
    assert "FAKE 저장은" not in b.web.get(f"/p/{pid}").text and "공개하기" in a.web.get(f"/p/{pid}").text
    rid = re.search(r"/s/(\d+)", a.web.get(f"/p/{pid}").text)[1]
    assert op(a, "record", rid).status_code == 303
    page = b.web.get(f"/p/{pid}").text
    assert "FAKE 저장은 SQLite 로 한다" in page and "FAKE 통째로 읽기" in page and "FAKE 권한 없음" in page
    assert op(a, "record", rid, 0).status_code == 303 and "FAKE 저장은" not in b.web.get(f"/p/{pid}").text and "FAKE 저장은" not in b.web.get("/d").text


def test_open_from_now_on_is_one_switch(two):
    a, b = two
    pid = together(a, b)
    save(a, item("next", f"{WORD} 전의 것"))
    open_all(a, pid)
    got = save(a, item("next", f"{WORD} 뒤의 것"))
    page = b.web.get(f"/p/{pid}").text
    assert "구성원에게" in got["message"] and f"{WORD} 뒤의 것" in page and f"{WORD} 전의 것" not in page
    assert a.post(f"/p/{pid}/do", do="auto_off").status_code == 303
    save(a, item("next", f"{WORD} 끈 뒤의 것"))
    assert f"{WORD} 끈 뒤의 것" not in b.web.get(f"/p/{pid}").text


def test_a_private_record_does_not_change_a_colleagues(two):
    a, b = two
    pid = together(a, b)
    open_all(a, pid)
    a.call("work_open", project=NAME, title="FAKE 일")
    save(a, item("next", "FAKE 하나"), item("next", "FAKE 둘"), work="C-1")
    got = save(b, item("next", f"{WORD} 바꾼 글", replaces="R-1"), item("progress", f"{WORD} 끝냄", closes=["R-2"]), item("done", f"{WORD} 다 함"), work="C-1")
    assert "2개는 바꾸거나 끝내지" in got["message"]
    left = a.call("work_open", project=NAME, work="C-1")
    assert {x["text"] for x in left["notes"]["remaining"]} == {"FAKE 하나", "FAKE 둘"} and "다 했다고 함" not in left["state"] and WORD not in str(left)
    save(a, item("next", "FAKE 하나 고침", replaces="R-1"), work="C-1")                     # 공개한 내 글을 바꾸면 바꾼 글도 보인다
    assert "FAKE 하나 고침" in b.web.get(f"/p/{pid}").text


def test_same_title_does_not_tell_that_a_private_work_exists(two):
    a, b = two
    together(a, b)
    a.call("work_open", project=NAME, title="FAKE 같은 제목")
    assert b.call("work_open", project=NAME, title="FAKE 같은 제목")["id"] == "C-2"


def test_open_goes_back_inside_only(two):
    a, _ = two
    make(a)
    save(a, item("next"))
    for bad in ("//fake.test", "https://fake.test", "/\\fake.test"):
        r = a.post("/open", kind="note", id=1, on=1, back=bad)
        assert r.status_code == 303 and r.headers["location"] == "/"
    assert a.post("/open", kind="proof", id=1, on=1).status_code == 409 and a.post("/open", kind="note", id=1, on="x").status_code == 409


def test_what_came_after_i_last_looked(two):
    a, b = two
    pid = together(a, b)
    save(a, item("next"))
    assert "새로 1" in a.web.get("/").text and "새로" not in b.web.get("/").text and a.post(f"/p/{pid}/look").status_code == 303
    assert "새로 1" not in a.web.get("/").text and "여기까지 봄" not in a.web.get(f"/p/{pid}").text
    role(a, pid, b, "none")
    assert b.post(f"/p/{pid}/look").status_code == 409


def test_twelve_to_thirteen_keeps_what_was_visible(tmp_path):
    old_file(tmp_path / "d", 12)
    s = st.Store(tmp_path / "d")
    with s.read() as db:
        assert {(r["gone"], r["shared"]) for r in db.execute("SELECT gone, shared FROM notes")} == {(0, 1), (1, 0)} and {r["shared"] for r in db.execute("SELECT shared FROM works")} == {1}
    db = sqlite3.connect(tmp_path / "d" / "team.sqlite")
    assert db.execute("PRAGMA foreign_key_check").fetchall() == [] and db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    db.close()


def test_a_title_match_comes_first_and_the_place_is_shown(two):
    a, _ = two
    make(a)
    save(a, item("next", "FAKE 버튼 색 바꾸기", why="FAKE 앞의 긴 설명 " * 12 + "캐시 때문"), item("next", "FAKE 캐시 지우기"), item("next", "FAKE 딴것"))
    page = a.web.get("/t?q=캐시").text
    assert page.index("FAKE 캐시 지우기") < page.index("FAKE 버튼 색") and "찾은 곳: …" in page and "FAKE 딴것" not in page
    assert "FAKE 딴것" in a.web.get("/t?q=r-3").text and "FAKE 캐시" not in a.web.get("/t?q=r-3").text
    assert search.excerpt("가나다", "없음") == "" and search.words("가 가 나") == ["가", "나"]
