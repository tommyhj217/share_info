"""할 일과 '오늘'. 서버를 띄우고 HTTP 로 붙는다. 이름과 글은 모두 FAKE."""
import re
import sqlite3
from datetime import date, datetime, timedelta

import httpx2 as httpx
import pytest
from test_decisions import Pc
from test_server import together

from team_knowledge import store as st, tasks
from team_knowledge.backup import KST

pytestmark = pytest.mark.together

TODAY = datetime.now(KST).date()


def ids(person):
    """이름 → 번호. '새 할 일' 의 고르는 칸에서 읽는다."""
    return {n: int(i) for i, n in re.findall(r'<option value="(\d+)"[^>]*>(FAKE-[^<]+)</option>', person.web.get("/w").text)}


def seen(p, tid):
    return re.search(r'name="seen" value="(\d+)"', p.web.get(f"/w/{tid}").text)[1]


def do(p, tid, act, **kw):
    return p.post(f"/w/{tid}/do", do=act, **{"seen": seen(p, tid), **kw}).status_code


def new(p, title="FAKE 할 일", **kw):
    """웹에서 만든다. 담당자를 안 적으면 만든 사람."""
    r = p.post("/w", **{"title": title, "owner": ids(p)[p.name], **kw})
    assert r.status_code == 303, r.text
    return max(int(i["id"][2:]) for i in p.call("task_list", state="all", limit=50)["items"])


def row(server, sql, *a):
    with sqlite3.connect(server.folder / "data" / "team.sqlite") as db:
        return db.execute(sql, a).fetchall()


def text(r):
    return r["content"][0]["text"]


# ---- 에이전트는 제안과 보고만
def test_an_agent_only_proposes_and_a_person_decides(two):
    a, b = two
    got = a.call("task_propose", title="FAKE 문서 고치기", body="FAKE 표가 맞으면 끝", project="FAKE 과제", due="2027-01-05", owner=b.name, source="FAKE 회의")
    assert got["id"] == "W-1" and "사람이" in got["message"]
    assert a.call("task_list")["total"] == 0 and a.call("task_list", state="proposed")["items"][0]["state"] == "제안(확인 전)"
    assert a.call("task_read", id="W-1")["owner"] == ""                                   # 권한 담당자는 담당자가 아니다
    assert "FAKE 문서 고치기" not in b.web.get("/today").text and "FAKE 문서 고치기" in b.web.get("/review").text
    page = a.web.get("/w/1").text
    assert 'value="2027-01-05"' in page and f'selected>{b.name}<' in page
    assert do(a, 1, "yes", owner=ids(a)[b.name], due="2027-01-06") == 303                  # 사람이 날짜를 고쳐 받아들임
    t = a.call("task_read", id="W-1")
    assert (t["state"], t["due"], t["owner"], t["offered_to"]) == ("할 일", "2027-01-06", "", f"{b.name} (맡김, 받기 전)")
    assert do(a, 1, "yes") == 409                                                         # 두 번은 안 된다


def test_refused_proposal_tells_the_agent_why(two):
    a, b = two
    a.call("task_propose", title="FAKE 제안")
    assert do(b, 1, "no", reason="FAKE 이미 했음") == 303
    t = a.call("task_read", id="W-1")
    assert t["state"] == "받지 않음" and t["reports"][0]["text"] == "FAKE 이미 했음" and "FAKE 제안" not in a.web.get("/review").text


