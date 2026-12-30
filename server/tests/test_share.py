"""누가 무엇을 볼 수 있나. 공개하기, 거두기, 지우기, 구성원. 모두 FAKE."""
import re

import httpx
import pytest
from conftest import KEY, at, pack, thing


def everywhere(p, pid):
    """그 사람이 볼 수 있는 모든 자리."""
    return "".join([p.page("/"), *(p.web.get(f"/p/{pid}{q}").text for q in ("", "?show=log", "?show=all")), p.page("/find?q=FAKE"), p.raw("brief", project=KEY).text, p.raw("find", q="FAKE").text])


def test_nothing_is_seen_until_opened(two):
    a, b = two
    sid = a.send(thing(text="FAKE 정한 것"), thing("failed", "FAKE 안 된 것"), title="FAKE 제목")
    iid = a.item("FAKE 정한 것")
    assert "정한 것 " not in b.raw("brief", project=KEY).text and not [w for w in ("FAKE 정한 것", "FAKE 안 된 것", "FAKE 제목") if w in everywhere(b, a.pid)]
    for path in (f"/s/{sid}", f"/i/{iid}"):
        assert b.page(path, 404) == b.page(path.replace(str(sid), "999").replace(str(iid), "999"), 404)       # 없는 것과 똑같다
    a.do(f"/s/{sid}/do", "open")
    seen = everywhere(b, a.pid)
    assert all(w in seen for w in ("FAKE 정한 것", "FAKE 안 된 것", "FAKE 제목", "FAKE-가")) and "새로" in b.page(f"/p/{a.pid}")
    x = b.api("brief", project=KEY)["items"][0]
    assert x["mine"] is False and x["by"] == "FAKE-가" and "확인 전" in x["basis"]
    a.send(thing(text="FAKE 정한 것"), thing(text="FAKE 더해진 것"), title="FAKE 제목")
    assert "FAKE 더해진 것" in everywhere(b, a.pid)               # 공개한 세션에 더해지는 것은 함께
    a.do(f"/s/{sid}/do", "close")
    a.send(thing(text="FAKE 정한 것"), thing(text="FAKE 거둔 뒤"), title="FAKE 제목")
    assert not [w for w in ("FAKE 정한 것", "FAKE 거둔 뒤", "FAKE 제목") if w in everywhere(b, a.pid)]


def test_opening_one_thing_shows_only_that(two):
    a, b = two
    sid = a.send(thing(text="FAKE 나눌 것"), thing(text="FAKE 혼자 볼 것"), title="FAKE 비밀 제목", commits=[{"id": "abc1234", "title": "FAKE 비밀 커밋"}], files=["secret_name.py"])
    a.do(f"/i/{a.item('FAKE 나눌 것')}/do", "open")
    seen = everywhere(b, a.pid) + b.page(f"/i/{a.item('FAKE 나눌 것')}")
    assert "FAKE 나눌 것" in seen and not [w for w in ("혼자 볼 것", "비밀 제목", "비밀 커밋", "secret_name") if w in seen]
    b.page(f"/s/{sid}", 404)
    assert b.api("find", q="비밀 제목")["items"] == []


def test_only_the_owner_changes_their_things(two):
    a, b = two
    sid = a.send(thing(text="FAKE 가의 것"))
    a.do(f"/s/{sid}/do", "open")
    iid = a.item("FAKE 가의 것")
    for do in ("open", "team", "close", "delete", "ok", "no", "edit"):
        assert b.post(f"/i/{iid}/do", do=do, text="FAKE 바꿈").status_code == 404
        assert b.post(f"/s/{sid}/do", do=do).status_code == 404
    assert "FAKE 가의 것" in b.texts() and 'value="delete"' not in b.page(f"/i/{iid}")


def test_people_outside_cannot_tell_it_exists(server, me):
    c = server.person("FAKE-다")
    me.do(f"/s/{me.send(thing(text='FAKE 안쪽 것'))}/do", "open")
    assert c.page(f"/p/{me.pid}", 404) == c.page("/p/999", 404) and "FAKE 프로젝트" not in c.page("/")
    assert c.refused("brief", project=KEY) == c.refused("brief", project="1" * 64) == c.refused("session", **pack(thing()))
    got = c.api("project", project=KEY, name="FAKE 내 것")        # 같은 저장소를 켜면 제 프로젝트가 새로 생기고, 남의 것이 있다는 말은 없다
    assert got == {"id": got["id"], "name": "FAKE 내 것", "new": True} and got["id"] != me.pid and c.texts() == []
    me.do(f"/p/{me.pid}/set", "add", person=2)
    assert "FAKE 안쪽 것" in c.texts()                            # 나중에 더해 주면 함께 쓰는 쪽으로 이어진다


