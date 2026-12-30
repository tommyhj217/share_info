"""자동으로 모은 결정: 공개 범위, 묶기, 이력, 대화를 남기지 않기. 서버를 띄우고 HTTP 로 붙는다. 모두 FAKE."""
from __future__ import annotations

import hashlib
import re
import subprocess
import threading
import time

import httpx2 as httpx
import pytest
from conftest import PW, ROOT, Person, Server
from fake_azure import auto, decision

pytestmark = pytest.mark.together

KEY = "a" * 64
CANARY = "FAKE원본표시글자"


class Pc:
    """PC 한 대가 하는 일 (실제 PC 도구와 이어 보는 시험은 저장소 맨 위 tests/test_team.py)."""

    def __init__(self, person, key=KEY, name="FAKE 과제"):
        self.p, self.key, self.n = person, key, 0
        self.req("POST", "/api/project", json={"key": key, "name": name})

    def req(self, method, path, **kw):
        return httpx.request(method, self.p.server.url + path, headers={"Authorization": f"Bearer {self.p.token}"}, timeout=60, **kw)

    def body(self, *lines, files=("src/store.py",), after=0, session=None, **kw):
        self.n += 1
        return {"project": self.key, "session": session or hashlib.sha256(f"{self.key}{self.p.name}{self.n}".encode()).hexdigest(), "after": after, "upto": after + 10, "tool": "claude-code", "started": "2026-12-28T00:00:00+00:00",
                "ended": "2026-12-28T01:00:00+00:00", "files": list(files), "lines": [{"who": w, "text": t, "t": "2026-12-28T00:30:00+00:00", "k": i} for i, (w, t) in enumerate(lines, 1)], **kw}

    def send(self, *lines, status=200, **kw):
        r = self.req("POST", "/api/sessions", json=self.body(*lines, **kw))
        assert r.status_code == status, r.text
        return r.json()

    def known(self):
        return self.req("GET", f"/api/decisions?project={self.key}").json()["items"]


SQLITE = ("U", "저장은 SQLite 로 하자. 이유는 설치할 것이 없어서")


def ids(got):
    return [d["id"] for d in got["decisions"]]


def test_private_until_shared_everywhere(team):
    server, a, b = team
    pa, pb = Pc(a), Pc(b)
    did, = ids(pa.send(SQLITE))
    for look in (lambda: str(pb.known()), lambda: str(b.call("decision_search", query="SQLite")), lambda: str(b.call("decision_search")), lambda: b.web.get("/d").text, lambda: b.web.get("/r?team=1").text,
                 lambda: b.web.get("/changes").text, lambda: b.web.get("/pairs").text, lambda: b.web.get("/").text):
        assert "SQLite" not in look() and f"D-{did}" not in look() and "D-" not in look()
    assert "확인 전 <a href=\"/d\">0건" in b.web.get("/review").text
    missing = b.refused("decision_read", id=f"D-{did}")
    assert missing == b.refused("decision_read", id="D-999").replace("999", str(did))      # 없는 것과 같은 답
    assert b.web.get(f"/d/{did}").status_code == 409
    seqs = re.findall(r"(\d+)번 ·", a.web.get("/changes").text)
    for s in seqs[:4]:
        assert b.post(f"/changes/{s}/undo").status_code == 409
    for do in ("share", "confirmed", "why", "discard"):                                     # 남이 대신 공유하거나 정하지 못한다
        assert b.post(f"/d/{did}/do", do=do, why="x").status_code == 409
    mine = a.call("decision_search", file="src/store.py")["items"][0]
    assert mine["scope"].startswith("나만 보임") and mine["decision"] == "[말한 것] 저장은 SQLite 로 하자" and mine["why"] == "[말한 것] 설치할 것이 없어서"

    assert a.post("/r/do", do="share", pick=f"d{did}").status_code == 303
    got, = pb.known()
    assert got["state"] == "확인 전" and got["by"] == "FAKE-가" and got["why"] == "[말한 것] 설치할 것이 없어서" and "scope" not in got
    assert f"D-{did}" in b.web.get("/changes").text and "공유 거두기" not in b.web.get(f"/d/{did}").text
    share = re.findall(r"/changes/(\d+)/undo", a.web.get("/changes").text)[0]
    assert b.post(f"/changes/{share}/undo").status_code == 409                              # 공유는 본인만 거둔다
    assert b.post(f"/d/{did}/do", do="confirmed").status_code == 303 and pa.known()[0]["state"] == "확정"
    assert a.post(f"/d/{did}/do", do="unshare").status_code == 303 and pb.known() == [] and f"D-{did}" not in b.web.get("/changes").text


