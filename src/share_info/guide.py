"""에이전트 안내 파일(AGENTS.md, CLAUDE.md …)이 요청마다 얼마나, 몇 번 실리는지 본다.

2026-12-30 에 Copilot CLI 1.0.129 를 가짜 모델로 돌려 모델에 간 요청에서 센 것을 따른다. Copilot 은 아래 파일을 모두 싣고, CLAUDE.md 의 `@파일` 줄이 가리키는 파일도 싣는다.
그래서 `@AGENTS.md` 한 줄짜리 CLAUDE.md 가 있으면 같은 글이 두 번 간다. 토큰 수는 글자로 어림한 것이다.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md")
_IMPORT = re.compile(r"(?m)^\s*@(\S+\.md)\s*$")


def tokens(text: str) -> int:
    """어림. 한글 한 자를 0.75, 나머지 한 자를 0.32(영어 글이면 0.22) 토큰으로 친다. 실제로 센 값과 견줘 정함."""
    ko = len(re.findall(r"[가-힣]", text))
    return round(ko * 0.75 + (len(text) - ko) * (0.32 if ko * 20 > len(text) else 0.22))


def loaded(root: Path) -> list[Path]:
    """Copilot 이 싣는 순서대로. 두 번 실리면 두 번 나온다."""
    out: list[Path] = []

    def take(p: Path, above: tuple[Path, ...]) -> None:
        if not p.is_file() or p in above:
            return
        out.append(p)
        if p.name == "CLAUDE.md":
            for m in _IMPORT.findall(p.read_text(encoding="utf-8", errors="replace")):
                take((p.parent / m).resolve(), (*above, p))
    for f in FILES:
        take((root / f).resolve(), ())
    return out


def look(root: Path) -> list[tuple[bool, str]]:
    root = root.resolve()
    got = loaded(root)
    if not got:
        return []
    total = sum(tokens(p.read_text(encoding="utf-8", errors="replace")) for p in got)
    name = {p: p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p) for p in got}
    twice = [name[p] for p, n in Counter(got).items() if n > 1]
    if not twice:
        return [(True, f"안내 글: {', '.join(name[p] for p in got)}. 한 번씩, 요청마다 약 {total:,}토큰")]
    return [(False, f"안내 글: Copilot 이 {', '.join(twice)} 를 두 번 싣습니다 (요청마다 약 {total:,}토큰). CLAUDE.md 를 지우고, "
                    "Claude Code 2.1.277 보다 옛 판도 쓰면 `.claude/rules/agents.md` 에 `@../../AGENTS.md` 한 줄을 두세요")]
