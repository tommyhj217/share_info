"""AI 사용량 장부와 하루 한도. 모두 FAKE."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import Server
from fake_azure import auto
from test_decisions import CANARY, SQLITE, Pc

from team_knowledge import azure, members, summarize, usage
from team_knowledge.store import Actor, Store, stamp


def calls(server):
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute("SELECT * FROM ai_calls ORDER BY id")]


@pytest.mark.together
def test_every_call_is_counted_and_words_are_not_kept(team, fake):
    server, a, b = team
    pa, pb = Pc(a), Pc(b)
    pa.send(SQLITE)
    pb.send(("U", f"{CANARY} 로 하자"))
    assert pa.req("POST", "/api/digest", json={"lines": [{"who": "N", "text": "FAKE 기록"}]}).status_code == 200
    got = calls(server)
    assert [(r["member"], r["kind"], r["outcome"], r["input"], r["cached"], r["output"], r["reasoning"], r["guessed"]) for r in got] == [
        (1, "session", "ok", 1000, 200, 300, 100, 0), (2, "session", "ok", 1000, 200, 300, 100, 0), (1, "digest", "ok", 1000, 200, 300, 100, 0)]
    assert CANARY not in str(got) and "FAKE-azure-key" not in str(got)
    page = a.web.get("/usage").text
    assert "<b>3,900</b> 토큰 / 하루 한도 3,000,000" in page and "그중 내 것 2,600" in page and "FAKE-나" not in page and "$" not in page
    assert "오늘 쓴 AI</a> 3,900 토큰 / 하루 한도 3,000,000" in a.web.get("/today").text
    assert "호출 3번" in server.cmd("usage") and "하루 한도 3,000,000" in server.cmd("usage")
    pa.send(("U", "표시 없이 적은 것"), said=[{"topic": "가", "what": "나", "why": ""}], lines=[])      # 직접 적은 결정만 있으면 AI 를 부르지 않는다
    assert len(calls(server)) == 3
    db = sqlite3.connect(server.folder / "data" / "team.sqlite")
    for sql in ("UPDATE ai_calls SET input=0", "DELETE FROM ai_calls"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)


@pytest.mark.parametrize("reply,outcome,guessed,stuck", [
    ((400, {"error": {"code": "content_filter"}}), "refused", 0, True),
    ((400, {"error": {"code": "context_length_exceeded"}}), "refused", 0, True),
    ((400, {"error": {"code": "unsupported_parameter"}}), "refused", 0, False),
    ((429, {"error": {"code": "rate_limit_exceeded"}}), "refused", 0, False),
    ((401, {"error": {"code": "invalid_api_key"}}), "refused", 0, False),
    ((200, {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "usage": {"input_tokens": 50, "output_tokens": 25000}, "output": []}), "cut", 0, True),
    ((200, {"status": "failed", "output": []}), "cut", 1, False),
    ("모양이 아닌 글", "odd", 0, True),
    ((200, []), "odd", 1, True),
    ((200, {"status": "completed", "usage": {"input_tokens": 7, "output_tokens": 3}, "output": ["x"]}), "odd", 0, True),
    ((504, {"error": {"code": "GatewayTimeout"}}), "lost", 1, False),
    ((500, {}), "lost", 1, False),
])
def test_failed_calls_are_counted_too(team, fake, reply, outcome, guessed, stuck):
    server, a, _ = team
    fake.reply = lambda t: reply
    r = Pc(a).send(SQLITE, status=503)
    assert r["later"] is True and r.get("stuck", False) is stuck and "until" not in r
    row, = calls(server)
    assert (row["outcome"], row["guessed"]) == (outcome, guessed)
    assert (row["input"] + row["output"] == 0) is (outcome == "refused") and (outcome != "cut" or guessed or row["output"] == 25000)
    assert "요약하지 못한 호출 1번" in a.web.get("/usage").text and ("어림한 호출 1번" in a.web.get("/usage").text) is bool(guessed)


def test_lost_answer_is_guessed_and_unreachable_is_not(tmp_path, monkeypatch, fake):
    s = Store(tmp_path / "d")
    members.add(s, "FAKE")
    for k, v in fake.env.items():
        monkeypatch.setenv(k, v)
    m = usage.Meter(s, Actor(1, "mcp"), "session")
    lines = [summarize.Line("U", "FAKE" * 100, stamp(), 1)]
    monkeypatch.setattr(azure, "WAIT", 0.2)
    import time
    monkeypatch.setattr(azure, "PER_SEC", 5000)
    fake.reply = lambda t: time.sleep(0.6) or auto(t)
    with pytest.raises(azure.NotNow, match="연결하지 못했습니다") as e:
        summarize.session(m, lines, [])
    assert not e.value.stuck
    with s.read() as db:
        r = db.execute("SELECT * FROM ai_calls").fetchone()
    assert r["outcome"] == "lost" and r["input"] > 200 and r["output"] >= 1000            # 기다린 만큼 만들었다고 친다
    before = usage.today(s)
    fake.close()
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "http://127.0.0.1:9")
    with pytest.raises(azure.NotNow):
        summarize.session(m, lines, [])
    assert usage.today(s) == before


def test_no_call_after_the_limit_until_midnight(tmp_path, fake):
    s = Server(tmp_path, **fake.env, TK_FAKE_AZURE=str(fake.port), TK_AI_DAILY_TOKENS="2,000", TK_AI_PRICE_IN="2", TK_AI_PRICE_CACHED="0.2", TK_AI_PRICE_OUT="10")
    s.start()
    try:
        a = s.person("FAKE-가")
        pa = Pc(a)
        body = [pa.body(SQLITE) for _ in range(3)]
        for b in body[:2]:                                                                # 1,300 은 아직 아래라 하나 더 하고, 2,600 에서 멈춘다
            assert pa.req("POST", "/api/sessions", json=b).status_code == 200
        r = pa.req("POST", "/api/sessions", json=body[2])
        d = r.json()
        assert r.status_code == 503 and "2,600 / 2,000" in d["error"] and "stuck" not in d and len(fake.seen) == 2 == len(calls(s))
        until = datetime.fromisoformat(d["until"])
        assert until > datetime.now(UTC) and until - datetime.now(UTC) <= timedelta(days=1) and until.astimezone(UTC).hour == 15       # 한국 시각 자정
        assert pa.req("POST", "/api/sessions", json=body[0]).json()["again"] is True      # 이미 저장한 것은 한도와 상관없이 답한다
        assert "하루 한도" in pa.req("GET", "/api/hello").json()["problem"] and "하루 한도에 닿아" in a.web.get("/").text and "한도에 닿아" in a.web.get("/usage").text
        assert "약 $0.01" in a.web.get("/usage").text and "$0.01" in s.cmd("usage")       # (1600*2 + 400*0.2 + 600*10) / 백만
        assert a.know("FAKE 한도와 상관없는 글")["changed"]
        s.stop()
        db = sqlite3.connect(tmp_path / "data" / "team.sqlite")                           # 어제 쓴 것으로 만든다
        db.executescript("DROP TRIGGER ai_calls_keep; UPDATE ai_calls SET at=strftime('%Y-%m-%dT%H:%M:%S+00:00', at, '-1 day');")
        db.close()
        s.start()
        assert pa.req("POST", "/api/sessions", json=body[2]).status_code == 200 and a.web.get("/usage").text.count("호출") == 2
        s.stop()
        s.env["TK_AI_DAILY_TOKENS"] = "0"
        s.start()
        assert "한도 없음" in a.web.get("/usage").text and "꺼져 있습니다" in s.log.read_text()
        for b in [pa.body(SQLITE) for _ in range(3)]:
            assert pa.req("POST", "/api/sessions", json=b).status_code == 200
    finally:
        s.stop()


@pytest.mark.parametrize("key,value", [("TK_AI_DAILY_TOKENS", "많이"), ("TK_AI_DAILY_TOKENS", "-1"), ("TK_AI_DAILY_TOKENS", "1.5"), ("TK_AI_PRICE_IN", "nan"), ("TK_AI_PRICE_OUT", "inf"), ("TK_AI_PRICE_OUT", "3")])
def test_bad_settings_stop_the_start(tmp_path, key, value):
    s = Server(tmp_path, **{key: value})
    assert key in s.cmd("people", ok=False)


def test_answer_cut_in_the_middle_is_counted(tmp_path, monkeypatch, fake):
    """받다가 끊긴 답도 장부에 남는다."""
    import http.client
    s = Store(tmp_path / "d")
    members.add(s, "FAKE")
    for k, v in fake.env.items():
        monkeypatch.setenv(k, v)

    def broken(self, n=None):
        raise http.client.IncompleteRead(b"x")
    monkeypatch.setattr(http.client.HTTPResponse, "read", broken)
    with pytest.raises(azure.NotNow, match="IncompleteRead"):
        summarize.session(usage.Meter(s, Actor(1, "mcp"), "session"), [summarize.Line("U", "FAKE", stamp(), 1)], [])
    monkeypatch.undo()
    assert usage.days(s)[0]["guessed"] == 1 and usage.total(s).startswith("호출 1번")