def test_no_way_for_a_token_to_change_a_task(server, two):
    a, _ = two
    new(a)
    props = {t["name"]: set(t["inputSchema"]["properties"]) for t in a.rpc("tools/list").json()["result"]["tools"] if t["name"].startswith("task_")}
    assert props["task_report"] == {"id", "kind", "text"} and not {"state", "accept", "assign"} & props["task_propose"]
    for extra in ({"state": "done"}, {"owner": a.name}, {"due": "2027-01-01"}):
        assert "모르는 인자" in a.refused("task_report", id="W-1", kind="done", text="FAKE", **extra)
    for tool in ("task_state", "task_accept", "task_assign", "memo_list"):
        assert "그런 도구가 없습니다" in a.refused(tool, id="W-1")
    for path in ("/w", "/w/1/do", "/memo", "/memo/1", "/h/1/mark"):
        assert httpx.post(server.url + path, data={"do": "done", "csrf": a.token}, headers={"Authorization": f"Bearer {a.token}"}).status_code == 401
        assert a.web.post(path, data={"do": "done"}).status_code == 403
    assert a.call("task_read", id="W-1")["state"] == "할 일"


def test_done_is_only_a_claim_until_a_person_agrees(two):
    a, b = two
    new(a)
    assert "담당자는 이 사용자가 아닙니다" in b.refused("task_report", id="W-1", kind="done", text="FAKE")
    got = a.call("task_report", id="W-1", kind="done", text="FAKE 시험 3개 통과")
    assert got["state"] == "할 일" and "아직 끝난 것이 아닙니다" in got["message"]
    assert a.call("task_report", id="W-1", kind="done", text="FAKE 시험 3개 통과")["changed"] is False
    assert a.call("task_list")["items"][0]["reported"] == "다 했다고 함" and a.call("task_list", state="done")["total"] == 0
    assert "에이전트가 다 했다고 한 내 일" in a.web.get("/today").text and "에이전트가 다 했다고 한 내 일" not in b.web.get("/today").text
    assert do(a, 1, "say", text="FAKE 사람 메모") == 303 and "reported" in a.call("task_list")["items"][0]      # 사람이 진행을 적어도 확인은 남는다
    assert do(a, 1, "more", text="FAKE 하나가 빠짐") == 303
    assert "reported" not in a.call("task_list")["items"][0] and "FAKE 하나가 빠짐" in str(a.call("task_read", id="W-1")["reports"])
    a.call("task_report", id="W-1", kind="done", text="FAKE 이제 다 함")
    assert do(a, 1, "done") == 303 and a.call("task_read", id="W-1")["state"] == "끝"
    assert "보고를 받지 않습니다" in a.refused("task_report", id="W-1", kind="progress", text="FAKE")
    assert do(a, 1, "todo") == 303 and "reported" not in a.call("task_list")["items"][0]     # 다시 열면 지난 보고가 되살아나지 않는다


# ---- 맡기기
def test_a_given_task_is_theirs_only_after_they_accept(server, two):
    a, b = two
    c = server.person("FAKE-다")
    new(a, owner=ids(a)[b.name])
    t = a.call("task_read", id="W-1")
    assert t["owner"] == "" and "받기 전" in t["offered_to"]
    assert "아직 받지 않은 일" in b.refused("task_report", id="W-1", kind="progress", text="FAKE")
    assert "나에게 맡긴 일" in b.web.get("/today").text and "FAKE-가 님이 맡김" in b.web.get("/today").text and "FAKE-나 님이 받기 전" in a.web.get("/today").text
    assert do(a, 1, "accept") == do(c, 1, "accept") == 409                                 # 맡은 본인만
    assert do(b, 1, "accept") == 303 and a.call("task_read", id="W-1")["owner"] == b.name
    assert do(b, 1, "assign", owner=ids(b)[c.name]) == 303                                 # 받기 전에는 앞의 담당자가 그대로
    t = a.call("task_read", id="W-1")
    assert t["owner"] == b.name and c.name in t["offered_to"]
    assert do(c, 1, "give_back", reason="FAKE 이번 주는 바쁨") == 303
    t = a.call("task_read", id="W-1")
    assert t["owner"] == b.name and "offered_to" not in t and t["reports"][0]["text"] == "FAKE 이번 주는 바쁨"
    assert do(c, 1, "accept") == 409