def test_removed_person_loses_everything_at_once(two):
    a, b = two
    a.do(f"/s/{a.send(thing(text='FAKE 가의 것'))}/do", "open")
    sid = b.send(thing(text="FAKE 나의 것"), n=2)
    b.do(f"/s/{sid}/do", "open")
    a.do(f"/p/{a.pid}/set", "remove", person=2)
    b.page(f"/p/{a.pid}", 404), b.page(f"/s/{sid}", 404)
    assert b.raw("brief", project=KEY).json()["none"] is True and "FAKE 나의 것" not in b.page("/find?q=FAKE") and b.post(f"/s/{sid}/do", do="close").status_code == 404
    assert b.refused("session", **pack(thing(), n=3)) and "FAKE 나의 것" in a.texts()


def test_only_the_manager_changes_members(two, server):
    a, b = two
    c = server.person("FAKE-다")
    for do in ("add", "remove", "give", "name", "erase"):
        assert b.post(f"/p/{a.pid}/set", do=do, person=3, name="FAKE").status_code == 409
        assert c.post(f"/p/{a.pid}/set", do=do, person=3, name="FAKE").status_code == 404
    assert a.post(f"/p/{a.pid}/set", do="remove", person=1).status_code == 409
    a.do(f"/p/{a.pid}/set", "give", person=2)
    b.do(f"/p/{a.pid}/set", "remove", person=1)
    a.page(f"/p/{a.pid}", 404)
    server.cmd("manage", "FAKE-가", f"P-{b.pid}")
    assert "관리" in a.page(f"/p/{a.pid}/set")


def test_auto_open_is_per_person_and_only_from_now(two):
    a, b = two
    a.send(thing(text="FAKE 켜기 전"))
    a.do(f"/p/{a.pid}/set", "auto", on=1)
    a.send(thing(text="FAKE 켠 뒤"), n=2)
    b.send(thing(text="FAKE 나의 것"), n=3)
    a.send(thing(text="FAKE 켜기 전"), thing(text="FAKE 켜기 전 세션에 더함"))
    assert set(b.texts()) == {"FAKE 켠 뒤", "FAKE 나의 것"} and "FAKE 나의 것" not in a.texts()


def test_deleted_things_do_not_come_back(two, server):
    a, b = two
    sid = a.send(thing(text="FAKE 지울것ABC"), thing(text="FAKE 둘 것"))
    a.do(f"/i/{a.item('FAKE 지울것ABC')}/do", "delete")
    a.send(thing(text="FAKE 지울것ABC"), thing(text="FAKE 둘 것"))
    assert a.texts() == ["FAKE 둘 것"]
    a.do(f"/s/{sid}/do", "delete")
    assert a.api("session", **pack(thing(text="FAKE 둘 것"))) == {"gone": True} and a.texts() == [] and "FAKE 세션 1" not in everywhere(a, a.pid)
    server.stop()
    server.cmd("backup", str(server.folder / "b.sqlite"))
    assert "지울것ABC".encode() not in (server.folder / "b.sqlite").read_bytes()


def test_marks_and_edits_survive_resending(two):
    a, b = two
    sid = a.send(thing(text="FAKE 틀린 것"), thing(text="FAKE 맞는 것"), thing(text="FAKE 고칠 것", why="FAKE 까닭"))
    a.do(f"/s/{sid}/do", "open")
    a.do(f"/i/{a.item('FAKE 틀린 것')}/do", "no")
    a.do(f"/i/{a.item('FAKE 맞는 것')}/do", "ok")
    iid = a.item("FAKE 고칠 것")
    a.do(f"/i/{iid}/do", "edit", text="FAKE 고친 것 비밀번호: hunter2hunter2", why="FAKE 까닭")
    a.send(thing(text="FAKE 틀린 것"), thing(text="FAKE 맞는 것"), thing(text="FAKE 고칠 것", why="FAKE 까닭"))
    a.send(thing(text="FAKE 틀린 것"), n=2)                      # 다른 세션에서 또 와도 틀린 것
    got = {x["text"]: x for x in b.api("brief", project=KEY)["items"]}
    assert len(got) == 2 and got["FAKE 맞는 것"]["basis"] == "사람이 맞다고 함" and not any("틀린" in x or "hunter2" in x or "고칠" in x for x in got)
    assert "FAKE 고칠 것" in a.page(f"/i/{iid}") and "FAKE 고칠 것" not in b.page(f"/i/{iid}")      # 고치기 전의 말은 본인만
    fixed = next(x for x in got.values() if "고친" in x["text"])
    assert fixed["basis"] == "사람이 말함" and fixed["why_by"] == "에이전트가 적음"


