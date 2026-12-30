"""켜고 끄기, 백업, 되돌려 넣기, 남은 값 지우기, HTTPS. 모두 FAKE."""
import re
import shutil
import sqlite3
import ssl
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from conftest import PW, ROOT, Server, thing


def autos(s):
    return sorted((s.folder / "data" / "backups").glob("auto-*.sqlite"))


def until(ok):
    for _ in range(100):
        if ok():
            return
        time.sleep(0.05)
    raise AssertionError


def test_killed_in_the_middle_keeps_what_was_answered(me, server):
    me.send(thing(text="FAKE 받은 것"))
    server.stop(hard=True)
    server.start()
    assert me.texts() == ["FAKE 받은 것"]


def test_daily_backup_and_putting_it_back(me, server):
    until(lambda: autos(server))
    me.send(thing(text="FAKE 백업에 든 것"))
    autos(server)[0].unlink()
    server.stop()
    server.start()
    until(lambda: autos(server))
    me.send(thing(text="FAKE 백업 뒤의 것"))
    assert "auto-" in server.cmd("backups")
    server.stop()
    data = server.folder / "data"
    for f in data.glob("history.sqlite*"):
        f.unlink()
    shutil.copy(autos(server)[0], data / "history.sqlite")
    server.start()
    assert me.texts() == ["FAKE 백업에 든 것"]


def test_broken_backup_folder_is_told_on_the_page(tmp_path):
    (tmp_path / "막힘").write_text("x")
    s = Server(tmp_path, TK_BACKUP_DIR=str(tmp_path / "막힘"))
    s.start()
    try:
        assert "자동 백업이 안 되고 있습니다" in s.person("FAKE-가").page("/")
    finally:
        s.stop()


def test_scrub_reaches_old_backups(me, server):
    until(lambda: autos(server))
    iid = me.send(thing(text="FAKE 못가린값XYZ 이다", why="FAKE 못가린값XYZ"), title="FAKE 못가린값XYZ")
    me.do(f"/i/{iid}/do", "edit", text="FAKE 고침", why="")
    autos(server)[0].unlink()
    server.stop()
    server.start()
    until(lambda: autos(server))
    out = server.cmd("scrub", stdin="못가린값XYZ\n")
    assert "자동 백업 1개" in out and "못가린값XYZ".encode() not in server.stored() and "찾지 못했습니다" in server.cmd("scrub", stdin="못가린값XYZ\n")
    server.cmd("scrub", stdin="ab\n", ok=False)


def test_the_change_log_only_grows(me, server):
    me.send(thing())
    db = sqlite3.connect(server.folder / "data" / "history.sqlite")
    for sql in ("DELETE FROM changes", "UPDATE changes SET what=''"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)
    assert "FAKE" not in "".join(r[0] for r in db.execute("SELECT what||ref FROM changes"))      # 글은 적지 않는다


def test_newer_file_is_not_opened(me, server):
    server.stop()
    db = sqlite3.connect(server.folder / "data" / "history.sqlite")
    db.execute("PRAGMA user_version=99")
    db.close()
    assert "더 새로운 판" in server.cmd("people", ok=False)


def test_people_commands(server):
    server.person("FAKE-가")
    assert "이미 있습니다" in server.cmd("add", "fake-가", ok=False) and "없습니다" in server.cmd("disable", "FAKE-없음", ok=False)
    link = re.search(r"http\S+/join/\S+", server.cmd("invite", "FAKE-가"))[0]
    assert httpx.post(link, data={"password": PW, "again": "x"}).status_code == 400 and httpx.post(link, data={"password": "짧음", "again": "짧음"}).status_code == 400
    assert httpx.post(link, data={"password": PW, "again": PW}).status_code == 303 and httpx.get(link).status_code == 410
    for n in range(9):
        server.cmd("add", f"FAKE-{n}")
    assert "10명까지" in server.cmd("add", "FAKE-넘침", ok=False) and server.cmd("people").count("켜짐") == 10
    server.cmd("health")


def test_half_an_https_setting_does_not_start(tmp_path):
    s = Server(tmp_path, TK_TLS_CERT="/x.pem")
    assert "TK_BASE_URL 도 https" in s.cmd("serve", ok=False)


@pytest.mark.skipif(not shutil.which("openssl"), reason="openssl 이 필요")
def test_https(tmp_path):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=FAKE", "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
    s = Server(tmp_path)
    s.url = s.url.replace("http://", "https://")
    s.env |= {"TK_BASE_URL": s.url, "TK_TLS_CERT": str(cert), "TK_TLS_KEY": str(key)}
    s.p = subprocess.Popen([sys.executable, "-m", "history_server", "serve"], env=s.env, cwd=ROOT, stdout=s.log.open("ab"), stderr=subprocess.STDOUT)
    try:
        web = httpx.Client(base_url=s.url, verify=ssl.create_default_context(cafile=str(cert)), timeout=30)

        def up():
            try:
                return web.get("/healthz").text == "ok"
            except httpx.TransportError:
                return False
        until(up)
        s.cmd("health")
        for name in ("FAKE-가", "FAKE-나"):                       # 둘이어도 HTTPS 면 받는다
            assert web.post(re.search(r"http\S+/join/\S+", s.cmd("add", name))[0], data={"password": PW, "again": PW}).status_code == 303
        r = web.post("/login", data={"name": "FAKE-가", "password": PW})
        assert r.status_code == 303 and "secure" in r.headers["set-cookie"].lower() and "HTTPS" not in web.get("/").text
    finally:
        s.stop()


def test_mask_is_the_same_file_on_both_sides():
    assert (ROOT / "history_server" / "mask.py").read_bytes() == (ROOT.parent / "tool" / "src" / "share_info" / "mask.py").read_bytes()


def test_the_list_for_docker_matches_the_lock():
    have = {x.split("==")[0] for x in (ROOT / "requirements.txt").read_text().splitlines() if "==" in x and not x.startswith(" ")}
    assert "httpx" not in have and {"starlette", "uvicorn", "jinja2", "python-multipart"} <= have and Path(ROOT / "uv.lock").exists()
