"""비밀값·개인정보 가리기. 저장하는 모든 글은 저장하기 전에 `clean` 을 거친다.

모양으로만 찾으므로 전부 잡지는 못한다. 사람 이름과 회사 기밀은 가리지 못하니 승인하는 사람이 본다.
이 파일은 PC 쪽 도구에도 똑같은 것이 있다 (src/share_info/mask.py). 고치면 둘 다 고친다. 시험이 견준다.
비밀번호는 헷갈리면 가리는 쪽으로, 숫자뿐인 설정값(max_tokens=4096)이나 자리표시(${KEY})는 남기는 쪽으로 정했다.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from datetime import date

_ZERO_WIDTH = dict.fromkeys([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD])
_FULL_WIDTH = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x80-\x9f\u202a-\u202e\u2066-\u2069]")


def tidy(text: str) -> str:
    """한글을 한 가지 꼴로 맞추고(맥의 풀어쓴 한글), 가리기를 피하는 데 쓰일 수 있는 보이지 않는 글자를 뺀다."""
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH).translate(_FULL_WIDTH)
    return _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


# ---- 값이 진짜 비밀처럼 생겼나
_PLACEHOLDER = re.compile(
    r"(?i)^[\"'`(]*(?:\$[{(A-Za-z_]|--|<|\{|%[\w]|\*{3}|\.{3}|x{4,}|\[가림|os\.|getenv|process\.env|env[.\[(]|config[.\[(]|settings[.\[(]|self\.|args\."
    r"|(?:none|null|nil|true|false|string|str|text|bytes|int|required|optional|undefined|your[-_ ].*|input\(.*)[\"'`),.;]*$)")
_ALGORITHM = re.compile(r"(?i)^[\"'`(]*(?:aes|sha|md|rsa|tls|ssl|hmac|bcrypt|scrypt|argon|pbkdf|base|utf|oauth|sso|ldap|ntlm)[-_]?\d*")


def _password(value: str, loose: bool) -> bool:
    algo = _ALGORITHM.match(re.sub(r"^[^!-~]+", "", value))
    if _PLACEHOLDER.match(value) or algo and (len(value) < 14 or algo.string[algo.end():algo.end() + 1] in ("(", "$")):
        return False
    core = value.strip("\"'`.,;:()[]{}")
    ascii_ = re.sub(r"[^!-~]", "", core)
    if loose:                                                  # '비밀번호는 …' 처럼 문장일 수 있을 때
        return len(ascii_) >= 6 and bool(re.search(r"[0-9]", ascii_)) and bool(re.search(r"[^0-9.\-]", ascii_))
    return len(ascii_) >= 4


def _key(value: str) -> bool:
    core = value.strip("\"'`.,;:()[]{}")
    if _PLACEHOLDER.match(value) or not re.fullmatch(r"[!-~]+", core) or ":/" in core:
        return False
    return len(core) >= 20 or len(core) >= 8 and bool(re.search(r"\d", core)) and bool(re.search(r"[A-Za-z]", core))


_VALUE = r"(\"[^\"\n]*\"|'[^'\n]*'|`[^`\n]*`|[^\s,|]+)"
_PW = r"(?:pass(?:word|wd|code|phrase)|(?<![A-Za-z])pwd?(?![A-Za-z])|(?<![A-Za-z])p/w|비밀\s?번호|비번|패스워드|암호)"
_SECRET = r"(?:api[_\- ]?key|access[_\- ]?key|account[_\- ]?key|private[_\- ]?key|secret|token|credential|sig|인증\s?키|접속\s?키|토큰)"
_SEP = r"(?:\\?[\"'`*]{0,3}\s*(?:[:=|]|=>)\s*)"


def _labelled(kind: str, ok: Callable[[str], bool]) -> Callable[[re.Match[str]], str]:
    def sub(m: re.Match[str]) -> str:
        return f"{m[1]}[가림:{kind}]" if ok(m[2]) else m[0]
    return sub


def _long(m: re.Match[str]) -> str:
    s = m[0]
    mixed = all(re.search(p, s) for p in (r"[a-z]", r"[A-Z]")) and len(re.findall(r"\d", s)) >= 4
    return "[가림:긴 값]" if mixed and s.count("/") <= len(s) // 20 else s


def _birth(yymmdd: str) -> bool:
    try:
        date(2000, int(yymmdd[2:4]), int(yymmdd[4:6]))
    except ValueError:
        return False
    return True


def _resident(m: re.Match[str]) -> str:
    return "[가림:주민번호]" if _birth(m[1]) else m[0]


def _card(m: re.Match[str]) -> str:
    d = re.sub(r"\D", "", m[0])
    total = sum(sum(divmod(int(c) * (1 + i % 2), 10)) for i, c in enumerate(reversed(d)))
    return "[가림:카드번호]" if d[0] in "34569" and total % 10 == 0 else m[0]


_Sub = str | Callable[[re.Match[str]], str]
_L, _R = r"(?<![A-Za-z0-9_\-.])", r"(?![A-Za-z0-9_\-])"
RULES: list[tuple[re.Pattern[str], _Sub]] = [
    # 비밀값
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S), "[가림:개인키]"),
    (re.compile(r"(?<![A-Za-z0-9])(?:tkmcp_[A-Za-z0-9_\-]{20,}|(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
                r"|glpat-[A-Za-z0-9_\-]{16,}|xox[a-z]-[A-Za-z0-9\-]{10,}|A(?:KIA|SIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}|hf_[A-Za-z0-9]{20,}|npm_[A-Za-z0-9]{30,})"), "[가림:키]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]*"), "[가림:토큰]"),
    (re.compile(r"(?i)(https://hooks\.[\w.]+/)[^\s\"'<>)]+"), r"\1[가림:주소]"),
    (re.compile(r"(?i)([a-z][a-z0-9+.\-]{0,20}://[^\s/:@]{0,100}:)(?!\[가림)([^\s/@]+)(?=@)"), lambda m: m[0] if _PLACEHOLDER.match(m[2]) else f"{m[1]}[가림:비밀번호]"),
    (re.compile(r"(?i)\b((?:proxy-)?authorization|(?:set-)?cookie)(\\?[\"']?\s*[:=]\s*[\"']?)(?!\[가림)([!-~][ -~]*)"),
     lambda m: m[0] if re.search(r"[<$\[{]", m[3]) or re.fullmatch(r"(?i)(?:bearer|basic)?[\s`\"'.,)]*", m[3]) else f"{m[1]}{m[2]}[가림:인증]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+(?=[A-Za-z0-9._~+/=\-]*\d)[A-Za-z0-9._~+/=\-]{12,}"), r"\1 [가림:토큰]"),
    (re.compile(rf"(?i)((?:id|아이디|계정|user(?:name)?)\s*/\s*{_PW}{_SEP})(?!\[가림)([!-~][ -~]*)"), _labelled("계정", lambda v: not _PLACEHOLDER.match(v))),
    (re.compile(rf"(?i)({_PW}[\w\-]{{0,40}}{_SEP}){_VALUE}"), _labelled("비밀번호", lambda v: _password(v, False))),
    (re.compile(rf"(?i)({_PW}\s*(?:은|는|이|가|을|를|is|was|to)?\s+){_VALUE}"), _labelled("비밀번호", lambda v: _password(v, True))),
    (re.compile(rf"(?i)({_SECRET}(?:[_\-]?(?:key|value|id|\d+))?{_SEP}){_VALUE}"), _labelled("키", _key)),
    (re.compile(rf"(?i)(--?[\w\-]{{0,40}}(?:{_PW}|{_SECRET})[= ]\s*){_VALUE}"), _labelled("키", _key)),
    (re.compile(rf"(?i)((?:{_SECRET})\s*(?:은|는|이|가|을|를|is)?\s+){_VALUE}"), _labelled("키", lambda v: _key(v) and _password(v, True) and bool(re.fullmatch(r"[\"'`(]?[\w.~+/=\-]{16,}[\"'`).,]*", v, re.A)))),
    (re.compile(r"(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{40,}={0,2}"), _long),
    (re.compile(r"(?<![0-9A-Za-z\-/])[0-9a-fA-F]{32}(?![0-9A-Za-z\-])"), "[가림:32자 값]"),      # Azure 키 모양. 깃 커밋(40자)은 남긴다
    # 개인정보
    (re.compile(r"(?<![0-9\-])(\d{6})\s?[-–]?\s?[1-8]\d{6}(?![0-9\-])"), _resident),
    (re.compile(r"(?<![0-9\-])(\d{6})\s?[-–]\s?[1-8]\*{6}"), "[가림:주민번호]"),
    (re.compile(r"(?<![0-9\-])\d{2}-\d{2}-\d{6}-\d{2}(?![0-9\-])"), "[가림:면허번호]"),
    (re.compile(rf"{_L}(?:\d{{4}}([ \-])\d{{4}}\1\d{{4}}\1\d{{4}}|\d{{4}}([ \-])\d{{6}}\2\d{{5}}|\d{{15,16}}){_R}"), _card),
    (re.compile(r"[\w.+\-]{1,64}@(?:[\w\-]{1,63}\.){1,6}[A-Za-z]{2,}"), lambda m: m[0] if re.search(r"^git@|\.(?:service|socket|timer)(?:\.d)?$", m[0]) else "[가림:메일]"),
    (re.compile(rf"{_L}(?:\+?82[\s\-.]?\(?0?\)?|0)1[016-9][\s\-.]?\d{{3,4}}[\s\-.]?\d{{4}}{_R}"), "[가림:전화]"),
    (re.compile(rf"{_L}0(?:2|[3-6][1-5]|70)[\-) ]\s?\d{{3,4}}-\d{{4}}{_R}"), "[가림:전화]"),
    # 이미 가린 자리(`[가림:계좌]`)에서 다시 찾거나 그것을 건너뛰지 않는다. PC 와 서버가 한 번씩 가려서, 그러면 두 번째에 바로 뒤의 날짜까지 지운다
    (re.compile(r"((?<!\[가림:)계좌(?:\s?번호)?(?:(?!\[가림)[^\d\n]){0,12})\d[\d\- ]{7,}\d"), r"\1[가림:계좌]"),
    (re.compile(r"(?i)((?<!\[가림:)(?:여권|passport)(?:(?!\[가림)[^\dA-Z\n]){0,12})[A-Z]{1,2}\d{3}[A-Z0-9]\d{4}"), r"\1[가림:여권번호]"),
    (re.compile(r"(?i)((?:사번|사원\s?번호|employee\s?(?:id|no\.?))\s*(?:[:=|은는]|is)?\s*)(?=[A-Z\-]*\d)[A-Z0-9\-]{4,}"), r"\1[가림:사번]"),
    (re.compile(r"((?:생년\s?월일|생일)\s*[:=|은는]?\s*)(?:\d{4}|\d{2})\s?[-./년]\s?\d{1,2}\s?[-./월]\s?\d{1,2}일?"), r"\1[가림:생년월일]"),
    (re.compile(r"((?:(?<![가-힣])집|자택)\s?주소(?!\s*[:=|은는]?\s*\[가림)\s*[:=|은는]?)[^\n|]+"), r"\1 [가림:주소]"),
    (re.compile(r"(?i)((?:[a-z]:[\\/]+users[\\/]+|(?<![\w.])/home/|(?<![\w.])/Users/))(?!\[가림)[^\s\\/\"'`]+"), r"\1[가림:사용자]"),
]


def clean(text: str) -> tuple[str, int]:
    """(가린 글, 가린 곳의 수). 가린 자리에는 종류만 남고 원래 값은 어디에도 남지 않는다."""
    text = tidy(text)
    before = text.count("[가림")
    for pat, to in RULES:
        text = pat.sub(to, text)
    return text, max(0, text.count("[가림") - before)
