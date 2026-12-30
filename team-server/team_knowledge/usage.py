"""AI 를 얼마나 썼나. 부를 때마다 토큰 수만 적고, 하루 한도에 닿으면 다음 날까지 부르지 않는다.

- 보낸 글과 받은 글은 적지 않는다. 언제, 누구의 무엇(세션 요약·digest), 배포 이름, 토큰 수, 어떻게 끝났는지만.
- 답을 못 받았거나 사용량이 안 온 호출은 '어림' 이다. 보낸 글은 두 글자를 한 토큰으로, 만든 글은 기다린 시간으로 친다. 모르는 것을 0 으로 치면 한도가 새기 때문이다.
- 하루는 한국 시각 자정에 바뀐다 ('오늘' 화면과 같다).
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta
from typing import Any

from .azure import NotNow, Spent
from .backup import KST
from .store import Actor, Store, stamp

DEFAULT = 3_000_000
KINDS = {"session": "세션 요약", "digest": "digest"}


def _number(key: str, whole: bool = False) -> float | None:
    raw = os.environ.get(key, "").replace(",", "").replace("_", "").strip()
    if not raw:
        return None
    try:
        n = float(raw)
    except ValueError:
        n = -1
    if not 0 <= n < 1e15 or whole and n != int(n):
        raise ValueError(f"{key} 를 읽지 못했습니다. 0 이상의 {'정수' if whole else '수'}로 적어 주세요.")
    return n


def limit() -> int:
    """0 이면 한도 없음."""
    n = _number("TK_AI_DAILY_TOKENS", whole=True)
    return DEFAULT if n is None else int(n)


def prices() -> tuple[float, float, float] | None:
    """토큰 백만 개의 값 (입력, 캐시된 입력, 출력). 관리자가 적었을 때만 돈으로 보여 준다."""
    a, b, c = (_number(f"TK_AI_PRICE_{k}") for k in ("IN", "CACHED", "OUT"))
    if a is None or c is None:
        if (a, b, c) != (None, None, None):
            raise ValueError("돈으로 보려면 TK_AI_PRICE_IN 과 TK_AI_PRICE_OUT 을 함께 적어 주세요. 안 볼 거면 둘 다 비웁니다.")
        return None
    return a, a if b is None else b, c


def setting_problem() -> str:
    try:
        limit()
        prices()
    except ValueError as e:
        return str(e)
    return ""


def summaries() -> bool:
    """대화를 받아 AI 로 요약하는 기능을 서버에서 켰나. 처음에는 꺼져 있다."""
    return os.environ.get("TK_AI_SUMMARY", "").strip().lower() in ("1", "on", "true", "yes")


def _midnight(days: int = 0) -> str:
    return stamp(datetime.combine(datetime.now(KST).date() + timedelta(days=days), time(), KST))


def today(store: Store) -> int:
    with store.read() as db:
        return int(db.execute("SELECT coalesce(sum(input+output),0) FROM ai_calls WHERE at>=?", (_midnight(),)).fetchone()[0])


def reached(store: Store) -> str:
    """오늘 더 부르지 않는 까닭. 아직이면 빈 글."""
    most = limit()
    used = today(store) if most else 0
    return f"오늘 쓴 AI 토큰이 하루 한도에 닿아 새로 요약하지 않습니다 ({used:,} / {most:,}). 기다리는 세션은 자정이 지나면 이어서 요약합니다." if most and used >= most else ""


class Meter:
    """한 요청이 AI 를 부르기 전에 한도를 보고, 부른 뒤에 쓴 것을 적는다."""

    def __init__(self, store: Store, who: Actor, kind: str) -> None:
        self.store, self.member, self.kind = store, who.member, kind

    def before(self) -> None:
        if why := reached(self.store):
            raise NotNow(why, until=_midnight(1))

    def after(self, s: Spent) -> None:
        with self.store.write() as db:
            db.execute("INSERT INTO ai_calls(at,member,kind,deployment,outcome,input,cached,output,reasoning,guessed,secs) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (stamp(), self.member, self.kind, s.deployment[:200], s.outcome, s.input, s.cached, s.output, s.reasoning, int(s.guessed), round(s.secs, 1)))


def days(store: Store, who: Actor | None = None, most: int = 30) -> list[dict[str, Any]]:
    """날마다 쓴 것, 새것부터. 팀 전체의 합과 내 것만 준다. 누가 얼마나 썼는지는 서로 보이지 않는다."""
    with store.read() as db:
        rows = db.execute("SELECT date(at,'+9 hours') AS day, count(*) AS calls, sum(outcome<>'ok') AS bad, sum(guessed) AS guessed, sum(input) AS input, sum(cached) AS cached, sum(output) AS output, "
                          "sum(CASE WHEN member=? THEN input+output ELSE 0 END) AS mine FROM ai_calls WHERE at>=? GROUP BY day ORDER BY day DESC", (who.member if who else None, _midnight(1 - most))).fetchall()
    p = prices()
    return [{**dict(r), "total": r["input"] + r["output"], "cost": None if not p else ((r["input"] - r["cached"]) * p[0] + r["cached"] * p[1] + r["output"] * p[2]) / 1e6} for r in rows]


def total(store: Store) -> str:
    ds = days(store)
    return f"호출 {sum(d['calls'] for d in ds)}번, 입력 {sum(d['input'] for d in ds):,}, 출력 {sum(d['output'] for d in ds):,}"


def page(store: Store, who: Actor | None = None) -> dict[str, Any]:
    return {"today": today(store), "limit": limit(), "days": days(store, who), "priced": prices() is not None}


def text(store: Store) -> str:
    """서버 명령 `usage` 의 글."""
    got = page(store)
    out = [f"오늘 {got['today']:,} 토큰 / 하루 한도 {got['limit']:,}" if got["limit"] else f"오늘 {got['today']:,} 토큰 (한도 없음)"]
    for d in got["days"]:
        out.append(f"{d['day']}\t호출 {d['calls']}번\t입력 {d['input']:,} (캐시 {d['cached']:,})\t출력 {d['output']:,}" + (f"\t약 ${d['cost']:.2f}" if d["cost"] is not None else "")
                   + (f"\t요약하지 못한 호출 {d['bad']}번" if d["bad"] else "") + (f"\t사용량을 몰라 어림한 호출 {d['guessed']}번" if d["guessed"] else ""))
    return "\n".join(out)
