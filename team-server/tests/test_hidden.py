"""민감한 글 숨기기와 읽기 전용 토큰. 에이전트가 받는 답에 흔적이 없는지 본다."""
import json
import re

import pytest

pytestmark = pytest.mark.together

SECRET, SPACE = "FAKE비밀주제", "FAKE숨은과제"


def text(r):
    return r["content"][0]["text"]


def ask(p, tool, **a):
    return text(p.raw(tool, **a))


def mark(p, path, do="hide"):
    return p.post(path, do=do).status_code


def test_hidden_entry_leaves_no_trace_for_agents(two):
    a, b = two
    a.know("보이는 글", ok=True)
    a.know(SECRET, body="FAKE 숨은 본문", tags=["숨은태그"], scope="project", name=SPACE, ok=True)
    a.know(f"{SECRET} 둘", scope="project", name=SPACE)
    assert "비밀주제" in ask(b, "knowledge_search")
    for k in (2, 3):
        assert mark(a, f"/k/{k}/decide") == 303
    for p in (a, b):                                                                       # 올린 사람의 에이전트에게도 숨긴다
        for q in ("", SECRET, "숨은 본문", "숨은태그", SPACE, "FAKE"):
            for more in ({}, {"include_proposals": True}, {"scope": "project"}, {"scope": "project", "name": SPACE}):
                r = p.call("knowledge_search", query=q, **more)
                assert "비밀주제" not in str(r) and SPACE not in str(r) and "proposals_not_shown" not in r and r["total"] <= 1, (q, more, r)
        assert p.call("knowledge_search", query="", scope="project", name=SPACE) == p.call("knowledge_search", query="", scope="project", name="FAKE없는과제")
        for tool, args in (("knowledge_read", {}), ("knowledge_read", {"proposal": True}), ("knowledge_replace", {"base_revision": 1, "old_text": "FAKE", "new_text": "x"}),
                           ("knowledge_append", {"base_revision": 1, "text": "x"})):
            assert ask(p, tool, id="K-2", **args).replace("K-2", "K-9") == ask(p, tool, id="K-9", **args)      # 없는 번호와 같은 답
    near = a.know(f"{SECRET}들")                                                            # 비슷한 주제로도 새지 않는다
    assert "similar_topics" not in near
    page = b.web.get("/k/2").text                                                         # 사람은 본다
    assert "FAKE 숨은 본문" in page and "에이전트에게 없는 글로 보임" in page and "비밀주제" in b.web.get("/k", params={"q": SECRET}).text
    assert mark(b, "/k/2/decide", "unhide") == 303 and b.call("knowledge_read", id="K-2")["body"] == "FAKE 숨은 본문"
    log = a.web.get("/changes").text
    assert "에이전트에게 숨김" in log and "에이전트에게 다시 보임" in log


def test_proposing_to_a_hidden_topic_looks_like_a_new_topic(two):
    a, b = two
    a.know("다른 글", scope="project", name="FAKE 큰 과제", ok=True)
    mark(a, "/k/1/decide")
    a.know(SECRET, body="FAKE 원래 본문", scope="project", name="fake큰과제", ok=True)
    mark(a, "/k/2/decide")
    assert a.post("/p", name="FAKE 새 과제").status_code == 303                           # 이미 있는 프로젝트끼리 견준다. 구성원은 프로젝트의 이름을 서로 안다
    new = b.raw("knowledge_propose", scope="project", name="FAKE 새 과제", topic="처음 올리는 글", summary="FAKE 요약", body="FAKE 새 본문")
    hid = b.raw("knowledge_propose", scope="project", name="Fake 큰과제", topic=SECRET, summary="FAKE 요약", body="FAKE 새 본문")
    assert text(hid) == text(new).replace("K-3", "K-4")                                    # 글자 하나까지 같은 답 (번호만 다음 것)
    got = b.call("knowledge_read", id="K-4", proposal=True)
    assert got["where"] == "프로젝트:FAKE 큰 과제" and got["revision"] == 1                  # 프로젝트의 이름은 구성원이 정한 그대로다
    assert "고칠 글이 없습니다" in b.refused("knowledge_propose", scope="project", name="fake큰과제", topic=f"{SECRET}X", summary="s", body="b", base_revision=1)
    assert "K-4 (최신 1판" in a.refused("knowledge_propose", scope="project", name="fake큰과제", topic=SECRET, summary="s", body="b")
    # 한 주제에 글 하나는 사람 쪽에서 지킨다: 따로 승인할 수 없고, 옮기거나 거절한다
    assert "같은 주제의 민감한 글 있음" in a.web.get("/review").text and "옮기기" in a.web.get("/k/4").text
    assert a.decide("K-4", 1).status_code == 409 and mark(a, "/k/4/decide") == 409 and mark(a, "/k/2/decide", "unhide") == 409
    assert a.decide("K-4", 1, "merge").status_code == 303
    page = a.web.get("/k/2").text
    assert "FAKE 새 본문" in page and "FAKE-나의 에이전트" in page and "FAKE 원래 본문" in page
    assert "민감한 글로 옮김" in a.web.get("/changes").text
    a.decide("K-2", 2)
    for word in ("옮", "민감", "K-2", "거절"):
        assert word not in b.refused("knowledge_read", id="K-4") + b.refused("knowledge_read", id="K-4", proposal=True)
    assert mark(a, "/k/2/decide", "unhide") == 303 and b.call("knowledge_read", id="K-2")["body"] == "FAKE 새 본문"
    seq = int(re.findall(r"/changes/(\d+)/undo", a.web.get("/k/4").text)[0])
    assert a.post(f"/changes/{seq}/undo").status_code == 409                              # 되돌려서 같은 주제가 둘 보이게 되는 길도 막힌다


