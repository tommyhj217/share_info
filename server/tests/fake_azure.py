"""가짜 Azure OpenAI. 실제 API 가 거절하는 모양은 똑같이 거절하고, 요점을 거의 그대로 옮긴 위키를 답한다.

    python tests/fake_azure.py 9900
"""
from __future__ import annotations

import json
import re
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PAGE = {"정한 것": "decisions", "안 된 것": "failed", "지식": "rules", "남은 일": "left", "막힘": "left"}


def points(text: str) -> list[tuple[str, str, str, str]]:
    """(번호, 종류, 글, 이유)"""
    return [(m[1], m[2], m[3], m[4] or "") for m in re.finditer(r"^\[(I-\d+)\] (.+?) · [\d-]+ · [^:]+: (.*?)(?: / 이유: (.*))?$", text, re.M)]


def write(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {k: [] for k in ("overview", "decisions", "failed", "rules", "left")}
    pts = points(text)
    for page in dict.fromkeys(PAGE.values()):
        lines = [{"text": f"{t}." + (f" 까닭은 {w} 이다." if w else ""), "refs": [r]} for r, k, t, w in pts if PAGE.get(k) == page]
        out[page] = [{"title": "", "lines": lines}] if lines else []
    if pts:
        out["overview"] = [{"title": "", "lines": [{"text": f"FAKE 개요: {pts[0][2]}", "refs": [pts[0][0]]}]}]
    return out


def bad_schema(s: Any) -> bool:
    """strict 모드가 요구하는 것: 모든 칸이 required, additionalProperties 는 false."""
    if s.get("type") == "object":
        return s.get("additionalProperties") is not False or sorted(s.get("required", [])) != sorted(s["properties"]) or any(map(bad_schema, s["properties"].values()))
    return s.get("type") == "array" and bad_schema(s["items"])


class Azure:
    def __init__(self, port: int = 0) -> None:
        me = self
        self.reply: Callable[[str], Any] = write                 # (상태, 답) 을 주면 그대로 보낸다
        self.seen: list[dict[str, Any]] = []
        self.paths: list[str] = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_POST(self) -> None:
                d = json.loads(self.rfile.read(int(self.headers["content-length"])))
                me.seen.append(d)
                me.paths.append(self.path)
                chat = self.path == "/openai/deployments/fake-deploy/chat/completions?api-version=2099-01-01"
                form = d["response_format"] if chat else d.get("text", {}).get("format", {})
                schema = form["json_schema"] if chat else form
                text = d["messages"][1]["content"] if chat else d.get("input")
                if not chat and self.path != "/openai/v1/responses":
                    out: tuple[int, Any] = (404, {"error": {"code": "not_found"}})
                elif self.headers.get("api-key") != "FAKE-azure-key":
                    out = (401, {"error": {"code": "invalid_api_key"}})
                elif not chat and d.get("store") is not False or form.get("type") != "json_schema" or schema.get("strict") is not True or bad_schema(schema["schema"]):
                    out = (400, {"error": {"code": "invalid_json_schema", "message": text}})
                else:
                    r = me.reply(text)
                    said = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
                    out = r if isinstance(r, tuple) else (200, {"choices": [{"finish_reason": "stop", "message": {"content": said}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 300}}) if chat else (200, {
                        "status": "completed", "usage": {"input_tokens": 1000, "output_tokens": 300}, "output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": [{"type": "output_text", "text": said}]}]})
                b = json.dumps(out[1], ensure_ascii=False).encode()
                self.send_response(out[0])
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def env(self) -> dict[str, str]:
        return {"AZURE_OPENAI_ENDPOINT": f"http://127.0.0.1:{self.port}", "AZURE_OPENAI_API_KEY": "FAKE-azure-key", "AZURE_OPENAI_DEPLOYMENT": "fake-deploy", "AZURE_OPENAI_HOST": "127.0.0.1",
                "TK_FAKE_AZURE": str(self.port), "TK_WIKI_QUIET": "0", "TK_WIKI_REST": "0"}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    a = Azure(int(sys.argv[1]))
    print("ready", flush=True)
    threading.Event().wait()
