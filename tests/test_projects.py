"""프로젝트와 지식이 섞이지 않는다."""
import json
import os

import pytest
from conftest import git, make_repo

from share_info import brief, bundle, knowledge
from share_info.store import Project, Refused, home as home_dir, remote_of
from share_info.work import Desk


@pytest.fixture
def two(tmp_path):
    return Project.register(make_repo(tmp_path / "a")), Project.register(make_repo(tmp_path / "b"))


def test_nothing_leaks_between_projects(two):
    a, b = two
    knowledge.add(a, "FAKE 비밀 규칙 하나", by="person", topic="규칙")
    tid = Desk(a).create("에이 작업", goal="FAKE 목표")
    Desk(a).claim(tid, "x", "claude-code")
    Desk(a).note(tid, "failed", "FAKE 실패", files=["app.py"])
    assert a.folder != b.folder and "FAKE" not in brief.session(b) + brief.history(b)
    assert knowledge.find(b, "FAKE 비밀 규칙") == [] and brief.lessons(b, ["app.py"]) == []
    with pytest.raises(Refused):
        Desk(b).view(tid)


def test_only_what_a_person_shares_crosses_over(two):
    a, b = two
    c = Project.register(make_repo(b.root.parent / "c"))
    k = knowledge.add(a, "FAKE 공통 규칙", by="person", topic="규칙")
    p = knowledge.add(a, "FAKE 제안", by="agent", topic="제안")
    with pytest.raises(Refused, match="확정"):
        knowledge.share(a, p["id"], ["*"])
    knowledge.share(a, k["id"], ["b"])
    assert "FAKE 공통 규칙" in brief.session(b) and "나눠 받음" in brief.session(b)
    assert "FAKE 공통 규칙" not in brief.session(c)
    assert brief.session(a).count("FAKE 공통 규칙") == 1
    knowledge.decide(a, k["id"], "retired")                # 물리면 나눈 것도 거둔다
    assert "FAKE 공통 규칙" not in brief.session(b)


def test_same_name_projects_must_be_named_by_id(tmp_path):
    a = Project.register(make_repo(tmp_path / "1" / "same"))
    Project.register(make_repo(tmp_path / "2" / "same"))
    k = knowledge.add(a, "FAKE", by="person")
    with pytest.raises(Refused, match="2개"):
        knowledge.share(a, k["id"], ["same"])


def test_agent_cannot_confirm_or_overwrite(two):
    a, _ = two
    k = knowledge.add(a, "단위는 mm", by="person", topic="단위")
    n = knowledge.add(a, "단위는 inch", by="agent", topic=" 단위 ")
    assert n["state"] == "proposed" and n["replaces"] == k["id"]
    text = brief.session(a)
    assert "단위는 mm" in text and "inch" not in text and "제안이 1개" in text
    knowledge.decide(a, n["id"], "confirmed")
    text = brief.session(a)
    assert "inch" in text and "단위는 mm" not in text
    assert a.one("SELECT state FROM knowledge WHERE id=?", k["id"])[0] == "retired"


def test_rejected_is_not_proposed_again(two):
    a, _ = two
    n = knowledge.add(a, "FAKE 틀린 말", by="agent", topic="t")
    knowledge.decide(a, n["id"], "rejected")
    assert knowledge.add(a, "FAKE 틀린 말", by="agent", topic="t")["state"] == "rejected"
    assert knowledge.find(a, "FAKE 틀린 말") == []


def test_stale_knowledge_is_flagged_not_dropped(two):
    a, _ = two
    knowledge.add(a, "FAKE app 은 x 를 1 로 둔다", by="person", topic="app", files=["app.py"])
    assert "⚠" not in brief.session(a)
    (a.root / "app.py").write_text("x = 9\n", encoding="utf-8")
    assert "FAKE app 은" in brief.session(a) and "적은 뒤 파일이 바뀜: app.py" in brief.session(a)
    (a.root / "app.py").unlink()
    assert "가리키는 파일이 없음" in brief.session(a)


def test_a_path_points_to_the_document(prj):
    r = knowledge.add(prj, "docs/rule.md", by="person")
    assert r["source"] == "docs/rule.md" and "`docs/rule.md` 를 읽는다" in brief.session(prj)
    with pytest.raises(Refused, match="파일을 가리키는"):
        knowledge.share(prj, r["id"], ["*"])


def test_files_outside_the_repo_are_not_marked(prj, tmp_path):
    (tmp_path / "밖.txt").write_text("FAKE", encoding="utf-8")
    r = knowledge.add(prj, "글", by="agent", topic="t", files=["../밖.txt", str(tmp_path / "밖.txt")])
    assert r["files"] == "{}"


