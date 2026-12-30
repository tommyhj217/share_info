"""프로젝트의 구성원과 격리. 권한을 하나도 미리 주지 않은 실제 서버로 본다. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
import pytest
from test_backup import old_file
from test_decisions import Pc

from team_knowledge import mcp_app, store as st

WORD, NAME = "FAKE격리글자", "FAKE 닫힌 과제"
FIVE = {k: f"{WORD} {k}" for k in ("goal", "done", "failed", "decided", "remaining")}


def ids(p):
    return {n: int(i) for i, n in re.findall(r'<option value="(\d+)"[^>]*>(FAKE-[^<]+)</option>', p.web.get("/w").text)}


def make(p, name=NAME):
    r = p.post("/p", name=name)
    assert r.status_code == 303, r.text
    return int(r.headers["location"][3:])


def open_all(p, pid):
    """그 사람이 웹에서 '앞으로 저절로 공개' 를 켠다."""
    assert p.post(f"/p/{pid}/do", do="auto_on").status_code == 303


def role(p, pid, who, what):
    return p.post(f"/p/{pid}/do", do="role", member=ids(p)[who.name], role=what).status_code


def text(p, tool, **a):
    return p.raw(tool, **a)["content"][0]["text"]


def fill(p, pid):
    """한 프로젝트에 모든 종류의 글을 하나씩."""
    kid = p.know(f"{WORD} 주제", body=f"{WORD} 본문", scope="project", name=NAME, ok=True)["id"]
    p.know(f"{WORD} 제안", scope="project", name=NAME)
    tid = p.call("task_propose", title=f"{WORD} 할 일", project=NAME)["id"]
    assert p.post(f"/w/{tid[2:]}/do", do="yes", owner=ids(p)[p.name], due="", seen=re.search(r'name="seen" value="(\d+)"', p.web.get(f"/w/{tid[2:]}").text)[1]).status_code == 303
    p.call("task_report", id=tid, kind="progress", text=f"{WORD} 보고")
    hid = p.call("handover_post", summary=f"{WORD} 인계", project=NAME, task=tid, **FIVE)["id"]
    return kid, tid, hid


PAGES = ("/", "/p", "/w", "/w?state=all", "/w/month", "/review", "/k", "/d", "/pairs", "/r", "/r?team=1", "/h", "/import", "/changes", "/me", "/usage", "/t", "/t?only=next", "/t?mine=1")
LISTS = (("knowledge_search", {}), ("knowledge_search", {"query": WORD, "include_proposals": True}), ("knowledge_search", {"scope": "project"}), ("knowledge_search", {"scope": "project", "name": NAME}),
         ("decision_search", {}), ("decision_search", {"query": WORD}), ("decision_search", {"project": NAME}), ("task_list", {"state": "all"}), ("task_list", {"state": "all", "project": NAME}),
         ("handover_list", {"status": "all"}), ("handover_list", {"status": "all", "project": NAME}))


def nothing(p, pid, kid, tid, hid, did=0):
    """이 사람과 에이전트에게는 그 프로젝트가 아예 없는 것과 같다."""
    for page in PAGES:
        got = p.web.get(page).text
        assert WORD not in got and NAME not in got, page
    for tool, a in LISTS:
        got = text(p, tool, **a)
        assert WORD not in got and NAME not in got and json.loads(got)["data"]["total"] == 0, (tool, a, got)
        assert got == text(p, tool, **{k: "FAKE없는이름" if v == NAME else v for k, v in a.items()}) if NAME in a.values() else True
    for tool, x, a in (("knowledge_read", kid, {}), ("knowledge_read", kid, {"proposal": True}), ("knowledge_append", kid, {"base_revision": 1, "text": "x"}), ("task_read", tid, {}), ("task_report", tid, {"kind": "done", "text": "x"}),
                       ("handover_read", hid, {}), ("handover_claim", hid, {}), *([("decision_read", f"D-{did}", {})] if did else [])):
        assert p.refused(tool, id=x, **a).replace(x, "N") == p.refused(tool, id=f"{x[:2]}999", **a).replace(f"{x[:2]}999", "N"), tool
    assert "W-999 가 없습니다" in p.refused("handover_post", summary="s", task="W-999", **FIVE) and f"{tid} 가 없습니다" in p.refused("handover_post", summary="s", task=tid, **FIVE)
    for path, body in ((f"/k/{kid[2:]}", {"do": "hide"}), (f"/w/{tid[2:]}", {"do": "say", "text": "x"}), (f"/h/{hid[2:]}", {"do": "hide"}), (f"/p/{pid}", {"do": "shut"}), *([(f"/d/{did}", {"do": "confirmed"})] if did else [])):
        if path[1] in "kwhpd":
            got, other = p.web.get(path), p.web.get(f"/{path[1]}/999")
            assert got.status_code == other.status_code == 409 and re.sub(r"\d+", "", got.text) == re.sub(r"\d+", "", other.text), path
        act = {"k": "/decide", "w": "/do", "h": "/mark", "p": "/do", "d": "/do"}[path[1]]
        assert p.post(path + act, **body).status_code == 409, path


def test_new_project_is_seen_by_its_maker_only_until_a_person_adds_someone(server, two):
    a, b = two
    pid = make(a)
    kid, tid, hid = fill(a, pid)
    nothing(b, pid, kid, tid, hid)
    assert "없습니다" in b.refused("task_propose", title="FAKE", project=NAME) and "없습니다" in b.refused("handover_post", summary="s", project=NAME, **FIVE)
    assert role(b, pid, b, "manage") == 409 and WORD not in b.web.get("/changes").text                  # 스스로 들어올 수 없다
    assert role(a, pid, b, "write") == 303
    assert b.call("knowledge_read", id=kid)["body"] == f"{WORD} 본문" and b.call("handover_read", id=hid)["goal"] == f"{WORD} goal" and b.call("task_read", id=tid)["reports"][0]["text"] == f"{WORD} 보고"
    assert b.call("task_propose", title="FAKE 다른 일", project=f"P-{pid}")["changed"] and role(b, pid, a, "read") == 409       # 쓰기만으로는 구성원을 못 바꾼다
    assert "프로젝트 만듦" in a.web.get(f"/p/{pid}/set").text and "FAKE-나: 구성원 아님 → 읽고 쓰기" in b.web.get("/changes").text


def test_removed_member_is_cut_off_with_the_same_token_and_login(server, two):
    a, b = two
    pid = make(a)
    kid, tid, hid = fill(a, pid)
    role(a, pid, b, "write")
    mine = b.call("handover_post", summary=f"{WORD} 나의 인계", project=NAME, **FIVE)["id"]
    seqs = re.findall(r"/changes/(\d+)/undo", b.web.get("/changes").text)
    assert seqs and b.call("knowledge_read", id=kid)
    assert role(a, pid, b, "none") == 303                                                 # 토큰도 로그인도 그대로인 채로
    nothing(b, pid, kid, tid, hid)
    assert "없습니다" in b.refused("handover_read", id=mine) and b.post(f"/h/{mine[2:]}/mark", do="discard").status_code == 409       # 자기가 올린 것도
    for s in seqs:
        r = b.post(f"/changes/{s}/undo")
        assert r.status_code == 409 and re.sub(r"\d+", "", r.text) == re.sub(r"\d+", "", b.post("/changes/99999/undo").text)
    for path in (f"/k/{kid[2:]}", f"/w/{tid[2:]}", f"/h/{hid[2:]}", f"/p/{pid}"):
        assert WORD not in b.web.get(path).text
    assert role(a, pid, b, "read") == 303 and b.call("handover_read", id=mine)["by"] == b.name        # 다시 더하면 다시 보인다


def test_read_role_reads_and_changes_nothing(server, two):
    a, b = two
    pid = make(a)
    kid, tid, hid = fill(a, pid)
    role(a, pid, b, "read")
    assert b.call("knowledge_read", id=kid) and b.call("task_read", id=tid) and b.call("handover_read", id=hid)
    before = a.web.get("/changes").text.split("<ul")[1].count("<li>")
    for tool, args in (("knowledge_propose", {"scope": "project", "name": NAME, "topic": "FAKE", "summary": "s", "body": "b"}), ("knowledge_append", {"id": kid, "base_revision": 1, "text": "x"}),
                       ("task_propose", {"title": "FAKE", "project": NAME}), ("handover_post", {"summary": "s", "project": NAME, **FIVE}), ("handover_claim", {"id": hid})):
        assert "읽기만" in b.refused(tool, **args), tool
    for path, body in ((f"/k/{kid[2:]}/decide", {"do": "hide"}), ("/k/2/decide", {"do": "approve", "revision": 1}), (f"/w/{tid[2:]}/do", {"do": "say", "text": "x"}), (f"/w/{tid[2:]}/do", {"do": "hide"}),
                       (f"/h/{hid[2:]}/mark", {"do": "hide"}), (f"/h/{hid[2:]}/mark", {"do": "task"}), ("/w", {"title": "FAKE", "project": NAME}), (f"/p/{pid}/do", {"do": "name", "name": "FAKE"})):
        assert b.post(path, **body).status_code == 409, (path, body)
    for s in re.findall(r"/changes/(\d+)/undo", a.web.get("/changes").text):
        assert b.post(f"/changes/{s}/undo").status_code == 409
    assert a.web.get("/changes").text.split("<ul")[1].count("<li>") == before


def test_no_token_can_change_who_is_in_a_project(server, two):
    a, b = two
    pid = make(a)
    assert not [n for n in mcp_app.TOOLS if re.search("member|role|access|grant|invite|people", n)]
    head = {"Authorization": f"Bearer {a.token}"}                                         # 관리하는 사람 본인의 토큰이어도
    for path in ("/p", f"/p/{pid}/do", f"/api/p/{pid}/do", "/api/member", "/api/access"):
        r = httpx.post(server.url + path, headers=head, data={"do": "role", "member": 2, "role": "write", "name": "FAKE"})
        assert r.status_code in (401, 404), (path, r.status_code)
    for extra in ({"members": ["FAKE-나"]}, {"role": "write"}):
        assert "모르는 인자" in a.refused("task_propose", title="FAKE", project=NAME, **extra)
    from team_knowledge import access
    s = st.Store(server.folder / "data")
    for who in (st.Actor(1, "mcp", "fake"), st.Actor(None, "server")):
        for run in (lambda: access.set_role(s, who, pid, 2, "write"), lambda: access.shut(s, who, pid), lambda: access.rename(s, who, pid, "FAKE"), lambda: access.add(s, who, "FAKE")):
            with pytest.raises(st.Refused, match="사람이 웹"):
                run()
    nothing_seen = b.call("task_list", state="all")["total"]
    assert nothing_seen == 0 and NAME not in b.web.get("/p").text


def test_same_name_as_a_hidden_project_says_nothing(server, two):
    a, b = two
    pid = make(a)
    fill(a, pid)
    got = b.know("FAKE 주제", scope="project", name=NAME)
    assert "처음 보는 이름이라 새 프로젝트" in got["message"] and "이 사용자만" in got["message"]
    fresh = b.know("FAKE 주제", scope="project", name="FAKE 처음 이름")["message"]
    assert re.sub(r"'[^']*'|P-\d+|K-\d+", "", got["message"]) == re.sub(r"'[^']*'|P-\d+|K-\d+", "", fresh)
    assert a.call("knowledge_search", scope="project", name=NAME)["total"] == 1 and b.call("knowledge_search", scope="project", name=NAME, include_proposals=True)["total"] == 1
    role(a, pid, b, "write")                                                              # 둘 다 보이게 되면 짐작하지 않고 번호를 묻는다
    said = b.refused("task_propose", title="FAKE", project=NAME)
    assert f"P-{pid}" in said and "번호로" in said and b.call("task_propose", title="FAKE", project=f"P-{pid}")["changed"]
    assert a.post("/p", name="P-3").status_code == 409 and a.post("/p", name=NAME.lower()).status_code == 409
    assert "비슷한 이름: FAKE 닫힌 과제" in a.refused("task_propose", title="FAKE", project="닫힌")         # 틀린 이름으로 새 프로젝트가 생기지 않는다


def test_token_for_some_projects_sees_only_those(server, two):
    a, _ = two
    one, other = make(a), make(a, "FAKE 다른 과제")
    fill(a, one)
    a.call("task_propose", title="FAKE 다른 일", project="FAKE 다른 과제")
    a.know("FAKE 공통", ok=True)
    a.call("task_propose", title="FAKE 팀의 일")
    alone = a.call("handover_post", summary="FAKE 혼자", **FIVE)["id"]
    r = a.web.post("/me", data={"csrf": a.csrf(), "label": "fake-limited", "days": 90, "limit": "1", "pick": [str(other)]})
    a.token = re.search(r"tkmcp_[\w\-]+", r.text)[0]
    assert "FAKE 다른 과제 만" in a.web.get("/me").text
    for tool, args in LISTS:
        assert WORD not in text(a, tool, **args)
    assert [i["title"] for i in a.call("task_list", state="all")["items"]] == ["FAKE 다른 일"] and a.call("knowledge_search")["total"] == 1       # 팀 공통 지식은 본다
    assert "없습니다" in a.refused("handover_read", id=alone) and "없습니다" in a.refused("knowledge_read", id="K-1")
    assert "project 를 적어" in a.refused("task_propose", title="FAKE") and "project 를 적어" in a.refused("handover_post", summary="s", **FIVE)
    assert "만들 수 없습니다" in a.refused("knowledge_propose", scope="project", name="FAKE 새것", topic="t", summary="s", body="b")
    r = a.web.post("/me", data={"csrf": a.csrf(), "label": "fake-none", "days": 90, "limit": "1"})
    a.token = re.search(r"tkmcp_[\w\-]+", r.text)[0]
    assert a.call("task_list", state="all")["total"] == 0                                 # 고르지 않았으면 하나도 못 본다. 모두 보이는 쪽으로 넘어가지 않는다


def test_handover_without_a_project_and_projects_that_must_match(server, two):
    a, b = two
    got = a.call("handover_post", summary="FAKE 인계", **FIVE)
    assert "이 사용자만" in got["message"] and "없습니다" in b.refused("handover_read", id=got["id"]) and b.call("handover_list", status="all")["total"] == 0
    assert a.post(f"/h/{got['id'][2:]}/mark", do="task").status_code == 409                # 나만 보던 글이 팀 모두의 할 일로 새지 않는다
    make(a)
    make(a, "FAKE 다른 과제")
    a.post("/w", title="FAKE 일", project=NAME, owner=ids(a)[a.name])
    assert "다른 프로젝트" in a.refused("handover_post", summary="s", task="W-1", project="FAKE 다른 과제", **FIVE)
    assert a.call("handover_read", id=a.call("handover_post", summary="FAKE 이은 인계", task="W-1", **FIVE)["id"])["project"] == NAME
    assert a.post("/w", title="FAKE", project=NAME, owner=ids(a)[b.name]).status_code == 409 and a.post("/w/1/do", do="assign", owner=ids(a)[b.name], seen=1).status_code == 409      # 볼 수 없는 사람에게 맡기지 않는다


def test_last_manager_stays_and_the_server_can_appoint(server, two):
    a, b = two
    pid = make(a)
    assert role(a, pid, a, "read") == 409 and role(a, pid, b, "manage") == 303 and role(a, pid, a, "none") == 303
    assert NAME not in a.web.get("/p").text and role(b, pid, b, "none") == 409
    server.cmd("disable", b.name)
    assert f"P-{pid}\t{NAME}" in server.cmd("manage", a.name) and "관리합니다" in server.cmd("manage", a.name, f"P-{pid}")
    assert NAME in a.web.get("/p").text and "서버 관리자" in a.web.get(f"/p/{pid}/set").text and "없습니다" in server.cmd("manage", a.name, "P-99", ok=False)


def test_collected_records_follow_the_membership(team):
    s, a, b = team
    pa, pb = Pc(a), Pc(b)
    pa.send(("U", "저장은 FAKE-SQLite 로 하자. 왜냐하면 설치가 쉬워서"))
    did = int(re.search(r"/d/(\d+)", a.web.get("/r").text)[1])
    assert a.post("/r/do", do="share", pick=f"d{did}").status_code == 303
    r = pb.req("POST", "/api/project", json={"key": pa.key, "name": "FAKE 과제"})
    assert r.status_code == 409 and "구성원" in r.text and a.name not in r.text
    gone = pb.req("GET", f"/api/decisions?project={pa.key}")
    assert gone.status_code == 409 and gone.text == pb.req("GET", f"/api/decisions?project={'9' * 64}").text
    assert b.call("decision_search")["total"] == 0 and "FAKE-SQLite" not in b.web.get("/d").text
    pid = int(re.search(r"/p/(\d+)", a.web.get("/p").text)[1])
    role(a, pid, b, "write")
    assert len(pb.req("GET", f"/api/decisions?project={pa.key}").json()["items"]) == 1 and b.call("decision_read", id=f"D-{did}")
    pb.send(("U", "포트는 FAKE-9 로 하자"))
    assert "FAKE-9" in b.web.get("/r").text
    role(a, pid, b, "none")
    assert pb.req("GET", f"/api/decisions?project={pa.key}").status_code == 409 and "FAKE-9" not in b.web.get("/r").text and b.call("decision_search")["total"] == 0
    calls = len(s.log.read_text())
    assert pb.req("POST", "/api/sessions", json=pb.body(("U", "FAKE 뒤늦은 말"))).status_code == 409 and calls <= len(s.log.read_text())


@pytest.fixture
def old(server):
    """권한이 생기기 전의 자료로 켠 서버."""
    import shutil

    from conftest import Person
    server.stop()
    shutil.rmtree(server.folder / "data")
    old_file(server.folder / "data", 10)
    server.start()
    a, b = Person(server, "FAKE-가"), Person(server, "FAKE-나")
    c = server.person("FAKE-다")
    return server, a, b, c


def test_old_project_keeps_old_text_open_and_new_text_for_members(old):
    server, a, b, c = old
    mine = [p for p in (a, b, c) if "관리</span>" in p.web.get("/p").text]
    assert len(mine) == 1 and all("FAKE 과제" in p.web.get("/p").text for p in (a, b, c))
    boss, rest = mine[0], [p for p in (a, b, c) if p is not mine[0]]
    before = {p.name: (p.call("handover_list", status="all")["total"], p.call("knowledge_search", include_proposals=True)["total"], p.call("decision_search")["total"]) for p in (a, b, c)}
    assert len({v[:2] for v in before.values()}) == 1 and min(before[c.name]) > 0                      # 전의 글은 모두 전처럼 본다
    kid = boss.know(f"{WORD} 새 주제", scope="project", name="FAKE 과제", ok=True)["id"]
    hid = boss.call("handover_post", summary=f"{WORD} 새 인계", project="FAKE 과제", **FIVE)["id"]
    tid = boss.call("task_propose", title=f"{WORD} 새 일", project="FAKE 과제")["id"]
    for p in rest:
        assert before[p.name] == (p.call("handover_list", status="all")["total"], p.call("knowledge_search", include_proposals=True)["total"], p.call("decision_search")["total"])
        for page in PAGES:
            assert WORD not in p.web.get(page).text, page
        for tool, x in (("handover_read", hid), ("knowledge_read", kid), ("task_read", tid)):
            assert "없습니다" in p.refused(tool, id=x)
        for tool, args in (("handover_post", {"summary": "s", **FIVE}), ("task_propose", {"title": "FAKE"})):
            assert boss.name in (said := p.refused(tool, project="FAKE 과제", **args)) and "구성원" in said
        assert "구성원" in p.refused("knowledge_propose", scope="project", name="FAKE 과제", topic=f"{WORD} 새 주제", summary="s", body="b")      # 숨은 새 주제와 겹쳐도 같은 답
        assert "구성원" in p.refused("knowledge_propose", scope="project", name="FAKE 과제", topic="FAKE 아무 주제", summary="s", body="b")
    pid = int(re.search(r"/p/(\d+)", boss.web.get("/p").text)[1])
    assert role(boss, pid, rest[0], "write") == 303 and WORD in rest[0].call("handover_read", id=hid)["summary"]
    assert role(boss, pid, c if rest[1] is c else rest[1], "none") == 303                  # 열린 프로젝트에서 제거하면 전의 글도 막힌다
    out = rest[1]
    assert "FAKE 과제" not in out.web.get("/p").text + out.web.get("/h").text + out.web.get("/changes").text and out.call("handover_list", status="all")["total"] == 0


def test_old_project_can_be_shut(old):
    server, a, b, c = old
    boss = next(p for p in (a, b) if "관리</span>" in p.web.get("/p").text)
    pid = int(re.search(r"/p/(\d+)", boss.web.get("/p").text)[1])
    assert c.post(f"/p/{pid}/do", do="shut").status_code == 409 and boss.post(f"/p/{pid}/do", do="shut").status_code == 303
    assert "FAKE 과제" not in c.web.get("/p").text and c.call("handover_list", status="all")["total"] == 0 and c.call("decision_search")["total"] == 0
    assert boss.post(f"/p/{pid}/do", do="shut").status_code == 409 and boss.call("handover_list", status="all")["total"] > 0


def test_removing_while_the_member_keeps_sending(server, two):
    """제거와 저장이 동시에 와도, 제거된 뒤에 저장된 것은 없다."""
    a, b = two
    pid = make(a)
    role(a, pid, b, "write")

    def send(i):
        return b.raw("task_propose", title=f"FAKE 일 {i}", project=NAME).get("isError", False)
    with ThreadPoolExecutor(6) as pool:
        got = [pool.submit(send, i) for i in range(30)]
        assert role(a, pid, b, "none") == 303
        got = [g.result() for g in got]
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    cut = db.execute("SELECT max(seq) FROM changes WHERE action='member_remove'").fetchone()[0]
    assert db.execute("SELECT count(*) FROM changes WHERE action='task_propose' AND seq>?", (cut,)).fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == got.count(False) and b.call("task_list", state="all")["total"] == 0
