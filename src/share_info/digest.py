"""긴 작업 이력을 사람이 읽을 요약으로 (선택). 팀 서버를 거쳐 사내 Azure OpenAI 가 만든다.

이 컴퓨터에는 Azure 키를 두지 않는다. 보내는 줄은 비밀값과 개인정보를 가린 이력이고, 서버는 요약만 돌려주고 아무것도 저장하지 않는다.
상태·완료 판단에는 쓰지 않는다. 근거 번호가 없거나 근거에 없는 숫자가 든 줄은 서버가 버린다.
"""
from __future__ import annotations

from . import brief, team
from .store import Project, Refused


def make(prj: Project, tid: int) -> tuple[list[str], int]:
    """(근거 번호를 붙인 줄, 버린 줄 수)."""
    hide = team.masker(prj)
    rows = [hide(x) for x in brief.history(prj, tid, 120).splitlines()]
    try:
        got = team.call("/api/digest", {"lines": [{"who": "N", "text": x[:4000]} for x in rows]}, timeout=300)
    except team.Later as ex:
        raise Refused(str(ex)) from None
    return [f"{x['text']} [{','.join(str(n) for n in x['lines'])}]" for x in got.get("lines") or []], int(got.get("dropped") or 0)