def test_people_switched_off_are_not_given_work(server, two):
    a, b = two
    new(a, owner=ids(a)[b.name])
    do(b, 1, "accept")
    n = ids(a)[b.name]
    server.cmd("disable", b.name)
    assert "꺼 둔 사람" in a.web.get("/w?owner=none").text and "담당자 없는 할 일" in a.web.get("/today").text
    assert b.name not in ids(a) and do(a, 1, "assign", owner=n) == 409 and a.post("/w", title="FAKE", owner=n).status_code == 409
    assert "없습니다" in a.refused("task_propose", title="FAKE", owner=b.name)


# ---- 인계와 담당자
def test_claiming_a_handover_moves_the_owner_and_undo_moves_both(two):
    a, b = two
    new(a)
    assert "담당인 일에만" in b.refused("handover_post", summary="s", goal="g", done="d", failed="f", decided="d", remaining="r", task="W-1")     # 남의 일을 인계로 옮기지 못한다
    h = a.hand(task="W-1")
    assert "W-1" in h["message"] and a.hand(task="W-1")["changed"] is False
    assert a.call("task_read", id="W-1")["owner"] == a.name and a.call("task_read", id="W-1")["handovers"][0]["id"] == "H-1"
    got = b.call("handover_claim", id="H-1")
    assert got["task"] == "W-1" and "담당자도" in got["message"] and a.call("task_read", id="W-1")["owner"] == b.name
    b.call("task_report", id="W-1", kind="progress", text="FAKE 이어받음")
    log = a.web.get("/changes").text
    assert "H-1 와 함께" in log
    pair = int(re.search(r"(\d+)번 · [^<]*</span> <b>담당자가 바뀜", log)[1])
    assert a.post(f"/changes/{pair}/undo").status_code == 409                              # 담당자만 따로 되돌려 어긋나게 하지 못한다
    assert a.post(f"/changes/{pair - 1}/undo").status_code == 303
    assert a.call("task_read", id="W-1")["owner"] == a.name and a.call("handover_list")["total"] == 1
    last = max(int(x) for x in re.findall(r"/changes/(\d+)/undo", a.web.get("/h/1").text))
    assert a.post(f"/changes/{last}/undo").status_code == 303                              # 되돌린 것을 되돌려도 둘이 함께
    assert a.call("task_read", id="W-1")["owner"] == b.name and a.call("handover_list")["total"] == 0


def test_owner_follows_the_one_who_got_it_at_the_same_moment(server, two):
    a, b = two
    c = server.person("FAKE-다")
    for i in range(1, 9):
        new(a, f"FAKE 일 {i}")
        h = a.hand(f"FAKE 인계 {i}", task=f"W-{i}")["id"]
        got = together(*(lambda p=p: p.raw("handover_claim", id=h) for p in (b, c)))
        won = [p for p, r in zip((b, c), got, strict=True) if not r["isError"]]
        assert len(won) == 1 and a.call("task_read", id=f"W-{i}")["owner"] == won[0].name


def test_undoing_a_claim_keeps_a_later_owner(server, two):
    a, b = two
    c = server.person("FAKE-다")
    new(a)
    a.hand(task="W-1")
    b.call("handover_claim", id="H-1")
    do(b, 1, "assign", owner=ids(b)[c.name])
    do(c, 1, "accept")
    seq = row(server, "SELECT seq FROM changes WHERE action='claim'")[0][0]
    assert a.post(f"/changes/{seq}/undo").status_code == 303 and a.call("task_read", id="W-1")["owner"] == c.name


def test_a_closed_task_is_not_moved_and_links_are_for_people(two):
    a, b = two
    new(a)
    a.hand(task="W-1")
    do(a, 1, "done")
    b.call("handover_claim", id="H-1")
    assert a.call("task_read", id="W-1")["owner"] == a.name
    b.hand("FAKE 따로 올린 인계")
    a.call("handover_claim", id="H-2")
    assert b.post("/h/2/mark", do="task").status_code == 303                              # 인계로 할 일을 만들면 가져간 사람이 담당자
    t = a.call("task_read", id="W-2")
    assert t["owner"] == a.name and "FAKE 남은 일" in t["body"] and t["handovers"][0]["id"] == "H-2" and b.post("/h/2/mark", do="task").status_code == 409
    assert b.post("/h/2/mark", do="link", task="").status_code == 303 and "task" not in a.call("handover_read", id="H-2")
    assert b.post("/h/2/mark", do="link", task="W-1").status_code == 409 and b.post("/h/2/mark", do="link", task="W-99").status_code == 409


