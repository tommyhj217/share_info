"""요점으로 저절로 써지는 프로젝트 위키. 가짜 Azure 로. 모두 FAKE."""
import json

import pytest
from conftest import KEY, Server, at, thing, until
from fake_azure import points, write


def wiki(p, pid=1):
    return p.page(f"/p/{pid}")


def written(p, *words, pid=1):
    return until(lambda: (t := wiki(p, pid)) and "AI 가 요점으로 썼습니다" in t and "곧 다시 씁니다" not in t and all(w in t for w in words) and t)


@pytest.fixture
def one(smart):
    p = smart.person("FAKE-가")
    p.pid = p.turn_on()
    return p


@pytest.fixture
def both(smart, one):
    b = smart.person("FAKE-나")
    one.do(f"/p/{one.pid}/set", "add", person=2)
    return one, b


def test_the_wiki_writes_itself(one, azure):
    one.send(thing(text="FAKE 단위 = mm", why="FAKE 도면이 mm 라서", said=True), thing("failed", "FAKE 반올림은 안 됨"), thing("fact", "FAKE 시험은 pytest"), thing("next", "FAKE 음수 처리"), thing("done", "FAKE 변환 함수"), files=["src/secret_path.py"], title="FAKE 제목")
    t = written(one, "까닭은 FAKE 도면이 mm 라서 이다.", "FAKE 반올림은 안 됨.", "FAKE 시험은 pytest.", "FAKE 음수 처리.", "FAKE 개요")
    assert "아직 글에 들지 않은" not in t and 'class="ref" href="/i/1"' in t and t.count("확인 전</span>") == 3
    sent = json.dumps(azure.seen[0], ensure_ascii=False)
    assert "FAKE 단위 = mm" in sent and "사람이 말함" in sent and not [w for w in ("secret_path", "FAKE-가", "FAKE 제목", KEY) if w in sent]
    assert one.api("brief", project=KEY)["overview"][0].startswith("FAKE 개요") and len(azure.seen) == 1


def test_nothing_new_nothing_asked(one, azure, smart):
    one.send(thing())
    written(one)
    one.send(thing())
    one.do(f"/p/{one.pid}/set", "look")
    smart.stop()
    smart.start()
    written(one)
    assert len(azure.seen) == 1


def test_fixing_a_point_fixes_the_wiki(one, azure):
    one.send(thing(text="FAKE 틀린 방식"), thing(text="FAKE 맞는 방식"))
    written(one, "FAKE 틀린 방식.")
    hold = azure.reply = lambda text: (500, {})                    # 다시 쓰기 전에도 틀린 말은 바로 사라진다
    one.do(f"/i/{one.item('FAKE 틀린 방식')}/do", "edit", text="FAKE 고친 방식", why="")
    t = wiki(one)
    assert "틀린 방식" not in t and "FAKE 고친 방식" in t and "FAKE 맞는 방식" in t and "AI 가 요점으로 썼습니다" not in t
    assert hold and "FAKE 틀린 방식".encode() not in b"".join(json.dumps(x).encode() for x in azure.seen[1:])


def test_marking_wrong_and_ending(one, azure):
    one.send(thing(text="FAKE 하나"), thing(text="FAKE 둘"), thing("next", "FAKE 할 일"))
    written(one, "FAKE 하나.", "FAKE 할 일.")
    one.do(f"/i/{one.item('FAKE 하나')}/do", "no")
    one.do(f"/i/{one.item('FAKE 할 일')}/do", "end")
    assert "FAKE 하나" not in wiki(one).split("최근 이력")[0] and "FAKE 할 일" not in wiki(one).split("최근 이력")[0]
    assert "FAKE 하나" not in written(one, "FAKE 둘.").split("최근 이력")[0]


def test_changed_decisions_say_what_it_was_before(one, azure):
    one.send(thing(text="FAKE 단위 = mm", said=True, at=at(hours=2)))
    written(one)
    one.send(thing(text="FAKE 단위 = inch", said=True, at=at(minutes=1)), n=2)
    t = written(one, "FAKE 단위 = inch.")
    assert "FAKE 단위 = mm." not in t and "  전에는 [I-1]" in azure.seen[-1]["input"]


def test_my_private_points_never_reach_a_colleague(both, azure):
    a, b = both
    sid = a.send(thing(text="FAKE 나눌 방식"), thing(text="FAKE 혼자만의 방식"))
    a.do(f"/i/{a.item('FAKE 나눌 방식')}/do", "open")
    written(a, "FAKE 혼자만의 방식."), written(b, "FAKE 나눌 방식.")
    assert "혼자만의" not in wiki(b) + b.raw("brief", project=KEY).text
    assert any("혼자만의" not in x["input"] for x in azure.seen)
    a.do(f"/s/{sid}/do", "open")
    written(b, "FAKE 혼자만의 방식.")
    azure.reply = lambda text: (500, {})
    a.do(f"/s/{sid}/do", "close")                                 # 거두면 다시 쓰기 전에도 바로 안 보인다
    assert "방식" not in wiki(b) + b.raw("brief", project=KEY).text and "FAKE 나눌 방식" in wiki(a)


def test_same_points_are_written_once(both, azure):
    a, b = both
    a.do("/p/1/set", "auto", on=1)
    a.send(thing(text="FAKE 함께 보는 것"))
    written(a, "FAKE 함께 보는 것."), written(b, "FAKE 함께 보는 것.")
    assert len(azure.seen) == 1


