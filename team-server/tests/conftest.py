"""실제 서버를 띄우고 HTTP 로 붙어 시험한다. 이름과 글은 모두 FAKE."""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx2 as httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fake_azure import Azure  # noqa: E402

from team_knowledge import azure  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PW = "fake-Password-1"
# 서버가 밖으로 붙으려 하면 적는다 (이름 찾기 포함)
GUARD = ("import sys,os\ndef h(e,a):\n    if e=='socket.connect' and a[1][:2]!=('127.0.0.1',int(os.environ.get('TK_FAKE_AZURE') or 0)) or e=='socket.getaddrinfo' and a[0] not in ('127.0.0.1','0.0.0.0','localhost',None):\n"
         "        open(os.environ['TK_NET_LOG'],'a').write(repr((e,a[1:] if e=='socket.connect' else a[0]))+'\\n')\nsys.addaudithook(h)\n"
         "from team_knowledge.__main__ import main\nfor f in os.environ.get('TK_TEST_WITH','').split(';'):\n    f and exec(open(f,encoding='utf-8').read(),{'__name__':f})\nsys.exit(main())\n")


class Server:
    def __init__(self, folder: Path, together: bool = False, talk: bool = True, **env: str) -> None:
        """talk: 요약을 켠 서버에서 새 프로젝트의 요약도 켠다 (tests/talk.py). together: 프로젝트가 생길 때마다 팀원 모두를 사람이 구성원으로 더해 둔 팀. 권한이 아니라 다른 기능을 보는 시험이 쓴다 (tests/together.py)."""
        self.folder, self.together = folder, together
        env["TK_TEST_WITH"] = ";".join(str(Path(__file__).with_name(f)) for f, on in (("talk.py", talk and env.get("TK_AI_SUMMARY")), ("together.py", together)) if on)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        host = os.environ.get("TK_TEST_HOST", "127.0.0.1")     # 이 컴퓨터의 다른 주소로도 시험할 수 있게
        self.url = f"http://{host}:{self.port}"
        self.net = folder / "net.log"
        self.log = folder / "server.log"
        self.env = {**os.environ, "TK_DATA": str(folder / "data"), "TK_PORT": str(self.port), "TK_BASE_URL": self.url, "TK_HOST": "0.0.0.0", "TK_NET_LOG": str(self.net), "PYTHONPATH": str(ROOT), **{k: "" for k in azure.KEYS}, **env}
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
        r = subprocess.run([sys.executable, "-m", "team_knowledge", *args], env=self.env, cwd=ROOT, input=stdin, capture_output=True, text=True, timeout=60)
        assert (r.returncode == 0) is ok, r.stdout + r.stderr
        return r.stdout + r.stderr

    def person(self, name: str) -> "Person":
        link = re.search(r"http\S+/join/\S+", self.cmd("add", name))[0]
        c = httpx.Client(timeout=30, base_url=self.url)
        assert c.post(link, data={"password": PW, "again": PW}).status_code == 303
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
        self.token = self.new_token("fake-cli")

    def csrf(self) -> str:
        return re.search(r'name="csrf" value="([^"]+)"', self.web.get("/me").text)[1]

    def post(self, path: str, **data: object) -> httpx.Response:
        return self.web.post(path, data={"csrf": self.csrf(), **data})

    def new_token(self, label: str) -> str:
        return re.search(r"tkmcp_[\w\-]+", self.post("/me", label=label, days=90).text)[0]

    def rpc(self, method: str, params: dict | None = None, token: str | None = None) -> httpx.Response:
        return httpx.post(self.server.url + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, timeout=30,
                          headers={"Authorization": f"Bearer {token or self.token}", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"})

    def raw(self, tool: str, **args: object) -> dict:
        r = self.rpc("tools/call", {"name": tool, "arguments": args})
        assert r.status_code == 200, r.text
        return r.json()["result"]

    def call(self, tool: str, **args: object) -> dict:
        r = self.raw(tool, **args)
        assert not r.get("isError"), r
        return json.loads(r["content"][0]["text"])["data"]

    def refused(self, tool: str, **args: object) -> str:
        r = self.raw(tool, **args)
        assert r["isError"], r
        return json.loads(r["content"][0]["text"])["error"]

    def know(self, topic: str, body: str = "FAKE 본문", ok: bool = False, **kw: object) -> dict:
        got = self.call("knowledge_propose", **{"scope": "common", "topic": topic, "summary": f"FAKE {topic} 요약", "body": body, **kw})
        if ok:
            assert self.decide(got["id"], got["revision"]).status_code == 303
        return got

    def decide(self, kid: str, revision: int, do: str = "approve", **kw: object) -> httpx.Response:
        return self.post(f"/k/{kid[2:]}/decide", revision=revision, do=do, **kw)

    def hand(self, summary: str = "FAKE 인계", **kw: object) -> dict:
        if self.server.together and "project" not in kw:          # 함께 보려면 프로젝트가 있어야 한다. 이어진 할 일에 프로젝트가 있으면 그것을 따른다
            kw["project"] = "" if kw.get("task") and self.call("task_read", id=kw["task"])["project"] else "FAKE-함께"
        return self.call("handover_post", **{"summary": summary, "goal": "FAKE 목표", "done": "FAKE 한 일", "failed": "FAKE 실패", "decided": "FAKE 정한 것", "remaining": "FAKE 남은 일", **kw})


def pytest_configure(config):
    config.addinivalue_line("markers", "together: 팀원 모두가 구성원인 프로젝트로 시험한다")


def everyone(request) -> bool:
    return bool(request.node.get_closest_marker("together"))


@pytest.fixture
def server(tmp_path, request):
    s = Server(tmp_path, everyone(request))
    s.start()
    yield s
    s.stop()
    assert not s.net.exists(), s.net.read_text()               # 어느 시험에서도 서버가 밖으로 나가지 않았다


@pytest.fixture
def two(server):
    return server.person("FAKE-가"), server.person("FAKE-나")


@pytest.fixture
def fake():
    a = Azure()
    yield a
    a.close()


@pytest.fixture
def team(tmp_path, fake, request):
    """가짜 Azure 를 붙이고 대화 요약을 켠 서버와 두 사람."""
    s = Server(tmp_path, everyone(request), **fake.env, TK_FAKE_AZURE=str(fake.port))
    s.start()
    yield s, s.person("FAKE-가"), s.person("FAKE-나")
    s.stop()
    assert not s.net.exists(), s.net.read_text()               # 가짜 Azure 말고는 어디로도 나가지 않았다
