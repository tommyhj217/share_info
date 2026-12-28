"""Azure OpenAI 부르기. 이 서버에서 AI 를 부르는 곳은 여기뿐이다 (v1 Responses API, 표준 라이브러리만).

키는 서버의 .env 에만 있다. 보낸 글과 받은 글은 어디에도 적지 않고, 오류에도 넣지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

KEYS = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT_SUMMARY")
HOSTS = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com", ".azure-api.net")
WAIT = 240


class NotNow(Exception):
    """지금은 안 되는 것. PC 가 두었다가 다시 보낸다."""


def missing() -> list[str]:
    return [k for k in KEYS if not os.environ.get(k)]


def problem() -> str:
    """켤 때와 화면에서 보여 줄 설정 문제. 값은 넣지 않는다."""
    if m := missing():
        return f"서버의 .env 에 {', '.join(m)} 이(가) 비어 있어 세션을 요약하지 않습니다."
    return "" if _url() else "AZURE_OPENAI_ENDPOINT 가 Azure 주소(https)가 아니라 부르지 않습니다. 회사 게이트웨이를 거친다면 AZURE_OPENAI_HOST 에 그 호스트 이름을 적어 주세요."


def _url() -> str:
    """Azure 가 아닌 곳으로는 보내지 않는다. 다른 이름의 게이트웨이는 관리자가 AZURE_OPENAI_HOST 로 정한 하나만."""
    base = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/")
    u, extra = urlsplit(base), os.environ.get("AZURE_OPENAI_HOST", "").strip().lower()
    host = (u.hostname or "").lower()
    ok = u.scheme == "https" and (host.endswith(HOSTS) or bool(extra) and host == extra) or u.scheme == "http" and host in ("127.0.0.1", "localhost") and host == extra
    return (base if base.endswith("/openai/v1") else base + "/openai/v1") + "/responses" if ok else ""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:         # 다른 곳으로 보내라고 해도 키와 글을 들고 따라가지 않는다
        return None


def ask(instructions: str, text: str, schema: dict[str, Any], name: str) -> dict[str, Any]:
    if p := problem():
        raise NotNow(p)
    body = {"model": os.environ["AZURE_OPENAI_DEPLOYMENT_SUMMARY"], "instructions": instructions, "input": text, "store": False, "max_output_tokens": 25000,
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}}}
    req = urllib.request.Request(_url(), json.dumps(body).encode(), {"Content-Type": "application/json", "api-key": os.environ["AZURE_OPENAI_API_KEY"]})
    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=WAIT) as r:
            d = json.loads(r.read(8 << 20))
    except urllib.error.HTTPError as e:
        code = ""
        try:                                                       # 오류 글에는 보낸 글이 섞일 수 있어 정해진 코드 이름만 꺼낸다
            code = str(json.loads(e.read(1 << 16))["error"]["code"])
        except (ValueError, KeyError, TypeError, OSError):
            pass
        raise NotNow(f"Azure 가 거절했습니다 (HTTP {e.code}{' ' + code if re.fullmatch(r'[A-Za-z_]{1,40}', code) else ''}).") from None
    except (OSError, ValueError) as e:
        raise NotNow(f"Azure 에 연결하지 못했습니다 ({type(e).__name__}).") from None
    status = str(d.get("status") or "")
    if status not in ("", "completed"):
        raise NotNow(f"Azure 의 답이 끝나지 않았습니다 (상태 {status if re.fullmatch(r'[a-z_]{1,30}', status) else '모름'}).")
    out = "".join(str(c.get("text") or "") for o in d.get("output") or [] if o.get("type") == "message" for c in o.get("content") or [] if c.get("type") == "output_text")
    try:
        got = json.loads(out)
    except ValueError:
        got = None
    if not isinstance(got, dict):
        raise NotNow("Azure 의 답이 정한 모양이 아닙니다.")
    return got
