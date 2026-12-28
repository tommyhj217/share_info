"""글 일부만 고치기."""
from concurrent.futures import ThreadPoolExecutor

BODY = "FAKE 순서\n\n1. 시험한다\n2. 10분 본다\n\n연락은 채널로"


def test_replace_and_append_are_proposals_on_the_rest_untouched(two):
    a, b = two
    a.know("배포 순서", body=BODY, tags=["배포"], source="FAKE 문서", ok=True)
    got = b.call("knowledge_replace", id="K-1", base_revision=1, old_text="2. 10분 본다", new_text="2. 30분 본다")
    assert got["revision"] == 2 and got["state"] == "제안(확인 전)" and a.call("knowledge_read", id="K-1")["body"] == BODY
    now = a.call("knowledge_read", id="K-1", proposal=True)
    assert now["body"] == BODY.replace("10분", "30분") and (now["tags"], now["source"], now["summary"]) == ("배포", "FAKE 문서", "FAKE 배포 순서 요약")
    assert "FAKE-나의 에이전트" in a.web.get("/k/1").text and '<span class="add">+ 2. 30분 본다' in a.web.get("/k/1").text
    assert "최신은 2판" in a.refused("knowledge_append", id="K-1", base_revision=1, text="x")    # 기다리는 제안을 모르고 덮지 않는다
    a.call("knowledge_append", id="K-1", base_revision=2, text="FAKE 덧붙임", summary="FAKE 새 요약", source="FAKE 새 근거")
    a.decide("K-1", 3)
    now = b.call("knowledge_read", id="K-1")
    assert now["body"] == BODY.replace("10분", "30분") + "\n\nFAKE 덧붙임" and (now["summary"], now["source"]) == ("FAKE 새 요약", "FAKE 새 근거")
    assert b.call("knowledge_search", query="덧붙임")["total"] == 1
    page = a.web.get("/k/1").text
    seq = max(int(x) for x in __import__("re").findall(r"/changes/(\d+)/undo", page))
    a.post(f"/changes/{seq}/undo")
    assert a.call("knowledge_read", id="K-1")["body"] == BODY


def test_edit_refuses_when_unsure(two):
    a, _ = two
    a.know("FAKE 글", body="가나가나가 다", ok=True)
    for old, why in (("없는 대목", "없습니다"), ("가나", "여러 곳"), ("가나가", "여러 곳"), ("  ", "비어"), ("", "비어")):
        assert why in a.refused("knowledge_replace", id="K-1", base_revision=1, old_text=old, new_text="x"), old
    assert "비어" in a.refused("knowledge_append", id="K-1", base_revision=1, text=" \n")
    assert "비어" in a.refused("knowledge_replace", id="K-1", base_revision=1, old_text="가나가나가 다", new_text="")
    assert "너무 깁니다" in a.refused("knowledge_append", id="K-1", base_revision=1, text="가" * 40_001)
    assert "missing" in a.refused("knowledge_append", id="K-1", text="x")
    a.know("FAKE 거절", body="b")
    a.decide("K-2", 1, "reject")
    assert "고칠 글이 없습니다" in a.refused("knowledge_append", id="K-2", base_revision=1, text="x")
    assert a.call("knowledge_replace", id="K-1", base_revision=1, old_text=" 다", new_text=" 다")["changed"] is False


def test_edit_masks_values_that_only_appear_when_joined(server, two):
    a, _ = two
    a.know("FAKE 글", body="FAKE 접속 정보\n\n비밀번호: (따로 받기)", ok=True)
    got = a.call("knowledge_replace", id="K-1", base_revision=1, old_text="(따로 받기)", new_text="FAKEpw9!zz")
    assert got["masked"] == 1 and "[가림:비밀번호]" in a.call("knowledge_read", id="K-1", proposal=True)["body"]
    a.refused("knowledge_replace", id="K-1", base_revision=2, old_text="없는 FAKEpw8!zz", new_text="x")
    a.call("knowledge_append", id="K-1", base_revision=2, text="연락 010-9876-5432")
    a.call("knowledge_replace", id="K-1", base_revision=3, old_text="[가림:전화]", new_text="채널")           # 가린 자리도 고칠 수 있다
    server.stop()
    for bad in ("FAKEpw9", "FAKEpw8", "9876-5432"):
        assert bad.encode() not in server.stored()
    server.start()


def test_two_edits_at_once_keep_only_one(two):
    a, b = two
    a.know("FAKE 글", body=BODY, ok=True)
    with ThreadPoolExecutor(2) as ex:
        got = [f.result() for f in [ex.submit(p.raw, "knowledge_append", id="K-1", base_revision=1, text=f"FAKE {p.name}") for p in two]]
    assert sorted(r["isError"] for r in got) == [False, True]
