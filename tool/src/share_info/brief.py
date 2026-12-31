"""세션을 열 때 에이전트에게 주는 글: 전에 남긴 것과, 이번에 무엇을 어떻게 남길지."""
from __future__ import annotations

import shlex
import sys
from pathlib import Path
from typing import Any

from . import auto, link
from .redact import clip
from .store import Project, short_time

ROOM = 6500                       # 글자. 길면 에이전트가 읽지 않고, 도구가 잘라 내기도 한다
LABELS = "한 일: …\n정한 것: … (바뀔 수 있는 값은 '주제 = 값' 으로)\n이유: … (고르지 않은 방법도)\n안 된 것: … (이유: …)\n사실: … (사용자가 말한 규칙이나 새로 안 사실)\n남은 일: …\n막힘: …"
RUN = f"{shlex.quote(Path(sys.executable).as_posix())} -m share_info"
HOW = ("일을 마치거나 멈추거나 넘길 때, 답 끝에 아래 표지로 시작하는 줄을 적으세요. 그 줄이 저절로 이 프로젝트의 위키가 됩니다. 적지 않은 내용은 모이지 않습니다.\n" + LABELS + "\n"
       "- 다음에 이어받는 사람이 모르면 다시 헤맬 내용만 적으세요. 코드나 커밋을 보면 아는 것, 읽은 파일과 돌린 명령의 과정, 짐작은 적지 마세요.\n"
       "- 한 줄에 하나씩, 해당하는 것이 없는 표지는 빼세요. 남길 것이 없는 짧은 문답에는 적지 마세요.\n"
       "- 전에 정한 것이나 한 일을 찾을 때는 도구 record_find, 채팅 원문에서 어떻게 정했었는지는 chat_find 를 쓰세요. "
       "목록에 없으면 도구 찾기(tool_search 등)로 'record_find' 를 찾고, 그래도 없으면 터미널에서 "
       f"`{RUN} find 낱말` 과 `{RUN} why 낱말` 로 똑같이 찾을 수 있습니다.")


def start(prj: Project, sid: str) -> str:
    """전에 남긴 것은 새것부터 자리가 되는 만큼. 무엇을 보여 줬는지 적어 같은 것을 또 주지 않는다."""
    b, xs = link.brief(prj), link.known(prj)
    room, ids = ROOM - len(HOW), []
    out = [f"# 프로젝트 위키: {prj.name}", f"share-info 가 전에 남긴 요점에서 골랐습니다. {link.HEAD}"]

    def part(name: str, rows: list[tuple[str, str]], most: int) -> None:
        nonlocal room
        got: list[str] = []
        for key, row in rows[:most]:
            if room - len(row) < 0:
                break
            room -= len(row) + 1
            got.append(row)
            ids.append(key)
        if got:
            out.extend(["", f"## {name}", *got] + ([f"- 그 밖에 {len(rows) - len(got)}개. 찾기: record_find"] if len(rows) > len(got) else []))
    of = lambda *kinds, team=False: [(x["id"], link.show(x)) for x in sorted((x for x in xs if x["kind"] in kinds and bool(x.get("team")) == team), key=lambda x: x["basis"].endswith("확인 전"))]  # noqa: E731
    part("개요 (AI 가 요점으로 씀)", [("", f"- {clip(x, 400)}") for x in b.get("overview") or []], 6)
    part("남은 일과 막힌 것", of("next", "blocked"), 6)
    part("정한 것", of("decision"), 10)
    part("해 봤지만 안 된 것", of("failed"), 8)
    part("규칙과 사실", of("fact"), 10)
    part("최근에 한 일", _recent(prj, sid, b), 5)
    part("다른 프로젝트에서 팀 전체에 공개한 것", of("decision", "failed", "fact", team=True), 4)
    if len(out) == 2:
        out.append("\n아직 남은 요점이 없습니다.")
    prj.log("shown", {"ids": [x for x in ids if x]}, session=sid)
    return "\n".join([*out, "", "## 이번에 남길 것", HOW])


def _recent(prj: Project, sid: str, b: dict[str, Any]) -> list[tuple[str, str]]:
    """서버에 있는 최근 세션과, 아직 서버에 가지 않은 이 컴퓨터의 세션."""
    out = []
    for s in prj.all("SELECT * FROM sessions WHERE private=0 AND id<>? AND (number='' OR ?) ORDER BY last DESC LIMIT 5", sid, not b):
        if d := auto.draft(prj, s):
            out.append((s["last"], s["id"], f"- {short_time(s['last'])} (이 컴퓨터의 기록) {clip(auto.line(d), 600)}"))
    out += [(str(x["at"]), x["id"], f"- {short_time(x['at'])} {'' if x['mine'] else x['by'] + ', '}{x['ai']}: {clip(x['text'], 300)} ({x['id']})") for x in b.get("sessions") or []]
    return [(k, row) for _, k, row in sorted(out, reverse=True)]
