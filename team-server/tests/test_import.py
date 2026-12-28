"""마크다운 문서 한꺼번에 가져오기. 문서는 모두 FAKE."""
import re

import httpx2 as httpx
import pytest

from team_knowledge import importer

DOCS = {
    "docs/배포.md": "# 배포 순서\n\nFAKE 시험하고 **올린다**.\n\n```sh\n# 제목 아님\n```\n",
    "docs/설정.md": "---\ntitle: 설정 규칙\ndescription: FAKE 설정은 한 곳에\n---\n\n![그림](img/a.png) 그리고 [배포](배포.md), [밖](https://example.com), `[아님](x.md)`\n",
    "docs/sub/제목없음.md": "FAKE 제목 줄이 없는 글",
    "docs/비밀.md": "# 접속\n\n비밀번호: FAKEpw9!zz 담당 fake.person@example.com",
    "docs/빈.md": " \n", "docs/긴.md": "# 긴 글\n\n" + "가" * 40_001, "docs/같음1.md": "# 개요\n\nFAKE 하나", "docs/같음2.md": "# 개 요\n\nFAKE 둘",
    "docs/img/a.png": b"\x89PNG fake", "docs/.git/config": "x", "docs/메모.txt": "x", "docs/깨짐.md": b"\xff\xfe\x00", "docs/옛날.md": "# 옛날 글\n\nFAKE 옛 한글".encode("cp949"),
}


def look(p, docs, scope="common", name="", ok=200):
    r = p.web.post("/import", data={"csrf": p.csrf(), "scope": scope, "name": name},
                   files=[("files", (k, v.encode() if isinstance(v, str) else v, "text/markdown")) for k, v in docs.items()])
    assert r.status_code == ok, r.text
    return r.text


def go(p, page, pick=None):
    picks = re.findall(r'name="pick" value="(\d+)"', page) if pick is None else pick
    return p.web.post("/import/go", data={"csrf": p.csrf(), "key": re.search(r'name="key" value="([^"]+)"', page)[1], "pick": picks})


def total(p):
    return p.call("knowledge_search", include_proposals=True)["total"]


def test_preview_says_everything_and_saves_nothing(server, two):
    a, _ = two
    page = look(a, DOCS)
    assert "올릴 글 5건, 올리지 않을 파일 8개" in page and total(a) == 0
    for want in ("배포 순서", "FAKE 시험하고 올린다.", "설정 규칙", "FAKE 설정은 한 곳에", "그림 1개는 가져오지 않고", "다른 파일로 가는 링크 1개는", "2곳을 가림", "빈 파일", "너무 김: 40,008자",
                 "제목이 같은 것이 또 있음", ".png 1개", ".txt 1개", "숨은 폴더나 파일(.git 등) 1개", "글자를 읽을 수 없음", "CP949", "제목없음", "docs/sub/제목없음.md"):
        assert want in page, want
    assert "FAKEpw9" not in page and "fake.person" not in page
    r = go(a, page)
    assert r.status_code == 303 and total(a) == 5
    got = a.call("knowledge_read", id=next(i["id"] for i in a.call("knowledge_search", query="설정", include_proposals=True)["items"]), proposal=True)
    assert got["body"] == DOCS["docs/설정.md"].strip() and got["source"] == "가져온 파일: docs/설정.md" and got["state"] == "제안(확인 전)" and got["by"] == a.name
    assert "확정된 글이 없습니다" in a.refused("knowledge_read", id=got["id"])                # 사람이 올려도 승인 전에는 제안
    entry = a.web.get(f"/k/{got['id'][2:]}").text
    assert "FAKE-가의 문서 가져오기" in entry and "그림 1개는 가져오지 않고" in entry
    log = a.web.get("/changes").text
    assert "문서 가져옴" in log and log.count("제안 올림") == 5
    server.stop()
    for bad in ("FAKEpw9", "fake.person"):
        assert bad.encode() not in server.stored()
    server.start()


def test_same_folder_twice_makes_no_duplicates(two):
    a, b = two
    docs = {k: DOCS[k] for k in ("docs/배포.md", "docs/설정.md", "docs/sub/제목없음.md")}
    go(a, look(a, docs))
    page = look(b, docs)
    assert "올릴 글 0건" in page and page.count("같은 내용이 이미 확인을 기다림") == 3
    ids = {i["topic"]: i["id"] for i in a.call("knowledge_search", include_proposals=True)["items"]}
    a.decide(ids["배포 순서"], 1)
    a.decide(ids["설정 규칙"], 1, "reject")
    page = look(b, docs)
    assert "같은 내용이 이미 확정돼 있음" in page and "같은 내용을 전에 거절함" in page and "올릴 글 0건" in page and total(a) == 2


