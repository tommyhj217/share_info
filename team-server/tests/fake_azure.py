"""가짜 Azure OpenAI (v1 Responses API). 실제 API 가 거절하는 모양은 똑같이 거절한다.

    python fake_azure.py 9900 [기록 파일]

받은 글에서 정해진 말투만 찾아 답한다. 실제 모델이 결정을 잘 뽑는지는 이것으로 알 수 없다.
    사용자: "X 로 하자. 이유는 Y"  →  말한 결정과 이유
    AI: "X 로 할까요? 이유는 Y"  다음에 사용자: "응"  →  동의한 결정
    메모: "해 봤지만 안 됨: X. 까닭: Y (파일: a.py)"  →  안 된 시도
"""
from __future__ import annotations

import json
import re
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ROW = re.compile(r"^\[(\d+)\] (사용자가 고른 답|사용자|AI|메모|기록): (.*?)(?=^\[\d+\] |\n\n고친 파일: |\Z)", re.S | re.M)


def rows(text: str) -> list[tuple[int, str, str]]:
    return [(int(n), who, body.strip()) for n, who, body in ROW.findall(text)]


def files(text: str) -> list[str]:
    m = re.search(r"\n\n고친 파일: (.*)\Z", text, re.S)
    return m[1].split(", ") if m else []


def decision(**kw: Any) -> dict[str, Any]:
    return {"topic": "FAKE 주제", "what": "", "lines": [], "said_quote": "", "agreed_line": 0, "of": "", "why": "", "why_quote": "", "alternatives": [], "files": [], **kw}


def auto(text: str) -> dict[str, Any]:
    got, out, before = rows(text), [], (0, "", "")
    for n, who, body in got:
        m = re.search(r"([^.\n]{2,80}?(?:로|으로) 하자)\.?(?:\s*이유는 ([^.\n]+))?", body)
        if who == "사용자" and m:
            what = re.sub(r"(?:으)?로 하자$", "", m[1]).strip()
            out.append(decision(topic=what.split()[0], what=m[1], lines=[n], said_quote=m[1], why=(m[2] or "").strip(), why_quote=(m[2] or "").strip(), files=files(text)))
        a = re.search(r"([^.\n]{2,80}?(?:로|으로)) 할까요\?(?:\s*이유는 ([^.\n]+))?", before[2])
        if who.startswith("사용자") and before[1] == "AI" and a and not m:
            out.append(decision(topic=a[1].split()[0], what=a[1] + " 한다", lines=[before[0]], agreed_line=n, why=(a[2] or "").strip(), why_quote=(a[2] or "").strip(), files=files(text)))
        before = (n, who, body)
    first = next(((n, b) for n, w, b in got if w == "사용자"), (1, ""))
    item = lambda n, b: {"text": b[:200], "lines": [n]}  # noqa: E731
    notes = [{"what": m[1], "why": m[2] or "", "lines": [n], "files": (m[3] or "").split(", ")} for n, w, b in got if w == "메모" and (m := re.match(r"해 봤지만 안 됨: (.+?)(?:\. 까닭: (.+?))?(?: \(파일: (.+)\))?$", b))]
    return {"goal": item(first[0], first[1][:12]), "done": [item(n, b) for n, w, b in got if w == "기록" and "고침" in b][:3], "failed": [*notes, *({"what": b[:200], "why": "", "lines": [n], "files": []} for n, w, b in got if w == "기록" and "실패" in b)][:3], "remaining": [], "decisions": out}


def bad_schema(s: Any) -> str:
    """strict 모드가 요구하는 것: 모든 칸이 required, additionalProperties 는 false."""
    if s.get("type") == "object":
        if s.get("additionalProperties") is not False or sorted(s.get("required", [])) != sorted(s["properties"]):
            return "invalid_json_schema"
        return next(filter(None, map(bad_schema, s["properties"].values())), "")
    return bad_schema(s["items"]) if s.get("type") == "array" else ""


class Azure:
    def __init__(self, port: int = 0) -> None:
        me = self
        self.reply: Callable[[str], Any] = auto                  # 시험마다 바꿀 수 있다. (상태, 답) 을 주면 그대로 보낸다
        self.seen: list[dict[str, Any]] = []
        self.usage: Any = {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 200}, "output_tokens": 300, "output_tokens_details": {"reasoning_tokens": 100}, "total_tokens": 1300}

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_POST(self) -> None:
                d = json.loads(self.rfile.read(int(self.headers["content-length"])))
                me.seen.append(d)
                fmt = d.get("text", {}).get("format", {})
                if self.path != "/openai/v1/responses":
                    out: tuple[int, Any] = (404, {"error": {"code": "not_found", "message": "x"}})
                elif self.headers.get("api-key") != "FAKE-azure-key":
                    out = (401, {"error": {"code": "invalid_api_key", "message": "x"}})
                elif d.get("store") is not False or fmt.get("type") != "json_schema" or fmt.get("strict") is not True or bad_schema(fmt["schema"]):
                    out = (400, {"error": {"code": "invalid_json_schema", "message": d["input"]}})
                else:
                    r = me.reply(d["input"]) if fmt["name"] == "session" else {"lines": [{"text": b[:80], "lines": [n]} for n, _, b in rows(d["input"])[:3]]}
                    out = r if isinstance(r, tuple) else (200, {"status": "completed", "usage": me.usage, "output": [{"type": "reasoning", "summary": []},
                          {"type": "message", "content": [{"type": "output_text", "text": r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)}]}]})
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
        return {"AZURE_OPENAI_ENDPOINT": f"http://127.0.0.1:{self.port}", "AZURE_OPENAI_API_KEY": "FAKE-azure-key", "AZURE_OPENAI_DEPLOYMENT_SUMMARY": "fake-deploy", "AZURE_OPENAI_HOST": "127.0.0.1", "TK_AI_SUMMARY": "1"}

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    a = Azure(int(sys.argv[1]))
    print("ready", flush=True)
    threading.Event().wait()
