"""업무 이력 화면: 작업에 잇지 않은 기록도 보이는지, 타임라인과 검색, 권한. 서버를 띄우고 HTTP 로 본다. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor

import httpx2 as httpx
from conftest import PW, Person, Server
from test_access import NAME, WORD, make, open_all, role
from test_works import item, save


def test_a_record_without_a_work_is_on_the_project_and_its_own_page(two):
    """work 를 적지 않은 R-1 은 저장은 되지만 어느 화면에도 없었다."""
    a, b = two
    pid = make(a)
    open_all(a, pid)
    got = save(a, item("next", f"{WORD} 이어지지 않은 글", why="FAKE 까닭", basis="FAKE 근거"))
    assert got["saved"][0]["id"] == "R-1" and "work" not in got
    page = a.web.get(f"/p/{pid}").text
    assert WORD in page and "/n/1" in page and "작업에 잇지 않음" in page
    one = a.web.get("/n/1")
    assert one.status_code == 200 and WORD in one.text and "FAKE 까닭" in one.text and "FAKE 근거" in one.text and "확인 전" in one.text and "작업에 잇지 않음" in one.text
    assert '/n/1"' in a.web.get("/changes").text
    r = a.post("/n/1/do", do="confirmed")
    assert r.status_code == 303 and r.headers["location"] == "/n/1" and "사람이 맞다고 함" in a.web.get("/n/1").text
    for path in (f"/p/{pid}", "/n/1"):                                                   # 구성원이 아니면 없는 것과 같은 답
        assert b.web.get(path).status_code == 409 and WORD not in b.web.get(path).text
    assert b.web.get("/n/1").text.replace("R-1", "") == b.web.get("/n/999").text.replace("R-999", "")
    role(a, pid, b, "read")
    assert WORD in b.web.get("/n/1").text and WORD in b.web.get(f"/p/{pid}").text and 'value="confirmed"' not in b.web.get("/n/1").text
    role(a, pid, b, "none")
    assert b.web.get("/n/1").status_code == 409
    r = a.post("/n/1/do", do="discard")
    assert r.status_code == 303 and r.headers["location"] == f"/p/{pid}" and WORD not in a.web.get(f"/p/{pid}").text and a.web.get("/n/1").status_code == 409


def test_a_linked_record_goes_back_to_its_work(two):
    a, _ = two
    make(a)
    a.call("work_open", project=NAME, title="FAKE 일")
    save(a, item("next"), work="C-1")
    assert a.post("/n/1/do", do="confirmed").headers["location"] == "/c/1" and "/c/1" in a.web.get("/n/1").text


# ---- PC 가 보내는 자동 요약
KEY = "c" * 64


class Auto:
    """PC 한 대. 실제 PC 도구와 이어 보는 시험은 저장소 맨 위 tests/test_auto_server.py."""

    def __init__(self, person, key=KEY, name=NAME):
        self.p, self.key = person, key
        self.r = self.req("/api/project", {"key": key, "name": name})

    def req(self, path, body):
        return httpx.post(self.p.server.url + path, json=body, headers={"Authorization": f"Bearer {self.p.token}"}, timeout=30)

    def send(self, n=1, after=0, **kw):
        body = {"project": self.key, "session": hashlib.sha256(f"FAKE{n}".encode()).hexdigest(), "after": after, "upto": after + 5, "tool": "claude-code", "started": f"2026-12-2{n}T00:00:00+00:00", "ended": f"2026-12-2{n}T01:00:00+00:00",
                "title": f"{WORD} 한 일 {n}", "done": [f"{WORD} 한 일 {n}"], **kw}
        return self.req("/api/auto", body)


FULL = {"remaining": ["FAKE 큰 파일 보기"], "blocked": ["FAKE 권한 없음"], "tried": [{"what": "FAKE 통째로 읽기", "why": "FAKE 메모리 부족", "files": ["src/a.py"]}],
        "decisions": [{"topic": "FAKE 저장", "what": "FAKE 저장은 SQLite 로 한다", "why": "FAKE 설치할 것이 없어서"}, {"what": "FAKE 표준만 쓴다", "said": True}],
        "commits": [{"id": "a1b2c3d4e5", "title": "FAKE 가져오기 고침"}], "checks": [{"name": "pytest", "result": "pass", "at": "2026-12-21T00:59:00+00:00"}], "files": ["src/a.py", "/etc/passwd", "../x"]}


def test_auto_summary_is_saved_once_and_private_until_shared(two):
    a, b = two
    pa = Auto(a)
    assert pa.r.json()["auto"] is True
    pid = int(pa.r.json()["id"][2:])
    first, again = pa.send(**FULL).json(), pa.send(**FULL).json()                         # 답만 끊겨 다시 온 것
    assert first["record"] == again["record"] and again["again"] and not first["again"]
    with ThreadPoolExecutor(8) as ex:                                                     # 한꺼번에 와도 하나
        assert len({r.json()["record"] for r in ex.map(lambda _: pa.send(2), range(8))}) == 1
    role(a, pid, b, "write")
    page = a.web.get("/t").text
    for w in (f"{WORD} 한 일 1", "FAKE 큰 파일 보기", "FAKE 권한 없음", "FAKE 통째로 읽기", "FAKE 저장은 SQLite", "a1b2c3d4e", "pytest 통과", "AI 요약 아님", "확인 전", "나만 보임", "src/a.py"):
        assert w in page, w
    assert "passwd" not in page and "../x" not in page and page.count(f"{WORD} 한 일 2</a>") == 1
    one = f"/s/{first['record']}"
    assert "AI 추정" in a.web.get(one).text and "말한 것" in a.web.get(one).text
    for path in ("/t", f"/p/{pid}", "/", "/changes", "/t?q=" + WORD, "/r?team=1"):           # 구성원이어도 공유 전에는 모른다
        assert WORD not in b.web.get(path).text.replace(f'value="{WORD}"', ""), path             # 검색창에 되비춘 낱말은 뺀다
    assert b.web.get(one).status_code == 409 and b.web.get(one).text.replace(f"요약 {first['record']} ", "") == b.web.get("/s/999").text.replace("요약 999 ", "")
    for do in ("confirmed", "share", "discard"):
        assert b.post(one + "/do", do=do).status_code == 409
    assert "recent_sessions" not in b.call("project_open", project=NAME)["notes"]
    assert a.post(one + "/do", do="share").status_code == 303 and WORD in b.web.get("/t").text and b.web.get(one).status_code == 200
    got = b.call("project_open", project=NAME)["notes"]["recent_sessions"]
    assert [x["title"] for x in got] == [f"{WORD} 한 일 1"] and got[0]["state"] == "확인 전" and "규칙으로" in got[0]["how"]
    role(a, pid, b, "none")
    assert b.web.get(one).status_code == 409 and WORD not in b.web.get("/t").text


def test_auto_share_switch_makes_it_flow_without_asking_each_time(two):
    a, b = two
    pa = Auto(a)
    pid = int(pa.r.json()["id"][2:])
    role(a, pid, b, "read")
    a.post("/r/do", do="auto", project=pid, records="1", decisions="1", tried="1")
    pa.send(**FULL)
    assert WORD in b.web.get("/t").text and b.call("record_find", project=NAME, query="큰 파일")["items"][0]["id"].startswith("S-")
    assert b.call("record_find", project=NAME, id="S-1")["blocked"] == ["FAKE 권한 없음"]


def test_wrong_summary_is_not_handed_on_and_can_be_undone(two):
    a, _ = two
    pa = Auto(a)
    rid = pa.send().json()["record"]
    a.post(f"/s/{rid}/do", do="rejected")
    assert "recent_sessions" not in a.call("project_open", project=NAME)["notes"] and a.call("record_find", project=NAME)["total"] == 0 and "틀림" in a.web.get("/t").text
    seq = re.search(r"/changes/(\d+)/undo", a.web.get(f"/s/{rid}").text)[1]
    assert a.post(f"/changes/{seq}/undo").status_code == 303 and a.call("project_open", project=NAME)["notes"]["recent_sessions"]
    a.post(f"/s/{rid}/do", do="discard")
    assert WORD.encode() not in b"".join(a.web.get(p).content for p in ("/t", f"/s/{rid}", "/")) and a.web.get(f"/s/{rid}").status_code == 409


def test_projects_do_not_mix_and_strangers_cannot_send(two):
    a, b = two
    Auto(a).send(**FULL)
    other = Auto(a, "d" * 64, "FAKE 다른 과제")
    other.send(2, title="FAKE 다른 과제의 일", done=[])
    assert "FAKE 다른 과제의 일" not in a.web.get("/t?project=P-1").text and WORD not in a.web.get("/t?project=P-2").text and WORD not in a.web.get("/p/2").text
    assert [x["title"] for x in a.call("project_open", project="P-2")["notes"]["recent_sessions"]] == ["FAKE 다른 과제의 일"] and "없습니다" in a.refused("record_find", project="P-2", id="S-1")
    pb = Auto(b)                                                                          # 같은 저장소라도 구성원이 아니면
    assert pb.r.status_code == 409 and pb.send(3).status_code == 409 and pb.send(1).status_code == 409
    assert b.web.get("/t?project=P-1").text.replace("P-1", "") == b.web.get("/t?project=P-77").text.replace("P-77", "")
    make(a, "FAKE 셋째")
    a.call("work_open", project="FAKE 셋째", title="FAKE 남의 작업")
    rid = Auto(a).send(4, work=1).json()["record"]                                        # 다른 프로젝트의 작업 번호는 잇지 않는다
    assert "/c/1" not in a.web.get(f"/s/{rid}").text


def test_auto_masks_again_and_refuses_raw_text(server, two):
    a, _ = two
    pa = Auto(a)
    secret = "sk-FAKEfakeFAKEfake1234567890abcd"
    assert pa.send(done=[f"FAKE 키 {secret}"], title=f"token={secret}", commits=[{"id": "a" * 7, "title": f"password={secret}"}], decisions=[{"what": f"FAKE {secret} 를 쓴다", "why": secret}]).status_code == 200
    assert secret.encode() not in server.stored() and "가린 곳" in a.web.get("/t").text
    for bad in ({"done": ["x" * 601]}, {"done": ["x"] * 11}, {"lines": [{"who": "U", "text": "FAKE 대화"}]}, {"prompt": "FAKE"}, {"commits": [{"id": "a" * 7, "diff": "x"}]}, {"checks": [{"name": "x", "result": "pass", "output": "FAKE"}]}):
        r = pa.send(5, **bad)
        assert r.status_code == 400 and "FAKE" not in r.text, bad


def test_http_with_two_people_waits(tmp_path):
    s = Server(tmp_path)
    s.env["TK_BASE_URL"] = f"http://fake-server.test:{s.port}"
    s.start()
    try:
        httpx.post(s.url + re.search(r"/join/\S+", s.cmd("add", "FAKE-가"))[0], data={"password": PW, "again": PW})
        pa = Auto(Person(s, "FAKE-가"))
        assert pa.send().status_code == 200
        s.cmd("add", "FAKE-나")
        r = pa.send(2)
        assert r.status_code == 503 and r.json()["later"] and "HTTPS" in r.json()["error"]
    finally:
        s.stop()


def test_what_an_agent_saved_itself_is_not_made_twice(two):
    a, _ = two
    pa = Auto(a)
    save(a, item("decision", "FAKE 저장은 SQLite 로 한다", why="FAKE 설치할 것이 없어서"))
    pa.send(decisions=[FULL["decisions"][0]])
    assert a.call("decision_search", query="SQLite")["total"] == 1
    pa.send(2, decisions=[{"what": "FAKE 저장은 SQLite 로 한다", "why": ""}, {"what": "FAKE 화면은 HTML 로 한다"}])
    assert a.call("decision_search", query="SQLite")["total"] == 1 and a.call("decision_search", query="HTML")["total"] == 1


def test_search_filters_and_pages(two):
    a, _ = two
    pa = Auto(a)
    make(a, "FAKE 빈 과제")
    pa.send(1, **FULL)
    for n in range(35):
        save(a, item("next" if n % 2 else "progress", f"FAKE 글 {n}번"))
    first = a.web.get("/t?project=P-1").text
    assert first.count("작업에 잇지 않음") == 30 and "offset=30" in first and "더 보기" not in a.web.get("/t?project=P-1&offset=30").text
    assert WORD in a.web.get("/t?q=a1b2c3d4").text and WORD in a.web.get("/t?q=src/a.py").text and "찾지 못했습니다" in a.web.get("/t?q=FAKE없는낱말").text
    assert "FAKE 권한 없음" in a.web.get("/t?only=blocked").text and "FAKE 글" not in a.web.get("/t?only=blocked").text
    assert "FAKE 저장은 SQLite" in a.web.get("/t?kind=decision").text and "FAKE 글" not in a.web.get("/t?kind=decision").text
    assert "아직 없습니다" not in a.web.get("/t?project=P-1").text and "FAKE 글" not in a.web.get("/t?project=P-2").text
    for odd in ("/t?offset=-1", "/t?offset=99999999", "/t?kind=x", "/t?project=P-999999999", "/t?q=%27%22%3Cscript%3E"):
        got = a.web.get(odd)
        assert got.status_code == 200 and "<script>" not in got.text