# ---- 빠른 메모
def test_a_memo_is_seen_by_its_writer_only(server, two):
    a, b = two
    word = "FAKE나만볼메모"
    assert a.post("/memo", text=f"{word} 010-1234-5678").status_code == 303
    assert word in a.web.get("/today").text and "[가림:전화]" in a.web.get("/today").text and "메모 적음" in a.web.get("/changes").text
    for path in ("/", "/review", "/w", "/w?q=FAKE나만볼", "/w?state=all", "/w/month", "/changes", "/k", "/k?q=FAKE나만볼", "/d", "/r"):
        assert word not in b.web.get(path).text and "메모 적음" not in b.web.get(path).text, path
    for p in (a, b):                                                                      # 쓴 사람의 에이전트에게도 없다
        for tool in ("task_list", "knowledge_search", "handover_list", "decision_search"):
            assert word not in text(p.raw(tool)) + text(p.raw(tool, **({} if tool == "handover_list" else {"query": word})))
    seq = row(server, "SELECT seq FROM changes WHERE kind='memo'")[0][0]
    no = b.post(f"/changes/{seq}/undo")
    assert no.status_code == 409 and f"변경 {seq}번이 없습니다" in no.text
    assert b.post("/memo/1", do="discard").status_code == b.post("/memo/1", do="task").status_code == b.post("/memo/9", do="discard").status_code == 409
    assert a.post("/memo/1", do="discard").status_code == 303 and row(server, "SELECT text, gone FROM memos") == [("", 1)]


def test_a_memo_becomes_a_team_task(two):
    a, b = two
    a.post("/memo", text="FAKE 첫 줄\nFAKE 둘째 줄")
    r = a.post("/memo/1", do="task")
    assert r.headers["location"] == "/w/1"
    t = b.call("task_read", id="W-1")
    assert (t["title"], t["body"], t["owner"]) == ("FAKE 첫 줄 FAKE 둘째 줄", "FAKE 첫 줄\nFAKE 둘째 줄", a.name) and "메모 0" not in a.web.get("/today").text and "/memo/1" not in a.web.get("/today").text


# ---- 함께 고치기, 되돌리기, 숨기기
def test_a_stale_screen_does_not_overwrite(two):
    a, b = two
    new(a)
    old = seen(b, 1)
    form = {"title": "FAKE 가가 고침", "body": "FAKE", "project": "", "priority": 1, "due": ""}
    assert do(a, 1, "edit", **form) == 303
    for act, kw in (("edit", {**form, "title": "FAKE 나가 고침"}), ("done", {}), ("assign", {"owner": ids(b)[b.name]})):
        r = b.post("/w/1/do", do=act, seen=old, **kw)
        assert r.status_code == 409 and "바뀌었습니다" in r.text
    t = a.call("task_read", id="W-1")
    assert (t["title"], t["priority"], t["state"], t["owner"]) == ("FAKE 가가 고침", "먼저", "할 일", a.name)
    now = seen(a, 1)
    got = together(*(lambda p=p: p.post("/w/1/do", do="edit", seen=now, **{**form, "title": f"FAKE {p.name}"}).status_code for p in (a, b)))
    assert sorted(got) == [303, 409]                                                      # 같은 순간에도 하나만