def test_automatic_sharing_is_per_person_and_project_and_unconfirmed(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    old, = ids(pa.send(SQLITE))
    space = re.search(r'name="project" value="(\d+)"', a.web.get("/r").text)[1]
    assert a.post("/r/do", do="auto", project=space, decisions="1").status_code == 303
    new, = ids(pa.send(("U", "로그는 파일로 하자")))
    ids(pb.send(("U", "화면은 HTML 로 하자")))
    assert [x["id"] for x in pb.known() if x["by"] == "FAKE-가"] == [f"D-{new}"] and pb.known()[0]["state"] == "확인 전"        # 지난 것은 그대로
    assert [x["by"] for x in pa.known()] == ["FAKE-가"] * 2                                  # 남의 것은 켜지지 않는다
    assert old != new and "로그는" not in b.web.get("/r?team=1").text                         # 요약은 따로 켠다


def test_only_identical_ones_are_grouped_and_people_judge_the_rest(team):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    one, = ids(pa.send(SQLITE))
    two, = ids(pb.send(("U", "저장은  sqlite 로 하자. 이유는 설치할 것이 없어서")))
    other, = ids(pb.send(("U", "저장은 SQLite 로 하자. 이유는 백업이 쉬워서")))
    yaml, = ids(pb.send(("U", "저장은 YAML 로 하자")))
    for p, i in ((a, [one]), (b, [two, other, yaml])):
        p.post("/r/do", do="share", pick=[f"d{x}" for x in i])
    got = a.call("decision_search", query="저장")
    assert got["total"] == 3 and sum("also" in x for x in got["items"]) == 1                 # 이유가 다르면 묶지 않는다
    page = a.web.get("/pairs").text
    assert page.count('name="a"') == 3
    assert a.post("/pairs", a=min(one, other), b=max(one, other), do="same").status_code == 303
    got = a.call("decision_search", query="저장")
    both = next(x for x in got["items"] if "also" in x)
    assert got["total"] == 2 and "백업이 쉬워서" in str(both) and "설치할 것이 없어서" in str(both)      # 묶어도 두 이유가 다 보인다
    assert a.post("/pairs", a=two, b=yaml, do="different").status_code == 303 and "견줄 것이 없습니다" in a.web.get("/pairs").text


def test_changed_decision_keeps_its_history(team):
    _, a, b = team
    pa = Pc(a)
    old, new = *ids(pa.send(("U", "저장은 JSON 으로 하자. 이유는 읽기 쉬워서"))), *ids(pa.send(SQLITE))
    a.post("/r/do", do="share", pick=f"d{old}")
    assert "먼저 공유" in a.post("/pairs", a=old, b=new, do="replaces").text                   # 남에게 안 보이는 것으로 바꿀 수 없다
    a.post("/r/do", do="share", pick=f"d{new}")
    assert b.post("/pairs", a=old, b=new, do="replaces").status_code == 303
    assert [x["id"] for x in b.call("decision_search", query="저장")["items"]] == [f"D-{new}"]
    was = next(x for x in b.call("decision_search", query="저장", include_changed=True)["items"] if x["id"] == f"D-{old}")
    assert was["state"] == "바뀜" and was["replaced_by"] == f"D-{new}" and was["why"].endswith("읽기 쉬워서")
    assert b.call("decision_read", id=f"D-{new}")["before"][0]["id"] == f"D-{old}" and "바뀌기 전의 결정" in b.web.get(f"/d/{new}").text
    seq = re.findall(r"/changes/(\d+)/undo", b.web.get("/changes").text)[0]
    assert b.post(f"/changes/{seq}/undo").status_code == 303 and b.call("decision_search", query="저장")["total"] == 2


def test_missing_reason_is_filled_only_by_the_person(team):
    _, a, b = team
    did, = ids(Pc(a).send(("U", "로그는 파일로 하자")))
    assert a.call("decision_read", id=f"D-{did}")["why"] == "[이유 미확인]"
    a.post("/r/do", do="share", pick=f"d{did}")
    assert b.post(f"/d/{did}/do", do="why", why="FAKE 남이 지어낸 이유").status_code == 409
    assert a.post(f"/d/{did}/do", do="why", why="서버가 하나라서").status_code == 303
    assert b.call("decision_read", id=f"D-{did}")["why"] == "[말한 것] 서버가 하나라서" and "내용과 이유의 이력" in b.web.get(f"/d/{did}").text


def test_search_by_project_field_and_file(team):
    _, a, _ = team
    pa, other = Pc(a), Pc(a, "b" * 64, "FAKE 다른 과제")
    pa.send(SQLITE)
    other.send(("U", "화면은 HTML 로 하자"), files=["web/a.html"])
    space = re.search(r'<b>FAKE 과제</b>.*?name="project" value="(\d+)"', a.web.get("/r").text, re.S)[1]
    a.post("/r/do", do="field", project=space, field="품질")
    n = lambda **k: [x["topic"] for x in a.call("decision_search", **k)["items"]]  # noqa: E731
    assert n(field="품질") == n(project="fake과제") == n(file="src/store.py") == n(file="store.py") == n(file="src") == n(query="설치할 것이") == ["저장은"]
    assert n(file="web/a.html") == ["화면은"] and n(file="none.py") == [] and len(n()) == 2


def test_two_machines_same_repo_and_same_name_different_repo(team):
    _, a, b = team
    go = lambda p, **k: httpx.post(p.server.url + "/api/project", json=k, headers={"Authorization": f"Bearer {p.token}"}).json()  # noqa: E731
    assert go(a, key=KEY, name="FAKE 과제")["same_name"] is False
    assert go(b, key=KEY, name="내가 부르는 이름") == {"id": "P-1", "name": "FAKE 과제", "same_name": False, "summary": True, "auto": True}
    assert go(b, key="c" * 64, name="fake 과제")["same_name"] is True                         # 짐작하지 않는다
    assert go(b, key="c" * 64, name="fake 과제", join=True) == {"id": "P-1", "name": "FAKE 과제", "same_name": False, "summary": True, "auto": True}


# ---- 대화가 남지 않는가
def nowhere(server, *words):
    raw = server.stored()
    for w in words:
        assert w.encode() not in raw and w.encode("utf-16-le") not in raw, w


def test_conversation_is_never_written(team, fake):
    server, a, _ = team
    pa = Pc(a)
    lines = [("U", f"저장은 SQLite 로 하자. 이유는 설치할 것이 없어서. {CANARY}"), ("A", f"{CANARY} 네 비밀번호: hunter22 로 붙습니다"), ("E", "고침: src/store.py")]
    pa.send(*lines)
    assert CANARY in fake.seen[-1]["input"] and "hunter22" not in fake.seen[-1]["input"]      # Azure 로도 가린 글만
    pa.send(*lines, status=200, said=[{"topic": "직접", "what": "FAKE 직접 정함", "why": ""}])
    fake.reply = lambda t: (400, {"error": {"code": "content_filter", "message": t}})           # 오류에 보낸 글이 되돌아와도
    r = pa.send(*lines, status=503)
    assert r["later"] and "content_filter" in r["error"] and CANARY not in str(r)
    for bad in ("깨진 {" + CANARY, {"goal": CANARY}, {**auto(""), "decisions": [CANARY]}, (200, {"status": "incomplete", "output": []}), (302, {})):
        fake.reply = lambda t, bad=bad: bad
        assert pa.send(*lines, status=503)["later"]
    big = pa.body(*lines)
    big["lines"][0]["who"] = "X"
    assert CANARY not in pa.req("POST", "/api/sessions", json=big).text
    server.cmd("backup", str(server.folder / "data" / "copy.sqlite"))
    # 도중에 서버를 강제로 꺼도
    hold = threading.Event()
    fake.reply = lambda t: hold.wait(20) and auto(t)
    t = threading.Thread(target=lambda: pytest.raises(httpx.TransportError, pa.send, *lines))
    t.start()
    time.sleep(1)
    server.stop(hard=True)
    hold.set()
    t.join()
    nowhere(server, CANARY, "hunter22")
    assert "FAKE 직접 정함".encode() in server.stored()                                         # 찾는 방법이 맞는지


def test_resent_part_is_not_summarized_twice_and_continues(team, fake):
    _, a, _ = team
    pa = Pc(a)
    first = pa.send(SQLITE, session="f" * 16)
    n = len(fake.seen)
    again = pa.send(SQLITE, ("U", "더 있음"), session="f" * 16)
    assert again["again"] and again["record"] == first["record"] and again["upto"] == 10 and len(fake.seen) == n
    assert ids(pa.send(("U", "로그는 파일로 하자"), session="f" * 16, after=10)) and a.call("decision_search")["total"] == 2


def test_said_directly_needs_no_ai(team, fake):
    _, a, _ = team
    did, = ids(Pc(a).send(said=[{"topic": "저장 형식", "what": "JSON", "why": "사람이 읽기 쉬워서", "k": 3}]))
    got = a.call("decision_read", id=f"D-{did}")
    assert not fake.seen and got["decision"] == "[말한 것] JSON" and got["why"] == "[말한 것] 사람이 읽기 쉬워서" and got["evidence"].endswith("3번째 요청")


def test_discard_wipes_the_text(team):
    server, a, _ = team
    got = Pc(a).send(("U", "저장은 FAKE지울글자 로 하자"))
    assert "FAKE지울글자".encode() in server.stored()
    assert a.post("/r/do", do="discard", pick=[f"d{ids(got)[0]}", f"r{got['record']}"]).status_code == 303
    server.stop()
    nowhere(server, "FAKE지울글자")
    server.start()
    assert a.call("decision_search")["total"] == 0


def test_http_is_only_for_one_person(tmp_path, fake):
    """다른 컴퓨터에서 붙는 HTTP 주소면, 두 번째 사람이 생기는 순간 세션을 받지 않는다."""
    s = Server(tmp_path, **fake.env, TK_FAKE_AZURE=str(fake.port))
    s.env["TK_BASE_URL"] = f"http://fake-server.test:{s.port}"
    s.start()
    try:
        s.url, real = "http://fake-server.test:1", s.url                                    # 초대 링크는 그 주소로 나온다
        link = re.search(r"/join/\S+", s.cmd("add", "FAKE-가"))[0]
        s.url = real
        httpx.post(real + link, data={"password": PW, "again": PW})
        a = Person(s, "FAKE-가")
        assert ids(Pc(a).send(SQLITE)) and "혼자 시험할 때만" in a.web.get("/r").text
        s.cmd("add", "FAKE-나")
        assert "HTTPS" in Pc(a).send(SQLITE, status=503)["error"] and "HTTPS" in a.web.get("/").text and len(fake.seen) == 1
    finally:
        s.stop()


@pytest.mark.parametrize("url,host,ok", [("https://x.openai.azure.com", "", True), ("https://x.openai.azure.com/openai/v1/", "", True), ("https://api.openai.com/v1", "", False), ("http://x.openai.azure.com", "", False),
                                         ("https://gw.example.com", "gw.example.com", True), ("https://gw.example.com", "", False), ("https://x.openai.azure.com.example.com", "", False)])
def test_only_azure(monkeypatch, url, host, ok):
    from team_knowledge import azure
    for k, v in {"AZURE_OPENAI_ENDPOINT": url, "AZURE_OPENAI_API_KEY": "x", "AZURE_OPENAI_DEPLOYMENT_SUMMARY": "x", "AZURE_OPENAI_HOST": host}.items():
        monkeypatch.setenv(k, v)
    assert (azure.problem() == "") is ok


def test_without_azure_everything_else_works(server, two):
    a, _ = two
    server.stop()
    server.env["TK_AI_SUMMARY"] = "1"                          # 켜 두었는데 Azure 설정이 없는 서버
    server.start()
    Pc(a)
    a.post("/p/1/do", do="summary_on")
    assert "요약하지 않습니다" in a.web.get("/").text and Pc(a).send(SQLITE, status=503)["later"] and a.know("FAKE 글")["changed"]
    assert httpx.post(server.url + "/api/sessions", json={}).status_code == 401


def test_https(tmp_path, fake):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", key, "-out", cert], check=True, capture_output=True)
    s = Server(tmp_path, **fake.env, TK_FAKE_AZURE=str(fake.port), TK_TLS_CERT=str(cert), TK_TLS_KEY=str(key))
    assert "https://" in s.cmd("serve", ok=False)
    s.env["TK_BASE_URL"] = f"https://localhost:{s.port}"
    s.p = subprocess.Popen([__import__("sys").executable, "-m", "team_knowledge", "serve"], env=s.env, cwd=ROOT, stdout=s.log.open("ab"), stderr=subprocess.STDOUT)
    try:
        import ssl
        for _ in range(100):
            try:
                assert httpx.get(f"https://localhost:{s.port}/healthz", verify=ssl.create_default_context(cafile=str(cert))).text == "ok"
                break
            except httpx.TransportError:
                time.sleep(0.05)
        else:
            raise AssertionError(s.log.read_text())
        s.cmd("health")
    finally:
        s.stop()
    s.cmd("health", ok=False)


def test_scrub_reaches_decisions(team):
    server, a, _ = team
    Pc(a).send(("U", "저장은 FAKE김가짜 로 하자"))
    server.cmd("scrub", stdin="FAKE김가짜\n")
    nowhere(server, "FAKE김가짜")


def test_many_decisions_stay_quick(tmp_path):
    from team_knowledge import decisions as d
    from team_knowledge.store import Actor, Store, stamp
    s = Store(tmp_path / "d")
    with s.write() as db:
        db.execute("INSERT INTO members(name,name_key,created) VALUES('가','가','x')")
    who = Actor(1, "web")
    d.register(s, who, KEY, "FAKE")
    got = {"goal": "", "done": [], "failed": [], "remaining": [], "dropped": 0, "decisions": [
        {**decision(topic=f"주제{i % 400} {chr(0xAC00 + i)}", what=f"무엇 {i} 로 한다"), "what_by": "said", "why_by": "none", "files": [f"src/f{i % 50}.py"], "t": stamp(), "k": 1} for i in range(1500)]}
    d.collect(s, who, {"project": KEY, "session": "a" * 16, "after": 0, "upto": 1, "tool": "x", "started": stamp(), "ended": stamp(), "cut": 0, "partial": 0}, got)
    for f in (lambda: d.search(s, who, "주제3 무엇"), lambda: d.candidates(s, who), lambda: d.page(s, who, 7), lambda: d.cached(s, who, KEY)):
        t = time.monotonic()
        f()
        assert time.monotonic() - t < 5


def test_reasons_reach_the_record(team, fake):
    """받은 답이 저장되고 사람과 에이전트에게 보일 때까지. 말한 이유는 그 결정에, AI 가 댄 이유는 AI 추정으로."""
    _, a, _ = team
    say, why = "저장은 json으로 하자", "사람이 열어 보기 쉬워서"
    fake.reply = lambda _: {**auto(""), "decisions": [decision(topic="저장", what=say, lines=[1], said_quote=say), decision(topic="까닭", what=why, lines=[1], said_quote=why)]}
    did, = ids(Pc(a).send(("U", f"{say}.이유는 {why}")))
    got = a.call("decision_read", id=f"D-{did}")
    assert why in str(got) and "이유 미확인" not in str(got) and why in a.web.get(f"/d/{did}").text
    fake.reply = auto
    did, = ids(Pc(a, "b" * 64, "FAKE 다른 과제").send(("A", "화면은 HTML 로 할까요? 이유는 틀이 필요 없어서"), ("U", "응")))
    row, = [x for x in a.call("decision_search", query="HTML")["items"]]
    assert row["decision"].startswith("[동의함]") and row["why"] == "[AI 추정] 틀이 필요 없어서"
