"""실제 서버를 띄우고 HTTP 로 붙어 시험한다. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import hashlib
import os
import re
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fake_azure import Azure

ROOT = Path(__file__).resolve().parents[1]
PW = "fake-Password-1"
KEY = hashlib.sha256(b"FAKE repo").hexdigest()
# 서버가 밖으로 붙으려 하면 적는다 (이름 찾기 포함)
GUARD = ("import sys,os\ndef h(e,a):\n    if e=='socket.connect' and str(a[1][1:2])!='('+os.environ.get('TK_FAKE_AZURE','x')+',)' or e=='socket.getaddrinfo' and a[0] not in ('127.0.0.1','0.0.0.0','localhost',None):\n"
         "        open(os.environ['TK_NET_LOG'],'a').write(repr((e,a[1:] if e=='socket.connect' else a[0]))+'\\n')\nsys.addaudithook(h)\nfrom history_server.__main__ import main\nsys.exit(main())\n")


def at(**ago: float) -> str:
    return (datetime.now(UTC) - timedelta(**ago)).isoformat(timespec="milliseconds")


def thing(kind: str = "decision", text: str = "FAKE 저장은 파일로 한다", **kw: object) -> dict:
    return {"kind": kind, "text": text, "why": "", "files": [], "said": False, "why_said": False, "at": at(minutes=5), **kw}


def pack(*items: dict, n: int = 1, key: str = KEY, **kw: object) -> dict:
    """PC 가 보내는 세션 하나."""
    return {"project": key, "session": hashlib.sha256(f"FAKE {n}".encode()).hexdigest(), "tool": "claude-code", "title": f"FAKE 세션 {n}", "started": at(minutes=30), "ended": at(minutes=1), "items": list(items),
            "commits": [], "checks": [], "files": [], **kw}


class Server:
    def __init__(self, folder: Path, **env: str) -> None:
        self.folder = folder
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url, self.net, self.log = f"http://127.0.0.1:{self.port}", folder / "net.log", folder / "server.log"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("AZURE_OPENAI")}, "TK_DATA": str(folder / "data"), "TK_PORT": str(self.port), "TK_BASE_URL": self.url, "TK_HOST": "0.0.0.0", "TK_NET_LOG": str(self.net), "PYTHONPATH": str(ROOT), **env}
        self.p: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.p = subprocess.Popen([sys.executable, "-c", GUARD, "serve"], env=self.env, cwd=ROOT, stdout=self.log.open("ab"), stderr=subprocess.STDOUT)
        for _ in range(200):
            try:
                if httpx.get(self.url + "/healthz").text == "ok":
                    return
            except httpx.TransportError:
                time.sleep(0.05)
        raise RuntimeError(self.log.read_text())

    def stop(self, hard: bool = False) -> None:
        if self.p:
            self.p.kill() if hard else self.p.terminate()
            self.p.wait(15)
            self.p = None

    def cmd(self, *args: str, stdin: str = "", ok: bool = True) -> str:
        r = subprocess.run([sys.executable, "-m", "history_server", *args], env=self.env, cwd=ROOT, input=stdin, capture_output=True, text=True, timeout=60)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return r.stdout + r.stderr

    def person(self, name: str) -> Person:
        link = re.search(r"http\S+/join/\S+", self.cmd("add", name))[0]
        assert httpx.post(link, data={"password": PW, "again": PW}, timeout=30).status_code == 303
        return Person(self, name)

    def stored(self) -> bytes:
        """저장 파일들에 든 것 전부 (WAL 포함)와 서버 로그."""
        return b"".join(p.read_bytes() for p in (self.folder / "data").rglob("*") if p.is_file()) + self.log.read_bytes()


class Person:
    def __init__(self, server: Server, name: str) -> None:
        self.server, self.name = server, name
        self.web = httpx.Client(timeout=30, base_url=server.url)
        r = self.web.post("/login", data={"name": name, "password": PW})
        assert r.status_code == 303, r.text
        self.token = self.new_token("fake-pc")

    def csrf(self) -> str:
        return re.search(r'name="csrf" value="([^"]+)"', self.web.get("/me").text)[1]

    def post(self, path: str, **data: object) -> httpx.Response:
        return self.web.post(path, data={"csrf": self.csrf(), **data})

    def do(self, path: str, do: str, **data: object) -> None:
        r = self.post(path, do=do, **data)
        assert r.status_code == 303, r.text

    def new_token(self, label: str) -> str:
        return re.search(r"tkmcp_[\w\-]+", self.post("/me", label=label, days=90).text)[0]

    def page(self, path: str, status: int = 200) -> str:
        r = self.web.get(path)
        assert r.status_code == status, r.text[-500:]
        return r.text

    def raw(self, call: str, token: str | None = None, **body: object) -> httpx.Response:
        return httpx.post(f"{self.server.url}/api/{call}", json=body, headers={"Authorization": f"Bearer {token or self.token}"}, timeout=30)

    def api(self, call: str, **body: object) -> dict:
        r = self.raw(call, **body)
        assert r.status_code == 200, r.text
        return r.json()

    def refused(self, call: str, **body: object) -> str:
        r = self.raw(call, **body)
        assert r.status_code == 409, r.text
        return r.json()["error"]

    def turn_on(self, key: str = KEY, name: str = "FAKE 프로젝트") -> int:
        return self.api("project", project=key, name=name)["id"]

    def send(self, *items: dict, **kw: object) -> int:
        return int(self.api("session", **pack(*items, **kw))["id"][2:])

    def texts(self, key: str = KEY) -> list[str]:
        return [x["text"] for x in self.api("brief", project=key)["items"]]

    def item(self, text: str) -> int:
        return int(next(x["id"] for x in self.api("find", q=text)["items"] if x["text"] == text)[2:])


def until(ok, secs: float = 20):
    for _ in range(int(secs * 20)):
        if got := ok():
            return got
        time.sleep(0.05)
    raise AssertionError("기다렸지만 되지 않음")


@pytest.fixture
def server(tmp_path):
    s = Server(tmp_path)
    s.start()
    yield s
    s.stop()
    assert not s.net.exists(), s.net.read_text()               # 어느 시험에서도 서버가 밖으로 나가지 않았다


@pytest.fixture
def azure():
    a = Azure()
    yield a
    a.close()


@pytest.fixture
def smart(tmp_path, azure):
    """위키를 쓰는 서버."""
    s = Server(tmp_path, **azure.env)
    s.start()
    yield s
    s.stop()
    assert not s.net.exists(), s.net.read_text()


@pytest.fixture
def me(server):
    p = server.person("FAKE-가")
    p.pid = p.turn_on()
    return p


@pytest.fixture
def two(server, me):
    """둘 다 같은 프로젝트의 구성원."""
    b = server.person("FAKE-나")
    b.pid = me.pid
    me.do(f"/p/{me.pid}/set", "add", person=2)
    return me, b
