"""Azure OpenAI 부르기. 이 서버에서 AI 를 부르는 곳은 여기뿐이다 (v1 Responses API, 표준 라이브러리만).

키는 서버의 .env 에만 있다. 보낸 글과 받은 글은 어디에도 적지 않고, 오류에도 넣지 않는다.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from typing import Any, Protocol
from urllib.parse import urlsplit

KEYS = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT_SUMMARY")
HOSTS = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com", ".azure-api.net")
WAIT = 240


MOST_OUT = 25_000
PER_SEC = 100                    # 사용량을 못 받은 호출의 출력을 어림할 때, 1초에 만들었다고 치는 토큰
# 설정이나 서버 탓이 아니라 보낸 글 때문에 거절된 것. 같은 글은 다시 보내도 또 거절된다
OF_TEXT = {"content_filter", "ResponsibleAIPolicyViolation", "content_policy_violation", "context_length_exceeded", "string_above_max_length", "invalid_prompt"}


class NotNow(Exception):
    """지금은 안 되는 것. PC 가 두었다가 다시 보낸다."""

    def __init__(self, why: str, until: str = "", stuck: bool = False) -> None:
        super().__init__(why)
        self.until = until                  # 이때까지는 다시 보내도 안 된다
        self.stuck = stuck                  # 이 글은 다시 보내도 안 될 것 같다. PC 는 몇 번만 더 해 보고 그만둔다


@dataclass(frozen=True)
class Spent:
    """부른 한 번에 쓴 토큰. 글은 넣지 않는다."""
    deployment: str
    outcome: str = "ok"                     # ok 답을 받음 · cut 답이 끝나지 않음 · odd 답이 정한 모양이 아님 · refused 거절 · lost 답을 못 받음
    input: int = 0                          # 캐시된 것까지
    cached: int = 0
    output: int = 0                         # 보이지 않는 추론까지
    reasoning: int = 0
    guessed: bool = False                   # 사용량을 받지 못해 글 길이로 어림함
    secs: float = 0


class Meter(Protocol):
    def before(self) -> None: ...
    def after(self, s: Spent) -> None: ...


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


def _tokens(usage: Any, s: Spent) -> Spent:
    """답에 온 사용량. 모양이 다르면 어림한 것을 그대로 둔다."""
    def n(d: Any, k: str) -> int:
        v = d.get(k) if isinstance(d, dict) else None
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    if not n(usage, "input_tokens"):
        return s
    got = replace(s, input=n(usage, "input_tokens"), output=n(usage, "output_tokens"), reasoning=n(usage.get("output_tokens_details"), "reasoning_tokens"), guessed=False)
    return replace(got, cached=min(n(usage.get("input_tokens_details"), "cached_tokens"), got.input))


def ask(instructions: str, text: str, schema: dict[str, Any], name: str, meter: Meter) -> dict[str, Any]:
    if p := problem():
        raise NotNow(p)
    meter.before()
    body = {"model": os.environ["AZURE_OPENAI_DEPLOYMENT_SUMMARY"], "instructions": instructions, "input": text, "store": False, "max_output_tokens": MOST_OUT,
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}}}
    req = urllib.request.Request(_url(), json.dumps(body).encode(), {"Content-Type": "application/json", "api-key": os.environ["AZURE_OPENAI_API_KEY"]})
    spent, t0 = Spent(str(body["model"]), input=(len(instructions) + len(text) + 1) // 2, guessed=True), time.monotonic()

    def done(s: Spent, outcome: str) -> None:
        secs = time.monotonic() - t0
        meter.after(replace(s, outcome=outcome, secs=secs, output=min(MOST_OUT, int(secs * PER_SEC)) if s.guessed else s.output))

    try:
        with urllib.request.build_opener(_Stay).open(req, timeout=WAIT) as r:
            d = json.loads(r.read(8 << 20))
    except urllib.error.HTTPError as e:
        code = ""
        try:                                                       # 오류 글에는 보낸 글이 섞일 수 있어 정해진 코드 이름만 꺼낸다
            code = str(json.loads(e.read(1 << 16))["error"]["code"])
        except (ValueError, KeyError, TypeError, OSError):
            pass
        # 시간이 넘었거나 서버 쪽 오류면 Azure 는 이미 읽고 만들었을 수 있다. 0 으로 치면 한도가 샌다
        done(*((spent, "lost") if e.code == 408 or e.code >= 500 else (Spent(spent.deployment), "refused")))
        raise NotNow(f"Azure 가 거절했습니다 (HTTP {e.code}{' ' + code if re.fullmatch(r'[A-Za-z_]{1,40}', code) else ''}).", stuck=e.code in (400, 413) and (e.code == 413 or code in OF_TEXT)) from None
    except (OSError, ValueError, http.client.HTTPException) as e:
        if not isinstance(e, urllib.error.URLError):              # 보낸 뒤에 끊겼다. Azure 는 이미 읽었을 수 있다
            done(spent, "lost")
        raise NotNow(f"Azure 에 연결하지 못했습니다 ({type(e).__name__}).") from None
    d = d if isinstance(d, dict) else {}
    spent = _tokens(d.get("usage"), spent)
    status = str(d.get("status") or "")
    if status not in ("", "completed"):
        done(spent, "cut")
        raise NotNow(f"Azure 의 답이 끝나지 않았습니다 (상태 {status if re.fullmatch(r'[a-z_]{1,30}', status) else '모름'}).", stuck=status == "incomplete")
    try:
        got = json.loads("".join(str(c.get("text") or "") for o in d.get("output") or [] if o.get("type") == "message" for c in o.get("content") or [] if c.get("type") == "output_text"))
    except (ValueError, AttributeError, TypeError):
        got = None
    done(spent, "ok" if isinstance(got, dict) else "odd")
    if not isinstance(got, dict):
        raise NotNow("Azure 의 답이 정한 모양이 아닙니다.", stuck=True)
    return got