def test_every_change_can_be_undone_and_old_text_stays(server, two):
    a, _ = two
    new(a, "FAKE 처음", body="FAKE 처음 글")
    do(a, 1, "edit", title="FAKE 고침", body="FAKE 고친 글", project="FAKE 과제", priority=1, due="2027-02-03")
    do(a, 1, "blocked", reason="FAKE 기다림")
    assert a.call("task_read", id="W-1")["state"] == "막힘" and "FAKE 처음 글" in a.web.get("/w/1").text
    first, *later = [r[0] for r in row(server, "SELECT seq FROM changes WHERE kind='task' ORDER BY seq")]
    assert len(later) == 2 and a.post(f"/changes/{first}/undo").status_code == 409         # 나중 것부터
    for s in (*reversed(later), first):
        assert a.post(f"/changes/{s}/undo").status_code == 303
    assert "W-1 가 없습니다" in a.refused("task_read", id="W-1") and a.web.get("/w/1").status_code == 409
    a.post(f"/changes/{max(int(x) for x in re.findall(r'/changes/([0-9]+)/undo', a.web.get('/changes').text))}/undo")
    t = a.call("task_read", id="W-1")
    assert (t["title"], t["body"], t["priority"], "due" in t) == ("FAKE 처음", "FAKE 처음 글", "보통", False)
    with sqlite3.connect(server.folder / "data" / "team.sqlite") as db:
        for sql in ("UPDATE task_texts SET body='x'", "DELETE FROM task_texts", "UPDATE reports SET text='x'", "DELETE FROM reports", "DELETE FROM tasks"):
            with pytest.raises(sqlite3.IntegrityError, match="append only"):
                db.execute(sql)


def test_a_hidden_task_looks_missing_to_agents(two):
    a, b = two
    new(a, "FAKE비밀일", body="FAKE 숨은 내용", project="FAKE숨은과제")
    a.call("task_report", id="W-1", kind="progress", text="FAKE 숨은 보고")
    a.hand("FAKE 보통 인계", task="W-1")
    assert do(b, 1, "hide") == 303
    for p in (a, b):
        for args in ({}, {"state": "all"}, {"query": "비밀일"}, {"project": "FAKE숨은과제"}, {"mine": True}):
            assert p.call("task_list", **args)["total"] == 0
        for tool, more in (("task_read", {}), ("task_report", {"kind": "done", "text": "FAKE"})):
            assert text(p.raw(tool, id="W-1", **more)).replace("W-1", "W-9") == text(p.raw(tool, id="W-9", **more))
        five = dict(summary="FAKE", goal="g", done="d", failed="f", decided="d", remaining="r")
        assert p.refused("handover_post", task="W-1", **five).replace("W-1", "W-9") == p.refused("handover_post", task="W-9", **five)
        assert "task" not in p.call("handover_read", id="H-1")
    assert a.call("task_propose", title="FAKE비밀일", project="FAKE숨은과제")["id"] == "W-2"              # 겹친다고 알려 주지 않는다. 사람 화면에만 나온다
    assert "제목이 비슷한 할 일" in a.web.get("/w/2").text and "FAKE 숨은 내용" in b.web.get("/w/1").text and "이어진 인계는 에이전트에게 보입니다" in a.web.get("/w/1").text
    got = b.call("handover_claim", id="H-1")                                              # 담당자는 바뀌지만 답에 할 일이 있다는 말이 없다
    assert "W-" not in str(got) and "담당자" not in got["message"] and f"담당자 <b>{b.name}</b>" in a.web.get("/w/1").text


def test_proposals_are_not_doubled(two):
    a, b = two
    first = a.call("task_propose", title="FAKE 같은 일", body="FAKE")
    assert a.call("task_propose", title="FAKE 같은 일", body="FAKE") == {"id": first["id"], "changed": False, "message": "같은 제안이 이미 기다리고 있어 새로 올리지 않았습니다."}
    assert "W-1" in b.refused("task_propose", title="fake  같은일", body="FAKE 다름")
    assert b.call("task_propose", title="FAKE 같은 일", project="FAKE 다른 과제")["changed"]
    for bad in ("내일", "2026-13-01", "20261231", "1999-01-01"):
        assert "마감일" in a.refused("task_propose", title="FAKE 날짜", due=bad)


