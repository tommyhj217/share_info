"""찾는 글 다듬기, 순위, 발췌.

AtriMem 의 atrium/core/service/search.py 와 atrium/core/store/search_index.py 에서 옮김.
Copyright 2026 Justin Choi, Apache License 2.0. 고친 것(share_info): FTS5 색인 대신 이미 권한을 거른 줄을 메모리에서 견준다. 낱말을 견주는 함수를 받는다. 번호는 이 서버의 글자(S·R·D·C)만.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence

MAX_QUERY_LENGTH = 500
MAX_QUERY_WORDS = 16
EXCERPT_LENGTH = 160  # characters of body around the first match in a search hit
EXCERPT_BEFORE = 60  # of those, how many come before the match
ELLIPSIS = "…"
WEIGHTS = (4.0, 2.0, 1.0)  # title, summary, body: one word in the title outranks a summary-and-body match (4 > 2 + 1)


def normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def words(query: str) -> list[str]:
    """The query's distinct words in order — a repeated word adds nothing to an AND."""
    return list(dict.fromkeys(normalize(query[:MAX_QUERY_LENGTH]).split()))[:MAX_QUERY_WORDS]


def named_id(query: str) -> str:
    """The object id the whole query spells — case and surrounding spaces aside — or ''."""
    found = re.fullmatch(r"([SRDC])-(\d{1,9})", normalize(query).strip().upper())
    return f"{found[1]}-{int(found[2])}" if found else ""


def score(columns: Sequence[str], query_words: Sequence[str], has: Callable[[str, str], bool]) -> float:
    """Per word, the weight of each column (title, summary, body) the word appears in."""
    return sum(weight for word in query_words for column, weight in zip(columns, WEIGHTS, strict=True) if has(column, word))


def _first_match(text: str, query: str) -> int | None:
    """Offset of the earliest place any query word appears in `text` (case-insensitive)."""
    found = [hit.start() for word in words(query) if (hit := re.search(re.escape(word), text, re.IGNORECASE)) is not None]
    return min(found) if found else None


def excerpt(body: str, query: str, length: int = EXCERPT_LENGTH) -> str:
    """A short, deterministic piece of `body` around the first place a query word appears — '' when no word appears there.
    Whitespace runs become one space; `…` marks a cut end."""
    text = normalize(body)
    match = _first_match(text, query)
    if match is None:
        return ""
    start = max(0, min(max(0, match - EXCERPT_BEFORE), len(text) - length))
    end = min(len(text), start + length)
    piece = " ".join(text[start:end].split())
    return f"{ELLIPSIS if start > 0 else ''}{piece}{ELLIPSIS if end < len(text) else ''}" if piece else ""
