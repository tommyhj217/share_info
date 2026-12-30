"""공통 작업과 기록: 다른 AI 가 이어받기, 격리, 다시 보내기, 사람의 말·AI 의 말·프로그램이 확인한 것의 구분. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
import pytest
from test_access import NAME, WORD, ids, make, open_all, role, text

SEC = f"{WORD} 요점"


def item(kind="progress", txt=SEC, **kw):
    return {"kind": kind, "text": txt, **kw}


def save(p, *items, **kw):
    return p.call("record_save", **{"project": NAME, "items": list(items), **kw})


def ai(p, name, token=None, **meta):
    """다른 프로그램으로 붙은 것처럼. 새 규격은 요청마다 자기 이름을 적는다."""
    def call(tool, key="", **args):
        m = {"io.modelcontextprotocol/clientInfo": {"name": name, "version": "9.9"}, **({"claudecode/toolUseId": key} if key else {}), **meta}
        r = p.rpc("tools/call", {"name": tool, "arguments": args, "_meta": m}, token).json()["result"]
        d = json.loads(r["content"][0]["text"])
        return d["error"] if r.get("isError") else d["data"]
    return call


def share(a, b, what="write"):
    """둘이 함께 쓰는 프로젝트. 둘 다 저절로 공개를 켜 둔다."""
    pid = make(a)
    assert role(a, pid, b, what) == 303
    open_all(a, pid)
    if what == "write":
        open_all(b, pid)
    return pid


def test_one_ai_stops_and_another_continues(two):
    a, b = two
    pid = share(a, b)
    claude, copilot = ai(a, "claude-code"), ai(b, "copilot")
    w = claude("work_open", project=NAME, title="FAKE 가져오기 고치기", goal="FAKE 줄 수가 맞는다")
    assert w["id"] == "C-1" and w["goal"] == "FAKE 줄 수가 맞는다" and "claude-code 9.9" in w["working_now"]
    got = claude("record_save", project=NAME, work="C-1", items=[
        item("progress", "FAKE 빈 줄을 건너뛰게 고침", basis="FAKE 코드를 읽음", files=["./src/a.py"]), item("decision", "FAKE 표준 라이브러리로 읽는다", why="FAKE 설치가 어려워서", by="user", topic="FAKE 읽는 법"),
        item("tried", "FAKE 통째로 읽기"), item("check", "FAKE 시험 12개 통과"), item("next", "FAKE 큰 파일도 보기")])
    assert [x["id"] for x in got["saved"]] == ["R-1", "D-1", "D-2", "R-2", "R-3"] and "확인 필요" in got["message"]
    busy = copilot("work_open", project=NAME, work="C-1")                                 # 아직 하고 있으면 읽기만
    assert "맡지 않고" in busy["message"] and a.name in busy["working_now"]
    claude("record_save", project=NAME, work="C-1", items=[item("blocked", "FAKE 자료가 없음")], release=True)
    w = copilot("work_open", project=f"P-{pid}", work="C-1")
    assert "copilot 9.9" in w["working_now"] and "맡습니다" in w["message"]
    notes = w["notes"]
    assert w["confirmed"]["decisions"] == [] and w["checked"]["results"] == []             # 확정된 것도 프로그램이 확인한 것도 아직 없다
    left = {x["text"]: x for x in notes["remaining"]}
    assert set(left) == {"FAKE 큰 파일도 보기", "FAKE 자료가 없음"} and left["FAKE 큰 파일도 보기"]["basis"] == "확인 필요"
    did = {x["kind"]: x for x in notes["did"]}
    assert did["확인했다는 보고"]["who_said"] == "AI가 적음" and did["한 일"]["files"] == ["src/a.py"]
    for x in (*notes["did"], *notes["remaining"], *notes["decisions"], *notes["did_not_work"]):
        assert x["by"] == a.name and "claude-code 9.9" in x["ai"] and re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", x["at"]) and x["basis"] and x["state"].startswith("확인 전"), x
    d = notes["decisions"][0]
    assert d["who_said"] == d["why_said"] == "사람이 말했다고 AI가 적음" and notes["did_not_work"][0]["why"] == "확인 필요"
    assert a.post("/d/1/do", do="confirmed").status_code == 303                            # 확정은 사람이 웹에서만
    w = copilot("project_open", project=NAME)
    assert [x["id"] for x in w["confirmed"]["decisions"]] == ["D-1"] and w["notes"]["decisions"] == [] and w["works"][0]["id"] == "C-1"
    copilot("record_save", project=NAME, work="C-1", items=[item("progress", "FAKE 큰 파일을 봄", closes=["R-3"]), item("done", "FAKE 다 함")])
    w = claude("work_open", project=NAME, work="C-1")
    assert [x["id"] for x in w["notes"]["remaining"]] == ["R-4"] and "사람 확인 전" in w["state"]
    page = a.web.get("/c/1").text
    assert "copilot 9.9" in page and "확정된 결정" in page and "이어받을 때 참고할 기록" in page and "프로그램이 확인한 결과" in page
    assert a.post("/c/1/do", do="done").status_code == 303
    assert "끝" in claude("record_save", project=NAME, work="C-1", items=[item()]) and "다시 열어야" in claude("work_open", project=NAME, work="C-1")["message"]


def test_only_people_added_to_the_project_see_notes(server, two):
    a, b = two
    pid = make(a)
    open_all(a, pid)
    a.call("work_open", project=NAME, title=f"{WORD} 작업")
    save(a, item("next"), item("decision", f"{WORD} 결정"), item("tried", f"{WORD} 시도"), work="C-1")
    empty = {"R-1", "C-1", "D-1"}

    def blind(p):
        assert WORD not in text(p, "project_list") and p.call("project_list")["total"] == 0
        for tool, args in (("project_open", {}), ("work_open", {"work": "C-1"}), ("work_open", {"title": "FAKE"}), ("record_save", {"items": [item()]}), ("record_find", {}), ("record_find", {"query": WORD}), *(("record_find", {"id": x}) for x in empty)):
            for name in (NAME, f"P-{pid}"):
                got, none = p.refused(tool, project=name, **args), p.refused(tool, project="P-999", **args)
                assert got == none and WORD not in got, (tool, got)
        for page in ("/", "/p", "/review", "/changes", "/d", "/r?team=1"):
            assert WORD not in p.web.get(page).text, page
        for path, do in (("/c/1", "/do"), ("/n/1", "/do")):
            assert p.post(path + do, do="done" if path[1] == "c" else "confirmed").status_code == 409
        assert re.sub(r"\d+", "", p.web.get("/c/1").text) == re.sub(r"\d+", "", p.web.get("/c/999").text)
    blind(b)
    role(a, pid, b, "write")
    assert b.call("record_find", project=NAME, query=WORD)["total"] == 3 and WORD in b.web.get("/c/1").text
    b.call("record_save", project=NAME, items=[item("next", f"{WORD} 나의 것")])
    seqs = re.findall(r"/changes/(\d+)/undo", b.web.get("/changes").text)
    role(a, pid, b, "none")                                                              # 쓰던 토큰, 로그인 그대로
    blind(b)
    assert "없습니다" in b.refused("record_save", project=NAME, items=[item("next", f"{WORD} 나의 것")])         # 전에 저장한 것을 다시 보내도 번호를 알려 주지 않는다
    assert seqs and all(b.post(f"/changes/{s}/undo").status_code == 409 for s in seqs)
    make(b)                                                                              # 같은 이름의 자기 프로젝트에서 남의 번호를 넣어도
    assert "C-1 가 없습니다" in b.refused("record_save", project=NAME, work="C-1", items=[item()]) and "R-1 가 없습니다" in b.refused("record_save", project=NAME, items=[item(closes=["R-1"])])
    assert "D-1 가 없습니다" in b.refused("record_save", project=NAME, items=[item("decision", "x", replaces="D-1")]) and b.call("record_find", project=NAME)["total"] == 0


def test_two_projects_of_one_person_do_not_mix(server, two):
    a, _ = two
    make(a)
    make(a, "FAKE 다른 과제")
    a.call("work_open", project=NAME, title="FAKE 하나")
    save(a, item("next", "FAKE 하나의 글"), work="C-1")
    other = {"project": "FAKE 다른 과제"}
    assert "없습니다" in a.refused("work_open", work="C-1", **other) and "없습니다" in a.refused("record_save", work="C-1", items=[item()], **other)
    assert "closes" in a.refused("record_save", items=[item(closes=["R-1"])], **other) and a.call("record_find", id="R-1", project=NAME)["state"] == "확인 전"
    assert "없습니다" in a.refused("record_find", id="R-1", **other) and a.call("record_find", **other)["total"] == 0 and a.call("project_open", **other)["works"] == []
    assert len(a.call("project_list")["items"]) == 2 and "P-2" in a.refused("project_open", project="다른 과제")               # 비슷한 이름은 고르지 않고 알려 주기만
    assert "없습니다" in a.refused("record_save", project="FAKE 없는 과제", items=[item()]) and len(a.call("project_list")["items"]) == 2


def test_read_member_and_read_only_token_write_nothing(two):
    a, b = two
    share(a, b, "read")
    save(a, item("next"))
    assert b.call("project_open", project=NAME)["role"] == "읽기만" and "읽기만" in b.refused("record_save", project=NAME, items=[item()]) and "읽기만" in b.refused("work_open", project=NAME, title="FAKE")
    assert b.post("/n/1/do", do="confirmed").status_code == 409
    t = re.search(r"tkmcp_[\w\-]+", a.post("/me", label="보기", days=30, scope="read").text)[0]
    names = {x["name"] for x in a.rpc("tools/list", token=t).json()["result"]["tools"]}
    assert {"project_list", "project_open", "record_find"} <= names and not {"record_save", "work_open"} & names
    look = ai(a, "pi", t)
    assert look("project_open", project=NAME)["notes"]["remaining"] and "읽기" in look("record_save", project=NAME, items=[item()]) and isinstance(look("project_open", project="FAKE 새것", create=True), str)
    assert a.call("project_list")["total"] == 1


def test_a_new_project_from_an_agent_is_the_makers_only(two):
    a, b = two
    got = a.call("project_open", project="FAKE 에이전트가 만듦", create=True)
    assert "이 사용자만" in got["message"] and b.call("project_list")["total"] == 0
    assert a.call("project_open", project="FAKE 에이전트가 만듦", create=True)["id"] == got["id"] and "없습니다" in a.refused("project_open", project="FAKE 오타")


def test_tools_cannot_touch_members_or_confirm(two):
    a, b = two
    pid = make(a)
    save(a, item("next"), item("decision", "FAKE 결정"))
    tools = a.rpc("tools/list").json()["result"]["tools"]
    assert not [t["name"] for t in tools if re.search("member|role|confirm|approve|share|state|erase|delete", t["name"])]
    for bad in ({"members": [b.name]}, {"role": "manage"}, {"state": "confirmed"}, {"by_member": b.name}):
        assert a.raw("project_open", project=NAME, **bad)["isError"] and a.raw("record_save", project=NAME, items=[item()], **bad)["isError"]
        assert a.raw("record_save", project=NAME, items=[item(**bad)])["isError"]
    h = {"Authorization": f"Bearer {a.token}"}                                            # 토큰으로 웹의 길을 불러도 로그인이 아니다
    for path, data in ((f"/p/{pid}/do", {"do": "role", "member": ids(a)[b.name], "role": "manage"}), ("/n/1/do", {"do": "confirmed"}), ("/d/1/do", {"do": "confirmed"}), ("/c/1/do", {"do": "done"})):
        assert httpx.post(a.server.url + path, data=data, headers=h).status_code in (303, 401, 403)
    assert b.call("project_list")["total"] == 0 and a.call("project_open", project=NAME)["confirmed"]["decisions"] == [] and a.call("record_find", project=NAME, id="R-1")["state"] == "확인 전"


def test_sending_again_saves_once(two):
    a, _ = two
    make(a)
    c = ai(a, "claude-code")
    args = {"project": NAME, "items": [item("next"), item("decision", "FAKE 결정", why="FAKE 까닭")]}
    first = c("record_save", key="toolu_FAKE_0001", **args)
    again = c("record_save", key="toolu_FAKE_0001", **args)                              # 답만 끊겨 같은 부르기를 다시 보낸 것
    assert again["again"] and again["saved"] == first["saved"] and a.call("record_find", project=NAME)["total"] == 2
    assert "다른 글" in c("record_save", key="toolu_FAKE_0001", project=NAME, items=[item("next", "FAKE 다른 것")])
    assert [x["changed"] for x in c("record_save", key="toolu_FAKE_0002", **args)["saved"]] == [False, False]            # 번호가 달라도 같은 글이면
    with ThreadPoolExecutor(8) as ex:                                                    # 한꺼번에 와도 하나
        got = list(ex.map(lambda _: c("record_save", key="toolu_FAKE_0003", project=NAME, items=[item("next", "FAKE 동시에")]), range(8)))
    assert len({x["saved"][0]["id"] for x in got}) == 1 and a.call("record_find", project=NAME, query="동시에")["total"] == 1


def test_all_or_nothing_and_survives_a_crash(server, two):
    a, _ = two
    make(a)
    assert "2번째" in a.refused("record_save", project=NAME, items=[item("next"), item("next", "FAKE", files=["/etc/passwd"])])
    assert "R-99 가 없습니다" in a.refused("record_save", project=NAME, items=[item("next"), item("progress", "x", closes=["R-99"])])
    assert a.call("record_find", project=NAME)["total"] == 0
    save(a, item("next"))
    server.stop(hard=True)
    server.start()
    assert a.call("record_find", project=NAME)["total"] == 1


def test_raw_text_is_refused_and_secrets_are_masked(server, two):
    a, _ = two
    make(a)
    for bad, why in (("\n".join(f"FAKE 줄 {i}" for i in range(41)), "요점"), ("```\na\n```\n```\nb\n```", "요점"), ("FAKE" * 600, "2000")):
        assert why in a.refused("record_save", project=NAME, items=[item("progress", bad)]).replace(",", "")
    for path in ("../x", "C:\\x\\y", "/home/fake/x", "\\\\fake\\x", "~/x"):
        assert "저장소 안" in a.refused("record_save", project=NAME, items=[item(files=[path])]), path
    secret = "sk-FAKEfakeFAKEfake1234567890abcd"
    got = save(a, item("next", f"FAKE 키는 {secret} 임", why=f"token={secret}", basis=f"password={secret}"))
    assert got["masked"] >= 3 and secret.encode() not in server.stored()


def test_history_shows_who_changed_what(two):
    a, b = two
    pid = share(a, b)
    save(a, item("next", "FAKE 처음 글"))
    ai(b, "copilot")("record_save", project=NAME, items=[item("next", "FAKE 고친 글", replaces="R-1")])
    one = a.call("record_find", project=NAME, id="R-2")
    assert one["before"][0]["text"] == "FAKE 처음 글" and one["by"] == b.name and any("copilot" in x["by"] for x in one["changes"])
    assert "R-2" in b.refused("record_save", project=NAME, items=[item("next", "FAKE 늦은 글", replaces="R-1")])
    assert a.call("record_find", project=NAME)["total"] == 1 and a.call("record_find", project=NAME, include_old=True)["total"] == 2
    assert b.post("/n/2/do", do="confirmed").status_code == 303 and "사람이 맞다고" in a.refused("record_save", project=NAME, items=[item("next", "FAKE", replaces="R-2")])
    page = a.web.get("/changes").text
    assert "기록을 바꿈" in page and "copilot 9.9" in page and "맞다고 확인" in page
    seq = re.search(r"/changes/(\d+)/undo", page)[1]
    assert a.post(f"/changes/{seq}/undo").status_code == 303 and a.call("record_find", project=NAME, id="R-2")["state"] == "확인 전"
    assert a.post("/n/2/do", do="discard").status_code == 409                              # 남의 글은 못 지운다
    assert b.post("/n/2/do", do="discard").status_code == 303 and "없습니다" in a.refused("record_find", project=NAME, id="R-2") and pid
    seqs = re.findall(r"/changes/(\d+)/undo", b.web.get("/changes").text)
    for s in seqs:
        b.post(f"/changes/{s}/undo")
    assert "FAKE 고친 글" not in b.web.get("/changes").text and "없습니다" in a.refused("record_find", project=NAME, id="R-2")                # 지운 것은 되돌려도 살아나지 않는다


def test_text_cannot_be_rewritten_in_the_store(server, two):
    a, _ = two
    make(a)
    a.call("work_open", project=NAME, title="FAKE")
    save(a, item("next"), work="C-1")
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    for q in ("UPDATE notes SET text='x'", "UPDATE notes SET member=2", "UPDATE notes SET at='x'", "DELETE FROM notes", "UPDATE works SET title='x'", "DELETE FROM works"):
        with pytest.raises(sqlite3.IntegrityError, match="append only"):
            db.execute(q)
    db.close()


def test_taking_over_and_stale_holder(server, two):
    a, b = two
    share(a, b)
    one, other = ai(a, "claude-code"), ai(b, "pi")
    one("work_open", project=NAME, title="FAKE 일")
    assert "함께 고치고" in other("record_save", project=NAME, work="C-1", items=[item("next")])["message"]                 # 적을 수는 있지만 맡은 쪽은 그대로
    assert "claude-code" in other("work_open", project=NAME, work="C-1")["working_now"]
    assert "넘겨받음" in other("work_open", project=NAME, work="C-1", take_over=True)["message"]
    assert "pi 9.9" in one("project_open", project=NAME)["works"][0]["working_now"]
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    db.execute("UPDATE works SET held='2026-01-01T00:00:00+00:00'")
    db.commit()
    db.close()
    assert "claude-code" in one("work_open", project=NAME, work="C-1")["working_now"]       # 오래 조용하면 바로 맡는다
    assert other("work_open", project=NAME, title="fake  일")["id"] == "C-1"                # 같은 제목으로 둘을 만들지 않는다


def test_server_says_unwritten_things_are_not_collected(two):
    a, _ = two
    r = a.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "fake", "version": "1"}}).json()["result"]["instructions"]
    assert "적지 않은 내용은 저절로 모이지 않습니다" in r and "끝내거나 멈추거나 넘기기 전에는 꼭" in r and len(r) < 2500
    tools = [t for t in a.rpc("tools/list").json()["result"]["tools"] if t["name"] in ("project_list", "project_open", "work_open", "record_save", "record_find")]
    size = sum(len(json.dumps(t, ensure_ascii=False)) for t in tools)
    assert len(tools) == 5 and size < 5000, size


@pytest.mark.parametrize("head,want", [({"User-Agent": "undici"}, "fake-cli"), ({"User-Agent": "undici", "X-AI-Client": "pi"}, "pi · fake-cli"), ({"User-Agent": "fake-agent/3.1 (x)"}, "fake-agent 3.1 · fake-cli")])
def test_which_ai_is_shown_only_when_it_is_known(two, head, want):
    """옛 규격으로 붙는 도구는 부를 때마다 이름을 대지 않는다. 모르면 연결 이름만 보이고, 짐작하지 않는다."""
    a, _ = two
    make(a)
    r = httpx.post(a.server.url + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "record_save", "arguments": {"project": NAME, "items": [item("next")]}}},
                   headers={"Authorization": f"Bearer {a.token}", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18", **head})
    assert not r.json()["result"].get("isError") and a.call("record_find", project=NAME)["items"][0]["ai"] == want


def test_scrub_reaches_works_notes_and_kept_answers(server, two):
    """못 가린 값이 저장됐을 때 관리자가 지우는 길은 새 표까지 닿는다. 글을 고치지 못하게 한 장치는 그대로 남는다."""
    a, _ = two
    make(a)
    word = "FAKE김가짜"
    a.call("work_open", project=NAME, title=f"일 {word}", goal=f"목표 {word}")
    ai(a, "claude-code")("record_save", key="toolu_FAKE_0001", project=NAME, work="C-1", items=[item(k, f"{k} {word}", why=word, basis=word, files=[f"src/{word}.py"]) for k in ("next", "decision", "tried", "done")])
    assert word.encode() in server.stored()
    server.cmd("scrub", stdin=f"{word}\n")
    assert word.encode() not in server.stored() and a.call("record_find", project=NAME)["total"] == 4
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    with pytest.raises(sqlite3.IntegrityError, match="append only"):
        db.execute("UPDATE notes SET text='x'")
    db.close()


def test_scrub_knows_every_table_that_holds_text(tmp_path):
    """새 표를 더하고 지우는 곳에 적지 않으면 여기서 걸린다."""
    import inspect

    from team_knowledge import __main__ as m
    from team_knowledge.store import Store
    db = Store(tmp_path / "d").open()
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    left = {t for t in tables if f'"{t}"' not in inspect.getsource(m._scrub) and any(c[2] == "TEXT" for c in db.execute(f"PRAGMA table_info({t})"))}
    db.close()
    assert left == {"access", "ai_calls", "invites", "looked", "members", "pairs", "repos", "sessions", "tasks"}         # 사람 이름, 상태, 시각, 지문뿐인 표
