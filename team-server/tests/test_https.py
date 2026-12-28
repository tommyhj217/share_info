"""HTTPS 로 켰을 때: 웹, MCP, PC 쪽 도구가 붙고, 믿지 않는 인증서에는 붙지 않는다. 인증서는 이 시험이 만든 FAKE."""
import os
import re
import shutil
import ssl
import subprocess
import sys
import time

import httpx2 as httpx
import pytest
from conftest import PW, ROOT, Server

pytestmark = pytest.mark.skipif(not shutil.which("openssl"), reason="openssl 이 필요")


def test_https(tmp_path, fake):
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=FAKE", "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
    s = Server(tmp_path, **fake.env, TK_FAKE_AZURE=str(fake.port))
    s.url = s.url.replace("http://", "https://")
    s.env |= {"TK_BASE_URL": s.url, "TK_TLS_CERT": str(cert), "TK_TLS_KEY": str(key)}
    s.p = subprocess.Popen([sys.executable, "-m", "team_knowledge", "serve"], env=s.env, cwd=ROOT, stdout=s.log.open("ab"), stderr=subprocess.STDOUT)
    try:
        web = httpx.Client(base_url=s.url, verify=ssl.create_default_context(cafile=str(cert)), timeout=30)
        for _ in range(100):
            try:
                assert web.get("/healthz").text == "ok"
                break
            except httpx.TransportError:
                time.sleep(0.1)
        s.cmd("health")
        for name in ("FAKE-가", "FAKE-나"):                       # 둘이어도 HTTPS 면 세션을 받는다
            r = web.post(re.search(r"http\S+/join/\S+", s.cmd("add", name))[0], data={"password": PW, "again": PW})
            assert r.status_code == 303
        r = web.post("/login", data={"name": "FAKE-가", "password": PW})
        assert r.status_code == 303 and "secure" in r.headers["set-cookie"].lower()
        csrf = re.search(r'name="csrf" value="([^"]+)"', web.get("/me").text)[1]
        token = re.search(r"tkmcp_[\w\-]+", web.post("/me", data={"csrf": csrf, "label": "fake", "days": 90}).text)[0]
        assert web.get("/api/hello", headers={"Authorization": f"Bearer {token}"}).json()["problem"] == ""
        code = f"from share_info import team\nfrom share_info.store import Refused\ntry:\n    print(team.connect({s.url!r}, {token!r}))\nexcept Refused as ex:\n    print('거절', ex)"
        go = lambda **env: subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT.parent / "src"), "SHARE_INFO_HOME": str(tmp_path / "home"), "PYTHONUTF8": "1", **env}).stdout  # noqa: E731
        assert "거절" in go() and not (tmp_path / "home" / "server.json").exists()
        out = go(SSL_CERT_FILE=str(cert))
        assert "연결했습니다" in out and "주의" not in out
    finally:
        s.stop()


def test_half_an_https_setting_does_not_start(tmp_path):
    s = Server(tmp_path)
    s.env["TK_TLS_CERT"] = "/x.pem"
    assert "TK_BASE_URL 도 https" in s.cmd("serve", ok=False)