def test_secrets_are_masked_everywhere(server, two):
    a, _ = two
    secret, phone = "FAKEpw9!zz", "010-9876-5432"
    dirty = f"비밀번호: {secret} 연락 {phone}"
    a.call("task_propose", title=dirty, body=dirty, project=phone, source=dirty)
    new(a, dirty, body=dirty, project=phone)
    do(a, 2, "edit", title=dirty + " 둘", body=dirty, project=phone, priority=2, due="")
    a.call("task_report", id="W-2", kind="done", text=dirty)
    do(a, 2, "more", text=dirty), do(a, 2, "blocked", reason=dirty), do(a, 1, "no", reason=dirty)
    a.post("/memo", text=dirty)
    a.web.get("/w", params={"q": dirty})
    server.stop()
    for bad in (secret, phone):
        assert bad.encode() not in server.stored()
    server.start()


def test_scrub_reaches_tasks_and_memos(server, two):
    a, _ = two
    new(a, "FAKE 홍길동가짜", body="홍길동가짜")
    a.call("task_report", id="W-1", kind="progress", text="홍길동가짜")
    a.post("/memo", text="홍길동가짜")
    server.cmd("scrub", stdin="홍길동가짜\n")
    assert "홍길동가짜" not in server.stored().decode("utf-8", "replace") and "[가림:지움]" in a.call("task_read", id="W-1")["title"]


# ---- 화면
def test_every_task_page_opens_in_every_state(two):
    a, b = two
    evil = 'FAKE <script>alert(1)</script> "><img src=x> {{ 7*7 }}'
    for i, s in enumerate(("todo", "doing", "blocked", "done", "dropped"), 1):
        new(a, f"{evil} {i}", body=evil, project=evil[:40], due=(TODAY + timedelta(days=i - 3)).isoformat())
        if s != "todo":
            assert do(a, i, s, reason=evil) == 303
    a.call("task_propose", title=f"{evil} 제안", body=evil, source=evil, owner=b.name)
    a.call("task_propose", title=f"{evil} 거절", body=evil)
    do(a, 7, "no", reason=evil)
    a.call("task_report", id="W-1", kind="done", text=evil), a.call("task_report", id="W-2", kind="blocked", text=evil)
    a.hand(task="W-1")
    a.post("/memo", text=evil)
    new(a, evil, owner=ids(a)[b.name])
    states = [f"/w?state={s}" for s in (*tasks.STATE, "all", "nope'")]
    paths = ["/", "/review", "/w", "/w?owner=me", "/w?owner=none", "/w?owner=2", "/w?owner=x&offset=x", "/w/month", "/w/month?month=2027-01&owner=me", "/w/month?month=9999-99", "/w/month?month=0001-01", "/changes", "/h/1", *states, *(f"/w/{i}" for i in range(1, 9))]
    for p in (a, b):
        for path in paths:
            r = p.web.get(path)
            assert r.status_code == 200, path
            assert "<script" not in r.text and "<img" not in r.text and "49 " not in r.text, path
    for path in ("/w/99", "/w/0", f"/w/{'9' * 30}", f"/k/{'9' * 30}"):
        assert a.web.get(path).status_code == 409, path


def test_today_puts_the_most_pressing_first(two):
    a, b = two
    at = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731
    for title, kw in (("FAKE 먼 일", {"due": at(30)}), ("FAKE 날 없음", {}), ("FAKE 이번 주", {"due": at(7)}), ("FAKE 하는 중", {}), ("FAKE 오늘 것", {"due": at(0)}), ("FAKE 늦은 것", {"due": at(-2)})):
        new(a, title, **kw)
    do(a, 4, "doing")
    page = a.web.get("/today").text
    order = [page.index(t) for t in ("FAKE 늦은 것", "FAKE 오늘 것", "FAKE 하는 중", "FAKE 이번 주")]
    assert order == sorted(order) and "2일 늦음" in page and "오늘까지" in page and "FAKE 먼 일" not in page and "여기 없는 것 2건" in page
    assert "FAKE 늦은 것" not in b.web.get("/today").text and "FAKE 늦은 것" in b.web.get("/w").text
    do(a, 6, "done")
    assert "끝난 할 일" in b.web.get("/today").text and b.call("task_list")["today"] == TODAY.isoformat()
    month = a.web.get(f"/w/month?month={at(0)[:7]}").text
    assert "FAKE 오늘 것" in month and "FAKE 날 없음" in month.split("마감일이 없는 일")[1]


