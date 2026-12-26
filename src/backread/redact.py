"""Mask things that look like secrets before any text is stored or sent to a model.

Three nets: shapes that give a secret away, words that announce one, and strings too random to be a name.
This is no guarantee: a password that looks like ordinary words gets through, and so does a key that looks like a
commit id. Every pattern here has to stay linear in the length of a line, because a file can hold a line of a megabyte.
"""

from __future__ import annotations

import hashlib
import re
from itertools import pairwise
from pathlib import Path

MASK = "[redacted]"

# How issuers start their secrets, from the rules of github.com/gitleaks/gitleaks, December 2026. A list from memory
# knew 16 of its 111 shapes. What follows the start is checked loosely, because lengths change over the years.
_STARTS = r"""
    sk[-_] pk[-_] rk[-_] gh[pousr]_ github_pat_ GR1348941 gl(?:pat|cbt|dt|ffct|ft|imt|agent|oas|ptt|rt|rtr|soat)-
    xox[a-z]- xoxe\.xox[bp]- xapp- AIza GOCSPX- ya29\. 1//0 ABSK bedrock-api-key-
    LTAI AKCp cmVmd A3-[A-Z0-9]{6}- AGE-SECRET-KEY- npm_ pypi- rubygems_ CLOJARS_ pnu_ tk-us- rdme_ do[opr]_v1_
    dp\.(?:pt|st|ct|sa)\. dt0c01\. dapi 4b1d v1\.0- fo1_ fm1[ar]_ fm2_ fio-u- FLWSECK FLWPUBK HRKU- EZAK EZTK
    EAA[MC] EAAA sq0[a-z]{3}- shp(?:at|ca|pa|ss)_ shippo_ duffel_ pscale_(?:tkn|oauth|pw)_ PMAK- pplx- p8e- SG\.
    glsa_ glc_ lin_api_ ntn_ sbp_ sgp_ sntry[su]_ sm_[aps]at_ s-s4t2(?:ud|af)- sha256~ hv[bs]\. whsec_ xkeysib-
"""
_BODY = r"[A-Za-z0-9_+/=~.-]"
# Where a secret can start: not inside a word, but right after "\\n" in JSON, "%3D" in a URL or a colour code.
_START = (
    r"(?:(?<![A-Za-z0-9])|(?<=\\[abfnrtv0])|(?<=\\u[0-9A-Fa-f]{4})|(?<=%[0-9A-Fa-f]{2})"
    r"|(?<=\[m)|(?<=[\[;]\dm)|(?<=[\[;]\d\dm)|(?<=;\d{3}m))"
)
_KNOWN = re.compile(rf"{_START}(?:{'|'.join(_STARTS.split())}){_BODY}{{15,}}[A-Za-z0-9_=-]")
_WHOLE = [
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S
    ),
    # Starts that are also the start of ordinary words, or that are followed by little: these are taken exactly.
    re.compile(
        _START + r"(?:"
        r"[srp]k_(?:test|live|prod)_[A-Za-z0-9]{10,}|xox[a-z]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}"
        r"|(?:AKIA|ASIA|ABIA|ACCA|A3T[A-Z0-9])[A-Z0-9]{16}(?![A-Za-z0-9])|(?:hf_|api_org_)[A-Za-z]{30,}|pat[A-Za-z0-9]{14}\.[a-f0-9]{20,}|ops_eyJ[A-Za-z0-9+/=]{20,}"
        r"|pul-[a-f0-9]{40}|ico-[A-Za-z0-9]{32}|API-[A-Z0-9]{26}|secret_[A-Za-z0-9]{40,}|SK[0-9a-fA-F]{32}"
        r"|s\.[A-Za-z0-9]{24}|[\w~.]{3}\dQ~[\w~.-]{31,}|\w{6}_\w{29}_mmk|[A-Za-z0-9]{14}\.atlasv1\.[\w=-]{40,}"
        r"|(?:pat|sat)\.[\w-]{22}\.\w{24}\.\w{20}|(?<![_-])eyJ?[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"
        r")"
    ),
    re.compile(
        r"(?i)(?:https?://)?(?:hooks\.slack\.com/[a-z]+/|(?<![\w-])[a-z0-9-]{1,99}\.webhook\.office\.com/)"
        r"[^\s\"'<>)]{20,}"
    ),
]
# Keep the name, mask the value: "password: hunter2", "API_KEY=abc", "**密码：** abc", "Authorization: Bearer x".
_IS = r"""\\?["'`]?\*{0,2}\s*(?:=>|:=|[:=：])\*{0,2}\s*(?:\\?["'`])?"""
_WORD = r"""((?:[^\s"',;\\\u2e80-\u9fff\uff00-\uffef]|\\(?!["'])){6,})"""  # "密钥：存在哪里" is a sentence
_VALUE = [
    re.compile(
        r"(?i)((?:pass(?:word|wd|phrase|code)?|(?<![a-z])pwd(?!\s*[:=]\s*[/~])|token|密码|口令|密钥|令牌"
        r"|(?:secret|api|app|access|account|private|encryption|signing)[_-]?key(?:_base)?|secret)" + _IS + ")" + _WORD
    ),
    re.compile(
        r"(?i)((?:(?:密码|口令|密钥|令牌)\s*[是为]|\bpass(?:word|phrase)\s+is"
        r"|\s--(?:[a-z]{1,20}-)?(?:password|token|secret|key))\s*[\"'`]?)(?=[!-~]{0,99}\d)([!-~]{6,})"
    ),
    re.compile(r"(?i)(\bbearer\s+)([A-Za-z0-9._~+/-]{12,}=*)"),
    re.compile(r"(?i)(\bauthorization" + _IS + r"(?:basic|token)\s+)([^\s\"']{6,})"),
    re.compile(r"(?i)(\bcurl\b[^\n]{0,300}?\s(?:-u|--user)[ =]?[\"']?[^\s:\"']{1,99}:)([^\s\"']{3,})"),
    re.compile(r"(://[^/\s:@]*:)([^@\s/]{3,})(?=@)"),
]
# Code in the place of a value, which is what a question about code is about: self.get_token(), os.getenv("X"), ${X},
# $(pass show db), {token}, <your key>. Only whole, and only without a digit: "Summer(2024)!" is a password.
_NAME = r"[a-z_][A-Za-z_]{0,60}(?:\.[A-Za-z_]{1,60}){0,9}"
_CODE = re.compile(
    rf"(?:\$\{{[A-Za-z_]+\}}|\$[A-Z_]{{3,}}|\$\([A-Za-z_ ./-]{{1,99}}\)|\{{\{{?{_NAME}\}}?\}}"
    rf"|[<‹][A-Za-z][A-Za-z _-]{{0,60}}[>›]|self\.{_NAME}"
    rf"|{_NAME}\((?:[A-Za-z_ .,\"'=/\[\]()*-]{{0,200}}\)|(?=\n|\Z)))(?=[\s\"',;)\]}}`]|\Z)"
)
_LONG = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9_-]{24,}")
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{32,}={0,2}")  # what + and / cut into pieces too short to judge
_HEX = re.compile(r"[0-9a-f-]+|[0-9A-F-]+")  # commits, checksums and most ids: needed, and harmless