def test_leaving_removes_the_written_text(both, smart):
    a, b = both
    a.do("/p/1/set", "auto", on=1)
    a.send(thing(text="FAKE 함께 보는 것"))
    written(b)
    a.do("/p/1/set", "remove", person=2)
    b.page("/p/1", 404)
    a.do("/i/1/do", "delete")
    smart.stop()
    smart.cmd("backup", str(smart.folder / "x.sqlite"))
    assert "FAKE 함께 보는 것".encode() not in (smart.folder / "x.sqlite").read_bytes()


@pytest.mark.parametrize("line", [{"text": "FAKE 지어낸 말", "refs": []}, {"text": "FAKE 지어낸 말", "refs": ["I-99"]}, {"text": "FAKE 지어낸 말 37개", "refs": ["I-1"]}, {"text": "FAKE 지어낸 말" * 200, "refs": ["I-1"]}])
def test_lines_without_ground_are_dropped(one, azure, line):
    azure.reply = lambda text: {**write(text), "decisions": [{"title": "", "lines": [line]}]}
    one.send(thing(text="FAKE 진짜 방식"), thing("fact", "FAKE 사실"))
    t = written(one, "FAKE 사실.")
    i = t.find("지어낸 말")
    assert i < 0, t[i - 200:i + 50]
    assert "FAKE 진짜 방식" in t.split('id="decisions"')[1].split("</section>")[0]          # 버린 자리에는 요점이 그대로


def test_secrets_and_markup_in_the_answer(one, azure):
    azure.reply = lambda text: {**write(text), "rules": [{"title": "<b>FAKE</b>", "lines": [{"text": "FAKE <script>x</script> [I-1] 비밀번호: hunter2hunter2", "refs": ["I-1"]}]}]}
    one.send(thing(text="FAKE 2 방식 2"))
    t = written(one)
    assert "<script" not in t and "<b>" not in t.replace("<b>0", "") and "hunter2" not in t


@pytest.mark.parametrize("reply,says", [((500, {}), "HTTP 500"), ((429, {}), "HTTP 429"), ((400, {"error": {"code": "content_filter", "message": "FAKE-SECRET"}}), "content_filter"), ("not json", "정한 모양이 아닙니다"), ({"decisions": 3}, "")])
def test_when_azure_does_not_answer_the_points_are_still_there(one, azure, smart, reply, says):
    azure.reply = lambda text: reply
    one.send(thing(text="FAKE 남는 방식"))
    until(lambda: azure.seen)
    t = until(lambda: (t := wiki(one)) and says in t and t)
    assert "요점을 그대로 보여 줍니다" in t and "FAKE 남는 방식" in t and "FAKE-SECRET" not in t and b"FAKE-SECRET" not in smart.stored()
    assert len(azure.seen) < 3                                    # 곧바로 되풀이해 부르지 않는다


def test_daily_limit(tmp_path, azure):
    s = Server(tmp_path, **azure.env, TK_AI_DAILY_TOKENS="1,000")
    s.start()
    try:
        p = s.person("FAKE-가")
        p.turn_on()
        p.send(thing(text="FAKE 하나"))
        written(p)
        p.send(thing(text="FAKE 둘"), n=2)
        t = until(lambda: (t := wiki(p)) and "하루 한도" in t and t)
        assert len(azure.seen) == 1 and "FAKE 하나." in t and "FAKE 둘" in t and "아직 글에 들지 않은" in t      # 쓴 글은 두고 새것은 아래에
        assert "1,300" in s.cmd("usage")
    finally:
        s.stop()


def test_waits_until_the_session_is_quiet(tmp_path, azure):
    s = Server(tmp_path, **{**azure.env, "TK_WIKI_QUIET": "3600"})
    s.start()
    try:
        p = s.person("FAKE-가")
        p.turn_on()
        p.send(thing(text="FAKE 하나"))
        import time
        time.sleep(3)
        assert not azure.seen and "곧 써집니다" in wiki(p)
    finally:
        s.stop()


def test_old_api_and_the_check_command(tmp_path, azure):
    s = Server(tmp_path, **azure.env, AZURE_OPENAI_API_VERSION="2099-01-01")
    out = s.cmd("wiki")
    assert "요점 6개 가운데 5개" in out and "빠짐: I-5" in out and "chat/completions" in azure.paths[0] and "1,300" in out
    s.env["AZURE_OPENAI_API_KEY"] = "틀림".encode().hex()
    assert "HTTP 401" in s.cmd("wiki", ok=False)
    for bad in ("http://evil.example", "https://evil.example", "ftp://x.openai.azure.com"):
        s.env["AZURE_OPENAI_ENDPOINT"] = bad
        assert "부르지 않습니다" in s.cmd("wiki", ok=False)
    assert len(azure.seen) == 2 and points(azure.seen[0]["messages"][1]["content"])


def test_every_line_says_who_left_it(both, azure):
    a, b = both
    a.do(f"/i/{(a.send(thing(text='FAKE 가의 방식')), a.item('FAKE 가의 방식'))[1]}/do", "open")
    b.send(thing(text="FAKE 나의 방식"), n=2)
    t = written(b, "FAKE 가의 방식.", "FAKE 나의 방식.")
    for who in ("가", "나"):
        line = next(x for x in t.split("<li>") if x.startswith(f"FAKE {who}의 방식."))
        assert f">FAKE-{who}</span>" in line
    assert "FAKE-" not in json.dumps(azure.seen, ensure_ascii=False)    # 이름은 화면에서 붙이고 Azure 로는 보내지 않는다