def test_today_shows_only_decisions_i_may_see(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    pa.send(("U", "저장은 파일로 하자. 이유는 FAKE"))
    pa.send(("U", "저장은 SQLite 로 하자. 이유는 FAKE"))
    a.post("/pairs", a=1, b=2, do="replaces")
    assert "바뀐 결정" not in b.web.get("/today").text and "팀에 보이는 확인 전 결정" not in b.web.get("/today").text and "나만 보는 결정과 요약" in a.web.get("/today").text
    a.post("/r/do", do="share", pick=["d2", "d1"])
    assert "바뀐 결정" in b.web.get("/today").text and "팀에 보이는 확인 전 결정" in b.web.get("/today").text
    pb.send(("U", "화면은 HTML 로 하자"))
    assert "이유가 빈 내 결정" in b.web.get("/today").text and "이유가 빈 내 결정" not in a.web.get("/today").text


# ---- 날짜 (서버 없이)
@pytest.mark.parametrize("utc, day", [("2026-12-28T14:59:59", "2026-12-28"), ("2026-12-28T15:00:00", "2026-12-29"), ("2026-12-31T15:00:00", "2027-01-01")])
def test_the_day_changes_at_midnight_in_korea(tmp_path, monkeypatch, utc, day):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(utc + "+00:00").astimezone(tz)
    monkeypatch.setattr(tasks, "datetime", Clock)
    s = st.Store(tmp_path)
    with s.write() as db:
        db.execute("INSERT INTO members(name,name_key,password,created) VALUES('FAKE','fake','x','x')")
    me = st.Actor(1, "web")
    assert tasks.today().isoformat() == day
    for due in ("2026-12-28", "2026-12-29", "2027-01-01"):
        tasks.add(s, me, f"FAKE {due}", due=due, owner=1)
    got = {t["due"]: t.get("when", "") for t in tasks.board(s, me)["items"]}
    for due, when in got.items():
        left = (date.fromisoformat(due) - date.fromisoformat(day)).days
        assert when == ("" if left > 0 else "오늘까지" if left == 0 else f"{-left}일 늦음")
    assert tasks.month(s, me)["title"] == f"{day[:4]}년 {int(day[5:7])}월"


def test_only_people_reach_the_functions_behind_the_screens(tmp_path):
    """화면을 거치지 않고 불러도 에이전트는 막힌다."""
    s, agent = st.Store(tmp_path), st.Actor(1, "mcp", "fake")
    with s.write() as db:
        db.execute("INSERT INTO members(name,name_key,password,created) VALUES('FAKE','fake','x','x')")
    tasks.add(s, st.Actor(1, "web"), "FAKE", owner=1)
    for f, args in ((tasks.add, ("t",)), (tasks.edit, (1, 1, "t", "", "", 2, "")), (tasks.answer, (1, 1, True)), (tasks.assign, (1, 1, 1)), (tasks.respond, (1, True)), (tasks.set_state, (1, 1, "done")),
                    (tasks.comment, (1, "t")), (tasks.link, (1, 1)), (tasks.from_handover, (1,)), (tasks.memos, ()), (tasks.memo_add, ("t",)), (tasks.memo_do, (1, "task")), (tasks.home, ())):
        with pytest.raises(st.Refused, match="사람"):
            f(s, agent, *args)
