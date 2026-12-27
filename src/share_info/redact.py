"""비밀값·개인정보 가리기.

`secrets` 는 기록하기 전에 늘 쓴다. `personal` 은 동료에게 나눌 때 더한다.
모양으로만 찾으므로 전부 잡지는 못한다. 회사 기밀인지는 사람이 미리보기를 보고 정한다.
"""
from __future__ import annotations

import re

_KEY = r"(?:api[_-]?key|access[_-]?key|account[_-]?key|secret|token|passw(?:or)?d|passwd|pwd|credential|client[_-]?secret|비밀번호|암호|인증키)"
_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S), "[가림:개인키]"),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{12,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
                r"|\bxox[a-z]-[A-Za-z0-9\-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[0-9A-Za-z_\-]{30,}"), "[가림:키]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]*"), "[가림:토큰]"),
    (re.compile(r"(?i)\b((?:proxy-)?authorization|(?:set-)?cookie)(\\?[\"']?\s*[:=]\s*)[^\r\n\"']+"), r"\1\2[가림]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}"), r"\1 [가림]"),
    (re.compile(r"(?i)([a-z][a-z0-9+.\-]*://[^\s/:@]+:)[^\s/@]+(@)"), r"\1[가림]\2"),
    # 이름=값, "이름": "값", --이름 값
    (re.compile(rf"(?i)([\w\-]*{_KEY}[\w\-]*\\?[\"']?\s*[:=]\s*)(\\?\"[^\"\n]*\"|'[^'\n]*'|[^\s,;&\"']+)"), r"\1[가림]"),
    (re.compile(rf"(?i)(--?[\w\-]*{_KEY}[\w\-]*\s+)(\"[^\"\n]*\"|'[^'\n]*'|[^\s\-][^\s]*)"), r"\1[가림]"),
    (re.compile(r"\b(?=[A-Za-z0-9+/]*[0-9])(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*[a-z])[A-Za-z0-9+/]{60,}={0,2}"), "[가림:긴 값]"),
    (re.compile(r"\b[0-9a-f]{32}\b"), "[가림:32자 값]"),            # Azure 키 모양. 커밋(40자)은 남긴다
]
_PERSONAL: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b\d{6}\s?-\s?[1-8]\d{6}\b"), "[가림:주민번호]"),
    (re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), "[가림:메일]"),
    (re.compile(r"(?<![\d\-])(?:\+82[\s\-]?|0)1[016-9][\s\-]?\d{3,4}[\s\-]?\d{4}(?![\d\-])"), "[가림:전화]"),
    (re.compile(r"(?i)\b((?:https?|ftp)://)[^\s/\"')]+"), r"\1[가림:주소]"),
    (re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"), "[가림:IP]"),
    (re.compile(r"(?i)(?:[a-z]:[\\/]+users[\\/]+|/home/|/Users/)[^\s\\/\"']+"), "[가림:홈]"),
    (re.compile(r"\\\\[\w.\-]+\\[^\s\"']+"), "[가림:공유 폴더]"),
]


def _apply(text: str, rules: list[tuple[re.Pattern[str], str]]) -> str:
    for pat, to in rules:
        text = pat.sub(to, text)
    return text


def secrets(text: str) -> str:
    return _apply(text or "", _RULES)


def personal(text: str) -> str:
    return _apply(secrets(text), _PERSONAL)


def clip(text: str, n: int) -> str:
    """가린 뒤에 자른다. 먼저 자르면 잘린 키를 못 알아본다."""
    text = secrets(str(text or "")).strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"