def test_the_same_words_opened_by_two_people_keep_both_names(two):
    a, b = two
    for p, n in ((a, 1), (b, 2)):
        p.do(f"/s/{p.send(thing(text='FAKE 같은 말'), n=n)}/do", "open")
    assert sorted(x["by"] for x in a.api("brief", project=KEY)["items"]) == ["FAKE-가", "FAKE-나"]


def test_new_marks_go_away(two):
    a, b = two
    a.do(f"/s/{a.send(thing())}/do", "open")
    assert "새로 공개 1" in b.page("/") and "badge-accent\">새로<" in b.page(f"/p/{a.pid}") + b.page(f"/p/{a.pid}?show=log")
    b.do(f"/p/{a.pid}/set", "look")
    assert "새로 공개" not in b.page("/") and "badge-accent\">새로<" not in b.page(f"/p/{a.pid}")


def test_erasing_a_project(two):
    a, b = two
    b.send(thing())
    assert a.post(f"/p/{a.pid}/set", do="erase", name="FAKE 프로젝트").status_code == 409
    mine = a.turn_on("2" * 64, "FAKE 혼자")
    a.send(thing(), key="2" * 64)
    assert a.post(f"/p/{mine}/set", do="erase", name="다른 이름").status_code == 409
    a.do(f"/p/{mine}/set", "erase", name="FAKE 혼자")
    a.page(f"/p/{mine}", 404)


