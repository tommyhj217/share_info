"""대화를 보내는 AI 요약은 처음에 꺼져 있고, 서버와 프로젝트에서 둘 다 켜야 한다. 이름과 글은 모두 FAKE."""
import pytest
from conftest import Server
from test_decisions import SQLITE, Pc


def test_off_by_default_even_with_azure(tmp_path, fake):
    s = Server(tmp_path, **{**fake.env, "TK_AI_SUMMARY": ""}, TK_FAKE_AZURE=str(fake.port))
    s.start()
    try:
        a = s.person("FAKE-가")
        pa = Pc(a)
        hello = pa.req("GET", "/api/hello").json()
        assert hello["summary"] is False and hello["problem"] == "" and "꺼져 있습니다" in s.log.read_text() and "요약" not in a.web.get("/").text
        for path, body in (("/api/sessions", pa.body(SQLITE)), ("/api/digest", {"project": pa.key, "tool": "fake", "session": "s", "lines": []})):
            r = pa.req("POST", path, json=body)
            assert r.status_code in (400, 409) and (r.status_code == 400 or r.json()["off"] is True), r.text
        assert not fake.seen and "FAKE" not in a.web.get("/r").text.split("<main")[1].split("프로젝트")[0]
        assert a.post("/p/1/do", do="summary_on").status_code == 303                     # 프로젝트에서만 켜도 서버가 꺼져 있으면 안 받는다
        assert pa.req("POST", "/api/sessions", json=pa.body(SQLITE)).status_code == 409 and not fake.seen
    finally:
        s.stop()


@pytest.mark.together
def test_a_manager_turns_it_on_for_one_project(tmp_path, fake):
    s = Server(tmp_path, together=True, talk=False, **fake.env, TK_FAKE_AZURE=str(fake.port))
    s.start()
    try:
        a, b = s.person("FAKE-가"), s.person("FAKE-나")
        pa = Pc(a)
        r = pa.req("POST", "/api/sessions", json=pa.body(SQLITE))
        assert r.status_code == 409 and r.json()["off"] and "프로젝트" in r.json()["error"] and not fake.seen
        assert b.post("/p/1/do", do="summary_on").status_code == 409                     # 구성원이라도 관리하는 사람이 아니면 못 켠다
        assert a.post("/p/1/do", do="summary_on").status_code == 303 and "대화 요약 켬" in b.web.get("/p/1/set").text
        assert pa.req("POST", "/api/sessions", json=pa.body(SQLITE)).status_code == 200 and fake.seen
        a.post("/p/1/do", do="summary_off")
        n = len(fake.seen)
        assert pa.req("POST", "/api/sessions", json=pa.body(SQLITE)).status_code == 409 and len(fake.seen) == n
    finally:
        s.stop()
