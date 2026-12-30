"""매일 자동 백업, 되살리기, 판 올리기."""
import os
import sqlite3
import time
from pathlib import Path

import pytest

from team_knowledge import backup, members, store as st

DATA = Path(__file__).with_name("data")


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_makes_one_a_day_and_keeps_a_bounded_number(tmp_path):
    s = st.Store(tmp_path / "d")
    members.add(s, "FAKE")
    s.backups.mkdir()
    for i in range(1, 12):
        (s.backups / f"auto-2020-01-{i:02d}.sqlite").write_bytes(b"old")
    for keep in ("내가 둔 파일.sqlite", "before-v2-20200101-000000.sqlite"):
        (s.backups / keep).write_bytes(b"x")
    d = backup.Daily(s, keep=7)
    d.once()
    autos = backup.ours(s, backup.AUTO)
    assert len(autos) == 7 and autos[-1].name > "auto-2026" and autos[0].name == "auto-2020-01-06.sqlite"
    assert {"내가 둔 파일.sqlite", "before-v2-20200101-000000.sqlite"} <= set(names(s.backups))      # 제가 만든 이름만 지운다
    assert sqlite3.connect(autos[-1]).execute("SELECT name FROM members").fetchall() == [("FAKE",)] and autos[-1].stat().st_mode & 0o777 == 0o600
    before = autos[-1].stat().st_mtime_ns
    d.once()
    assert autos[-1].stat().st_mtime_ns == before and d.status()["problem"] == "" and d.status()["last"]
    os.utime(autos[-1], (time.time() - 40 * 3600,) * 2)
    assert "하루 넘게" in d.status()["problem"]


def test_failure_is_kept_visible_and_old_backups_stay(tmp_path):
    s = st.Store(tmp_path / "d")
    d = backup.Daily(s, keep=1)
    s.backups.mkdir()
    old = s.backups / "auto-2020-01-01.sqlite"
    old.write_bytes(b"old")
    good = s.path.read_bytes()
    s.path.write_bytes(b"SQLite format 3\x00" + b"\xff" * 5000)                             # 저장 파일이 상함
    for p in s.folder.glob("team.sqlite-*"):
        p.unlink()
    d.once()
    assert d.status()["problem"] and names(s.backups) == [old.name]                         # 새것이 없으면 옛것을 지우지 않고, 쓰다 만 파일도 없다
    s.path.write_bytes(good)
    d.once()
    assert not d.error and old.name not in names(s.backups)


def test_people_see_a_failing_backup(server, two):
    a, _ = two
    assert "마지막 자동 백업 20" in a.web.get("/").text and "1개 보관" in a.web.get("/").text and "안 되고" not in a.web.get("/k").text
    server.stop()
    folder = server.folder / "data" / "backups"
    for p in folder.iterdir():
        p.unlink()
    folder.rmdir()
    folder.write_text("FAKE 폴더가 아니라 파일이라 쓸 수 없음")
    server.start()
    time.sleep(0.5)
    for path in ("/", "/k", "/me"):
        assert "자동 백업이 안 되고 있습니다" in a.web.get(path).text
    assert a.know("FAKE 글")["changed"] and "daily backup failed" in server.log.read_text()      # 서버는 계속 쓸 수 있다
    assert "아직 없습니다" in server.cmd("backups", ok=False)


@pytest.mark.together
def test_restore_from_an_automatic_backup(server, two):
    a, b = two
    a.know("FAKE 글", ok=True)
    a.hand()
    data = server.folder / "data"
    server.stop()
    for p in (data / "backups").iterdir():
        p.unlink()
    server.start()                                                                        # 켜질 때 그날 것이 없으면 만든다
    for _ in range(100):
        if list((data / "backups").glob("auto-*.sqlite")):
            break
        time.sleep(0.05)
    assert "auto-" in server.cmd("backups")
    a.know("FAKE 백업 뒤에 올린 글")
    server.stop(hard=True)
    for p in data.glob("team.sqlite*"):
        p.unlink()
    (data / "team.sqlite").write_bytes(next((data / "backups").glob("auto-*.sqlite")).read_bytes())
    server.start()
    assert b.call("knowledge_read", id="K-1")["body"] == "FAKE 본문" and b.call("handover_claim", id="H-1") and b.call("knowledge_search", include_proposals=True)["total"] == 1
    assert b.know("FAKE 이어서")["id"] == "K-2" and b.web.get("/changes").status_code == 200


def test_scrub_cleans_automatic_backups_too(server, two):
    a, _ = two
    a.know("FAKE 주제", body="FAKE 홍길동가짜")
    server.stop()
    for p in (server.folder / "data" / "backups").iterdir():
        p.unlink()
    server.start()
    time.sleep(0.5)
    assert "홍길동가짜" in server.stored().decode("utf-8", "replace")
    assert "자동 백업 1개" in server.cmd("scrub", stdin="홍길동가짜\n")
    assert "홍길동가짜" not in server.stored().decode("utf-8", "replace")
    f = next((server.folder / "data" / "backups").glob("auto-*.sqlite"))
    db = sqlite3.connect(f)
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and db.execute("PRAGMA user_version").fetchone()[0] == st.VERSION
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM changes")