def _kinds(text: str) -> str:
    return "".join("d" if c.isdigit() else "u" if c.isupper() else "l" for c in text if c.isalnum())


def _random(text: str) -> bool:
    """Whether it changes between small letters, capitals and digits more often than a name a person gave."""
    if _HEX.fullmatch(text):
        return False
    piece = max(re.split(r"[-_]", text), key=len)
    if len(piece) < 12:  # DeepSeek-R1-Distill-Qwen-7B
        return False
    kinds = _kinds(text)
    if min(kinds.count(k) for k in "dul") >= 2:
        changes = sum(a != b for a, b in pairwise(kinds))
        return len(kinds) >= 20 and changes >= 0.35 * len(kinds)
    # Without capitals the name of a machine can look like this in part, so one unbroken piece has to.
    changes = sum(a.isdigit() != b.isdigit() for a, b in pairwise(piece))
    return len(piece) >= 24 and not _HEX.fullmatch(piece) and changes >= 0.2 * len(piece)


def _random_base64(text: str) -> bool:
    """The same for text that could be a path, so it has to change more often than com/shop/OrderMapperV2 does."""
    kinds = _kinds(text)
    return min(kinds.count(k) for k in "dul") >= 2 and sum(a != b for a, b in pairwise(kinds)) >= 0.45 * len(kinds)


def _known(found: re.Match) -> str:
    kinds = set(_kinds(found.group()[3:]))
    return MASK if "d" in kinds or len(kinds) > 1 else found.group()  # pk_customer_account is a column


def _value(found: re.Match) -> str:
    return found.group() if _CODE.match(found.string, found.start(2)) else found.group(1) + MASK


def redact(text: str) -> str:
    for pattern in _WHOLE:  # keep the line count, so line numbers stay true
        text = pattern.sub(lambda m: MASK + "\n" * m.group().count("\n"), text)
    text = _KNOWN.sub(_known, text)
    for pattern in _VALUE:
        text = pattern.sub(_value, text)
    text = _LONG.sub(lambda m: MASK if _random(m.group()) else m.group(), text)
    return _BASE64.sub(lambda m: MASK if _random_base64(m.group()) else m.group(), text)


# Which rules these are: this file as it stands. What other rules masked has to be masked again.
RULES = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]