def test_identity(tmp_path):
    a = make_repo(tmp_path / "a")
    git(a, "remote", "add", "origin", "https://someone:pw@Example.com/Team/Repo.git")
    b = make_repo(tmp_path / "b")
    git(b, "remote", "add", "origin", "git@example.com:team/repo.git")
    assert remote_of(a) == remote_of(b) == "example.com/team/repo"
    pa, pb = Project.register(a), Project.register(b)
    assert pa.id == pb.id and "pw" not in json.dumps(pa.info)
    c = Project.register(b, separate=True)
    assert c.id != pa.id and Project.open(b).id == c.id and Project.open(a).id == pa.id
    git(a, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "w")
    assert Project.open(tmp_path / "wt").id == pa.id
    assert Project.open(tmp_path / "wt" / "tests").id == pa.id


def test_remote_added_later_keeps_history(prj):
    git(prj.root, "remote", "add", "origin", "https://example.com/x/y")
    assert Project.open(prj.root).id == prj.id
    git(prj.root, "remote", "set-url", "origin", "https://example.com/other/repo")
    assert Project.open(prj.root) is None                  # 다른 저장소가 되면 섞지 않고 다시 등록하게 한다


def test_unregistered_is_closed(tmp_path):
    assert Project.open(make_repo(tmp_path / "x")) is None and Project.open(tmp_path) is None


def test_store_is_private_and_ignored(prj):
    p = prj.folder / "store.sqlite"
    prj.db
    assert (home_dir() / ".gitignore").read_text() == "*\n"
    assert os.name == "nt" or p.stat().st_mode & 0o077 == 0


def test_newer_store_is_not_touched(prj):
    prj.db.execute("PRAGMA user_version=99")
    prj._db.close()
    with pytest.raises(Refused, match="더 새로운"):
        Project.open(prj.root).db


def test_export_masks_and_import_is_only_a_proposal(two, tmp_path):
    a, b = two
    tid = Desk(a).create("FAKE 일", goal="담당 someone@example.com, 서버 10.1.2.3")
    Desk(a).claim(tid, "x", "claude-code")
    Desk(a).note(tid, "failed", "http://intra.example/abc 로는 안 됨")
    knowledge.add(a, "FAKE 규칙", by="person", topic="규칙")
    knowledge.add(a, "FAKE 제안은 안 나감", by="agent", topic="제안")
    d = bundle.compose(a, [tid])
    s = json.dumps(d, ensure_ascii=False)
    assert "someone@" not in s and "10.1.2.3" not in s and "intra.example" not in s and "안 나감" not in s
    f = tmp_path / "x.json"
    f.write_text(s, encoding="utf-8")
    bundle.take(b, f, "FAKE 동료")
    assert b.one("SELECT state FROM knowledge")[0] == "proposed" and "FAKE 규칙" not in brief.session(b)
    assert Desk(b).views()[0].title == "[받음] FAKE 일"
    f.write_text('{"format": "share-info/1"}', encoding="utf-8")
    with pytest.raises(Refused):
        bundle.take(b, f, "FAKE")


def test_find_korean(two):
    a, _ = two
    knowledge.add(a, "변환할 때는 반올림하지 않는다", by="person", topic="변환 규칙")
    assert "반올림" in knowledge.find(a, "변환 반올림")[0]


def test_brief_fits(two):
    a, _ = two
    for i in range(60):
        knowledge.add(a, f"FAKE 지식 {i} " + "가" * 300, by="person", topic=f"주제 {i}")
    tid = Desk(a).create("긴 일")
    Desk(a).claim(tid, "x", "claude-code")
    for i in range(40):
        Desk(a).note(tid, "failed", f"{i} " + "나" * 900)
        Desk(a).note(tid, "progress", f"{i} " + "다" * 900)
    assert len(brief.full(Desk(a), tid)) < 10000 and len(brief.session(a)) < 10000
    assert "길어서 못 넣은 지식" in brief.session(a)


@pytest.mark.parametrize("words,found", [("DB", True), ("축", True), ("지름을", True), ("저장에서", True), ("축 지름", True), ("sqlite", True), ("D", False), ("반지름", False), ("배포 주소", False)])
def test_find_short_and_korean_words(prj, words, found):
    knowledge.add(prj, "DB 는 SQLite 를 쓴다. 축 지름은 mm", by="person", topic="저장")
    assert bool(knowledge.find(prj, words)) is found
