"""AI 를 얼마나 썼나. 부를 때마다 토큰 수만 적고, 하루 한도에 닿으면 다음 날(한국 시각)까지 부르지 않는다. 보낸 글과 받은 글은 적지 않는다.

답을 못 받았거나 사용량이 안 온 호출은 '어림' 으로 적는다. 모르는 것을 0 으로 치면 한도가 새기 때문이다.
"""
from __future__ import annotations

import os
from datetime import datetime, time, timedelta

from .azure import NotNow, Spent
from .backup import KST
from .store import Refused, Store, stamp

DEFAULT = 1_000_000


def number(key: str, default: int) -> int:
    raw = os.environ.get(key, "").replace(",", "").replace("_", "").strip()
    if raw and not (raw.isascii() and raw.isdigit()):
        raise Refused(f"{key} 를 읽지 못했습니다. 0 이상의 정수로 적어 주세요.")
    return int(raw) if raw else default


def _midnight(days: int = 0) -> str:
    return stamp(datetime.combine(datetime.now(KST).date() + timedelta(days=days), time(), KST))


def today(store: Store) -> int:
    with store.read() as db:
        return int(db.execute("SELECT coalesce(sum(input+output),0) FROM ai_calls WHERE at>=?", (_midnight(),)).fetchone()[0])


class Meter:
    """부르기 전에 한도를 보고, 부른 뒤에 쓴 것을 적는다."""

    def __init__(self, store: Store, project: int | None) -> None:
        self.store, self.project = store, project

    def before(self) -> None:
        most, used = number("TK_AI_DAILY_TOKENS", DEFAULT), today(self.store)
        if most and used >= most:
            raise NotNow(f"오늘 쓴 AI 토큰이 하루 한도에 닿아 위키를 새로 쓰지 않습니다 ({used:,} / {most:,}). 자정이 지나면 이어서 씁니다.", until=_midnight(1))

    def after(self, s: Spent) -> None:
        with self.store.write() as db:
            db.execute("INSERT INTO ai_calls(at,project,deployment,outcome,input,output,guessed,secs) VALUES(?,?,?,?,?,?,?,?)", (stamp(), self.project, s.deployment[:200], s.outcome, s.input, s.output, int(s.guessed), round(s.secs, 1)))


def text(store: Store) -> str:
    with store.read() as db:
        rows = db.execute("SELECT date(at,'+9 hours') AS day, count(*) AS n, sum(outcome<>'ok') AS bad, sum(input) AS input, sum(output) AS output FROM ai_calls WHERE at>=? GROUP BY day ORDER BY day DESC", (_midnight(-29),)).fetchall()
    most = number("TK_AI_DAILY_TOKENS", DEFAULT)
    return "\n".join([f"오늘 쓴 토큰 {today(store):,} / 하루 한도 {f'{most:,}' if most else '없음'}", *(f"{r['day']}\t호출 {r['n']}번\t입력 {r['input']:,}\t출력 {r['output']:,}" + (f"\t안 된 호출 {r['bad']}번" if r["bad"] else "") for r in rows)])