def test_existing_topic_is_never_overwritten(two):
    a, b = two
    a.know("배포 순서", body="FAKE 있던 글", ok=True)
    a.know("설정 규칙", body="FAKE 기다리는 글")
    docs = {k: DOCS[k] for k in ("docs/배포.md", "docs/설정.md")}
    page = look(b, docs)
    assert "고침" in page and "확정된 글과 달라 고침 제안으로 올림" in page and "같은 주제의 다른 제안이 확인을 기다림" in page
    go(b, page)
    assert a.call("knowledge_read", id="K-1")["body"] == "FAKE 있던 글" and "시험하고" in a.call("knowledge_read", id="K-1", proposal=True)["body"]
    assert a.call("knowledge_read", id="K-2", proposal=True)["body"] == "FAKE 기다리는 글" and total(a) == 3
    assert '<span class="del">- FAKE 있던 글' in a.web.get("/k/1").text


def test_nothing_is_saved_when_something_changed_after_the_preview(two):
    a, b = two
    docs = {k: DOCS[k] for k in ("docs/배포.md", "docs/설정.md")}
    page = look(a, docs)
    b.know("설정규칙", body="FAKE 그새")
    assert "아무것도 올리지 않았습니다" in go(a, page).text and total(a) == 1
    page = look(a, {"x.md": "# 새 글\n\nFAKE"})
    assert go(b, page).status_code == 409                                                  # 남의 미리보기로는 못 올린다
    assert go(a, page, []).status_code == 409 and go(a, page, ["99"]).status_code == 409
    assert go(a, page).status_code == 303 and go(a, page).status_code == 409                # 두 번 눌러도 한 번만


def test_pick_and_undo_as_one(two):
    a, b = two
    docs = {f"{i}.md": f"# FAKE 글 {i}\n\nFAKE {i}" for i in range(5)}
    page = look(a, docs, "field", "FAKE 분야")
    r = go(a, page, re.findall(r'name="pick" value="(\d+)"', page)[:4])
    assert r.headers["location"] == "/import/1" and total(a) == 4 and a.call("knowledge_search")["spaces"] == ["분야:FAKE 분야"]
    a.decide("K-1", 1)
    b.call("knowledge_append", id="K-2", base_revision=1, text="FAKE 고침")
    assert "아직 확인 안 한 2건 되돌리기" in b.web.get("/import/1").text
    said = b.post("/import/1").text
    assert "2건을 되돌렸습니다" in said and "2건은 그대로" in said and total(a) == 2
    assert b.post("/import/1").status_code == 409
    assert "K-1" in str(a.call("knowledge_search")) and "FAKE-나" in a.web.get("/changes").text
    page = look(a, docs, "field", "FAKE 분야")                                              # 되돌린 뒤에는 다시 가져올 수 있다
    assert "올릴 글 3건" in page


def test_hidden_topic_and_agent_view(two):
    a, b = two
    a.know("배포 순서", body="FAKE 숨은 글", ok=True)
    a.post("/k/1/decide", do="hide")
    go(a, look(a, {"배포.md": DOCS["docs/배포.md"]}))
    assert "시험하고" in a.web.get("/k/1").text and total(b) == 0                             # 사람이 가져온 것은 그 글의 고침이 되고, 계속 숨어 있다


def test_limits(server, two):
    a, _ = two
    assert "500개까지" in look(a, {f"{i}.md": "x" for i in range(501)}, ok=413)
    assert "이름" in look(a, {"a.md": "# a\n\nb"}, "field", "", ok=409)
    assert "너무 큼" in look(a, {"a.md": "가" * 400_000})
    r = httpx.post(server.url + "/import", content=b"x" * (21 << 20), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 413
    many = look(a, {f"폴더/{i}.md": f"# FAKE {i}\n\n" + "FAKE 내용 " * 200 for i in range(500)})
    assert "올릴 글 500건" in many and go(a, many).status_code == 303 and total(a) == 500


@pytest.mark.parametrize("text,title,summary", [
    ("제목\n===\n\n첫 문단\n이어짐\n\n둘째", "제목", "첫 문단 이어짐"), ("# `코드` 와 [링크](x.md) #\n\n- 항목 하나", "코드 와 링크", "항목 하나"), ("```\n# 아님\n```\n\n본문", "파일", "본문"),
    ("---\ntitle: \"따옴표\"\nsummary: >\n---\n# 다른\n\n글", "따옴표", "글"), ("# 표만\n\n| a | b |\n|---|---|", "표만", "표만"), ("## 둘째 제목뿐", "파일", "파일"),
    ("# 긴 요약\n\n" + "가" * 300, "긴 요약", "가" * 159 + "…"), ("---\n본문에 줄\n", "파일", "본문에 줄"),
])
def test_title_and_summary(text, title, summary):
    got = importer._parse("폴더/파일.md", text.encode())
    assert (got.topic, got.summary, got.body) == (title, summary, text.strip())