# ---- 길마다의 문
def test_token_and_cookie_do_not_cross(server, me):
    r = httpx.get(server.url + "/", headers={"Authorization": f"Bearer {me.token}"})
    assert r.status_code == 303
    assert me.web.post("/api/brief", json={"project": KEY}).status_code == 401
    sid = me.send(thing())
    assert me.web.post(f"/s/{sid}/do", data={"do": "open"}).status_code == 403                       # 확인값 없이
    assert me.web.post(f"/s/{sid}/do", data={"do": "open", "csrf": me.csrf()}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert httpx.post(f"{server.url}/s/{sid}/do", data={"do": "open"}).status_code == 401
    for path in ("/api/open", "/api/share", "/api/members", "/mcp"):      # 에이전트의 토큰으로 공개하거나 구성원을 바꾸는 길은 없다
        assert httpx.post(server.url + path, json={}, headers={"Authorization": f"Bearer {me.token}"}).status_code == 404


def test_cut_tokens_and_people_stop_at_once(server, me):
    tid = re.search(r'name="revoke" value="(\d+)"', me.page("/me"))[1]
    assert me.post("/me", revoke=tid).status_code == 303 and me.raw("hello").status_code == 401
    fresh = me.new_token("FAKE 새것")
    assert me.raw("hello", token=fresh).json()["name"] == "FAKE-가"
    server.cmd("disable", "FAKE-가")
    assert me.raw("hello", token=fresh).status_code == 401 and me.web.get("/").status_code == 303


@pytest.mark.parametrize("path", ["//evil.example", "/\\evil.example", "https://evil.example", "/ok\r\nSet-Cookie: x=1"])
def test_going_back_stays_here(me, path):
    sid = me.send(thing())
    assert me.post(f"/s/{sid}/do", do="open", back=path).headers["location"] == "/"


def test_wrong_host_and_headers(server):
    assert httpx.get(server.url + "/", headers={"Host": "evil.example"}).status_code == 421
    h = httpx.get(server.url + "/login").headers
    assert "default-src 'none'" in h["content-security-policy"] and h["cache-control"] == "no-store" and "server" not in h


def test_text_is_shown_as_it_is(me):
    sid = me.send(thing(text="FAKE <script>alert(1)</script>"), title="<img src=x onerror=alert(1)>")
    for page in (me.page("/"), me.page(f"/p/{me.pid}"), me.page(f"/s/{sid}")):
        assert "<script" not in page and "<img" not in page


def test_guessing_passwords_is_slowed(server, me):
    codes = [httpx.post(server.url + "/login", data={"name": "FAKE-가", "password": f"틀림{i}"}).text for i in range(9)]
    assert "막았습니다" in codes[-1] and "맞지 않습니다" in codes[0]


def test_two_people_over_http_wait(tmp_path):
    """혼자 시험할 때만 HTTP. 둘이 되면 주고받지 않고, PC 는 두었다가 다시 보낸다."""
    from conftest import Server
    s = Server(tmp_path)
    s.env["TK_BASE_URL"] = "http://fake.example:8080"
    s.start()
    try:
        head = {"Host": "fake.example:8080"}
        for n in ("FAKE-가", "FAKE-나"):
            link = re.search(r"/join/\S+", s.cmd("add", n))[0]
            assert httpx.post(s.url + link, data={"password": "fake-Password-1", "again": "fake-Password-1"}, headers=head).status_code == 303
        web = httpx.Client(base_url=s.url, headers=head)
        web.post("/login", data={"name": "FAKE-가", "password": "fake-Password-1"})
        csrf = re.search(r'name="csrf" value="([^"]+)"', web.get("/me").text)[1]
        token = re.search(r"tkmcp_[\w\-]+", web.post("/me", data={"csrf": csrf, "label": "x", "days": 90}).text)[0]
        go = lambda path, body: httpx.post(s.url + path, json=body, headers={**head, "Authorization": f"Bearer {token}"}).json()  # noqa: E731
        go("/api/project", {"project": KEY, "name": "FAKE"})
        assert "HTTPS" in go("/api/session", pack(thing(at=at())))["later"] and "HTTPS" in go("/api/brief", {"project": KEY})["later"] and "HTTPS" in web.get("/").text
        s.cmd("disable", "FAKE-나")
        assert go("/api/session", pack(thing()))["new"] == 1
    finally:
        s.stop()


def test_opening_to_the_whole_team(two, server):
    """팀 전체로 고른 것만, 구성원이 아니어도 본다. 프로젝트 안쪽은 그대로 막힌다."""
    a, b = two
    c = server.person("FAKE-다")
    sid = a.send(thing(text="FAKE 팀에 나눌 것"), thing(text="FAKE 프로젝트만 볼 것"), thing(text="FAKE 혼자 볼 것"), title="FAKE 비밀 제목", files=["secret_name.py"])
    iid = a.item("FAKE 팀에 나눌 것")
    a.do(f"/i/{iid}/do", "team")
    a.do(f"/i/{a.item('FAKE 프로젝트만 볼 것')}/do", "open")
    seen = c.page("/team") + c.page("/find?q=FAKE") + c.page(f"/i/{iid}") + c.raw("find", q="FAKE").text
    assert "FAKE 팀에 나눌 것" in seen and "FAKE-가" in seen and not [w for w in ("프로젝트만 볼 것", "혼자 볼 것", "비밀 제목", "secret_name", f'href="/p/{a.pid}') if w in seen]
    c.page(f"/p/{a.pid}", 404), c.page(f"/s/{sid}", 404)
    assert c.post(f"/i/{iid}/do", do="close").status_code == 404 and c.refused("brief", project=KEY)
    c.turn_on("5" * 64, "FAKE 다의 것")
    got = c.api("brief", project="5" * 64)
    assert got["items"] == [] and [x["text"] for x in got["team"]] == ["FAKE 팀에 나눌 것"] and a.api("brief", project=KEY)["team"] == []
    a.do(f"/i/{iid}/do", "open")                                 # 프로젝트만으로 좁힌다
    assert "FAKE 팀에 나눌 것" not in c.page("/team") + c.page("/find?q=FAKE") and "FAKE 팀에 나눌 것" in b.texts()
    c.page(f"/i/{iid}", 404)
    a.do(f"/s/{sid}/do", "team")
    assert "FAKE 비밀 제목" in c.page(f"/s/{sid}") and "FAKE 혼자 볼 것" in c.page("/team")
    a.send(thing(text="FAKE 나중에 더한 것"), title="FAKE 비밀 제목")      # 뒤에 더해지는 것은 프로젝트까지만
    assert "FAKE 나중에 더한 것" not in c.page("/team") + c.page(f"/s/{sid}") and "FAKE 나중에 더한 것" in b.texts()
    a.do(f"/s/{sid}/do", "close")
    c.page(f"/s/{sid}", 404)


def test_auto_open_never_reaches_the_team(two, server):
    a, _ = two
    c = server.person("FAKE-다")
    a.do(f"/p/{a.pid}/set", "auto", on=1)
    a.send(thing(text="FAKE 저절로"))
    assert "FAKE 저절로" not in c.page("/team")


def test_removed_person_cannot_change_what_went_to_the_team(two):
    a, b = two
    iid_of = b.send(thing(text="FAKE 나의 팀 것"), n=2) and b.item("FAKE 나의 팀 것")
    b.do(f"/i/{iid_of}/do", "team")
    a.do(f"/p/{a.pid}/set", "remove", person=2)
    assert "FAKE 나의 팀 것" in b.page("/team") and b.post(f"/i/{iid_of}/do", do="edit", text="FAKE 바꿈").status_code == 404


def test_who_did_what_and_when(two, server):
    a, b = two
    sid = a.send(thing(text="FAKE 가의 것"), thing(text="FAKE 가만 볼 것"))
    iid, own = a.item("FAKE 가의 것"), a.item("FAKE 가만 볼 것")
    a.do(f"/i/{iid}/do", "team")
    a.do(f"/i/{iid}/do", "close")
    a.do(f"/i/{iid}/do", "edit", text="FAKE 가가 고친 것", why="")
    a.do(f"/i/{iid}/do", "ok")
    a.do(f"/i/{iid}/do", "open")
    b.send(thing(text="FAKE 나의 것"), n=2)
    seen = re.search(r"<h2>누가 언제</h2>.*?</ul>", b.page(f"/i/{iid}"), re.S)[0]
    assert re.findall(r"<li>(.*?) <span", seen) == ["Claude Code 가 적음", "고침", "맞음", "프로젝트에 공개함"] and seen.count("FAKE-가 ·") == 4       # 거둔 적이 있다는 것은 알리지 않는다
    assert "FAKE 가의 것" not in b.page(f"/i/{iid}")              # 고치기 전의 말은 본인만
    assert "누가 언제" not in a.page(f"/i/{own}")
    b.page(f"/i/{own}", 404)
    out = server.cmd("trail")
    rows = [x.split("\t")[1:] for x in out.splitlines()]
    assert ["FAKE-가", "고침", f"I-{iid}"] in rows and ["FAKE-나", "이력 받음", "S-2 +1"] in rows and ["서버 관리자", "사람 추가", "FAKE-나"] in rows and ["FAKE-가", "구성원 더함", f"P-{a.pid} FAKE-나"] in rows
    assert "가의 것" not in out and "고친 것" not in out and sid == 1
    server.cmd("trail", "--days", "0", ok=False)


def test_choosing_whose_things_to_see(two, server):
    a, b = two
    a.do(f"/i/{(a.send(thing(text='FAKE 가의 것'), title='FAKE 가 세션'), a.item('FAKE 가의 것'))[1]}/do", "open")
    b.send(thing(text="FAKE 나의 것"), n=2, title="FAKE 나 세션")
    assert "남긴 사람" not in a.page(f"/p/{a.pid}?show=all")      # 볼 수 있는 것이 없는 사람은 고르는 자리에도 나오지 않는다
    for tab in ("log", "all"):
        path = f"/p/{b.pid}?show={tab}"
        assert "who=1" in b.page(path) and all(w in b.page(path) for w in ("FAKE 가의 것", "FAKE 나의 것"))
        assert "FAKE 가의 것" in b.page(path + "&who=1") and "FAKE 나의 것" not in b.page(path + "&who=1")
        assert "FAKE 나의 것" in b.page(path + "&who=2") and "FAKE 가의 것" not in b.page(path + "&who=2")
        assert "FAKE 나의 것" not in a.page(f"/p/{a.pid}?show={tab}&who=2")
        b.page(path + "&who=x")