def test_hiding_is_undone_apart_from_the_text(two):
    a, _ = two
    a.know(SECRET, ok=True)
    mark(a, "/k/1/decide")
    seqs = [int(x) for x in re.findall(r"/changes/(\d+)/undo", a.web.get("/k/1").text)]
    assert len(seqs) == 2                                                                 # 승인과 숨김을 따로 되돌릴 수 있다
    a.post(f"/changes/{min(seqs)}/undo")
    a.refused("knowledge_read", id="K-1", proposal=True)                                  # 승인을 되돌려도 숨김은 그대로
    a.post(f"/changes/{max(seqs)}/undo")
    assert a.call("knowledge_read", id="K-1", proposal=True)["topic"] == SECRET


def test_hidden_handover_and_warning_when_text_names_a_hidden_entry(two):
    a, b = two
    a.know(SECRET, ok=True)
    mark(a, "/k/1/decide")
    a.hand("FAKE 보통 인계")
    h = a.hand("FAKE 다른 인계", decided=f"{SECRET}에 적힌 대로")["id"]
    a.know("평범한 글", body="FAKE K-1 을 보라")
    assert "masked" in a.call("handover_read", id=h) and "민감" not in ask(a, "handover_list") + ask(a, "handover_read", id=h)    # 알림은 사람에게만
    assert "민감한 글의 이름이 들어 있음" in b.web.get("/review").text and SECRET in b.web.get("/h/2").text and "민감한 글의 이름" not in b.web.get("/h/1").text
    assert "민감한 글의 이름이 들어 있습니다" in b.web.get("/k/2").text
    assert mark(b, "/h/2/mark") == 303
    for p in (a, b):
        assert p.call("handover_list", status="all")["total"] == 1
        for tool in ("handover_read", "handover_claim"):
            assert ask(p, tool, id="H-2").replace("H-2", "H-9") == ask(p, tool, id="H-9")
    assert mark(b, "/h/2/mark", "unhide") == 303 and b.call("handover_claim", id="H-2")["claimed_by"] == b.name


def test_sensitivity_is_only_for_people(server, two):
    import httpx2 as httpx
    a, _ = two
    a.know("FAKE 글", ok=True)
    tools = json.dumps([[t["name"], list(t["inputSchema"]["properties"])] for t in a.rpc("tools/list").json()["result"]["tools"]])
    assert not re.search("sensitive|hide|merge|import|backup", tools)
    for path in ("/k/1/decide", "/h/1/mark", "/import", "/import/go", "/import/1"):
        assert httpx.post(server.url + path, data={"do": "hide", "csrf": a.token}, headers={"Authorization": f"Bearer {a.token}"}).status_code == 401
        assert a.web.post(path, data={"do": "hide"}).status_code == 403
    assert "모르는 인자" in a.refused("knowledge_propose", scope="common", topic="t", summary="s", body="b", sensitive=False)


def test_read_only_token(two):
    a, _ = two
    a.know("FAKE 글", ok=True)
    a.hand()
    a.token = re.search(r"tkmcp_[\w\-]+", a.post("/me", label="fake-읽기", days=90, scope="read").text)[0]
    assert [t["name"] for t in a.rpc("tools/list").json()["result"]["tools"]] == ["knowledge_search", "knowledge_read", "decision_search", "decision_read", "task_list", "task_read", "handover_list", "handover_read", "project_list", "project_open", "record_find"]
    assert a.call("knowledge_read", id="K-1") and a.call("knowledge_search", query="글")["total"] == 1 and a.call("handover_read", id="H-1") and a.call("handover_list")["total"] == 1
    for tool, args in (("knowledge_propose", {"scope": "common", "topic": "t", "summary": "s", "body": "b"}), ("knowledge_replace", {"id": "K-1", "base_revision": 1, "old_text": "FAKE", "new_text": "x"}),
                       ("knowledge_append", {"id": "K-1", "base_revision": 1, "text": "x"}), ("handover_claim", {"id": "H-1"}), ("handover_post", {})):
        assert "읽기 전용" in a.refused(tool, **args)
    assert "읽기만" in a.web.get("/me").text
    assert a.post("/me", label="x", days=90, scope="admin").status_code == 409