def old_file(folder, version=1):
    folder.mkdir(parents=True)
    db = sqlite3.connect(folder / "team.sqlite")
    db.executescript((DATA / f"v{version}.sql").read_text(encoding="utf-8"))
    db.close()


def everything(path, tables):
    db = sqlite3.connect(path)
    return {t: db.execute(f"SELECT {','.join(cols)} FROM {t} ORDER BY 1,2").fetchall() for t, cols in tables.items()}


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
def test_upgrade_keeps_every_row_and_backs_up_first(server, tmp_path, version):
    server.stop()
    import shutil
    shutil.rmtree(server.folder / "data")
    old_file(server.folder / "data", version)
    path = server.folder / "data" / "team.sqlite"
    db = sqlite3.connect(path)
    tables = {t: [c[1] for c in db.execute(f"PRAGMA table_info({t})")] for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    db.close()
    before = everything(path, tables)
    assert len(before["revisions"]) == 3 + min(version, 11) and len(before["changes"]) > 10
    server.start()
    assert everything(path, tables) == before
    saved = [p for p in (server.folder / "data" / "backups").iterdir() if p.name.startswith(f"before-v{st.VERSION}-")]
    assert len(saved) == 1 and everything(saved[0], tables) == before and sqlite3.connect(saved[0]).execute("PRAGMA user_version").fetchone()[0] == version

    from conftest import Person
    a = Person(server, "FAKE-가")                                                          # 비밀번호 그대로
    a.token = "tkmcp_FAKE-old-one"                                         # 전에 만든 토큰 그대로, 올리기도 된다
    assert a.call("knowledge_read", id="K-1")["body"] == "FAKE 첫 본문\n\n둘째 줄" and a.call("handover_list")["total"] == 1
    assert a.call("knowledge_append", id="K-1", base_revision=2, text="FAKE")["revision"] == 3
    assert {t["name"] for t in a.rpc("tools/list").json()["result"]["tools"]} >= {"knowledge_propose", "handover_claim"}
    page = a.web.get("/changes").text
    import re
    done = {s: a.post(f"/changes/{s}/undo").status_code for s in map(int, re.findall(r"/changes/(\d+)/undo", page))}
    assert done and set(done.values()) <= {303, 409} and 303 in done.values()               # 1판의 기록도 되돌아간다
    assert a.post("/k/1/decide", do="hide").status_code == 303 and "가 없습니다" in a.refused("knowledge_read", id="K-1")


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])
def test_upgraded_and_new_files_have_the_same_shape(tmp_path, version):
    old_file(tmp_path / "old", version)
    shape = lambda s: sorted((r[0], r[1]) for r in s.open().execute("SELECT name, replace(replace(sql,char(10),''),'  ','') FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    clean = lambda rows: [(n, "".join(x.split()).replace('"', "") if (x := q) else "") for n, q in rows]
    assert clean(shape(st.Store(tmp_path / "old"))) == clean(shape(st.Store(tmp_path / "new")))


def test_upgrade_stops_untouched_when_it_cannot_back_up(tmp_path):
    old_file(tmp_path / "d")
    (tmp_path / "file").write_text("x")
    before = (tmp_path / "d" / "team.sqlite").read_bytes()
    with pytest.raises(SystemExit, match="아무것도 바꾸지 않았습니다"):
        st.Store(tmp_path / "d", tmp_path / "file")
    db = sqlite3.connect(tmp_path / "d" / "team.sqlite")
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1 and "sensitive" not in str(db.execute("SELECT sql FROM sqlite_master").fetchall()) and before
    db.execute("PRAGMA user_version=99")
    db.close()
    with pytest.raises(SystemExit, match="새것"):
        st.Store(tmp_path / "d")


def test_upgrade_that_fails_halfway_changes_nothing(tmp_path, monkeypatch):
    """새 판으로 올리다 멈추면 11판 그대로이고, 올리기 전 백업이 있으며, 고친 뒤 다시 올리면 된다."""
    old_file(tmp_path / "d", 11)
    path = tmp_path / "d" / "team.sqlite"
    look = lambda: (lambda db: (db.execute("PRAGMA user_version").fetchone()[0], db.execute("SELECT name, sql FROM sqlite_master ORDER BY 1").fetchall(), db.execute("SELECT * FROM records ORDER BY id").fetchall()))(sqlite3.connect(path))  # noqa: E731
    before = look()
    good = st.UPGRADES[12]
    monkeypatch.setitem(st.UPGRADES, 12, good + "ALTER TABLE FAKE_없는표 ADD COLUMN x TEXT;\n")
    with pytest.raises(sqlite3.OperationalError):
        st.Store(tmp_path / "d")
    assert look() == before and before[0] == 11
    saved = list((tmp_path / "d" / "backups").glob(f"before-v{st.VERSION}-*.sqlite"))
    assert saved and sqlite3.connect(saved[0]).execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    monkeypatch.setitem(st.UPGRADES, 12, good)
    s = st.Store(tmp_path / "d")
    with s.read() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == st.VERSION and [tuple(r)[:len(before[2][0])] for r in db.execute("SELECT * FROM records ORDER BY id")] == before[2]
        assert {tuple(r) for r in db.execute("SELECT origin, state, blocked, commits FROM records")} == {("ai", "open", "[]", "[]")}
