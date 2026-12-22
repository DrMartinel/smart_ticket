"""
Tier-1 regex PII patterns — spec §5.1. Vietnamese + English mixed input
(spec §0), so patterns cover VN-specific formats (phone, CCCD) alongside
generic ones (email, IP, secrets).

Ordering matters: CRITICAL patterns are checked first and short-circuit
the whole pipeline (spec §5.2 — "critical phải bị chặn trước khi bất kỳ
gì được gọi").
"""

from __future__ import annotations

from enum import StrEnum

import re


# The PII level masking assigns to a ticket (spec §4.1). Decided here, by
# the patterns below and the NER tier in masking.py; everything downstream
# only reads it.
class PIILevel(StrEnum):
    ROUTINE = "routine"  # name, internal email, employee code → proceeds
    SENSITIVE = "sensitive"  # national ID, bank account, health → proceeds, flagged
    CRITICAL = "critical"  # password / token / API key → BLOCK
    MASK_FAILED = "mask_failed"  # masker errored / uncertain → HITL

    def worse(self, other: PIILevel) -> PIILevel:
        """Picks the worse of two levels: critical, then mask-failed, sensitive, routine."""
        severity = (PIILevel.CRITICAL, PIILevel.MASK_FAILED, PIILevel.SENSITIVE, PIILevel.ROUTINE)
        return min(self, other, key=severity.index)


# Words after "password is" that carry a digit or symbol but are no password: a placeholder, a
# resource id, an instance type, a length or age, an algorithm.
_NOT_A_PASSWORD = (
    r"(?!\[[A-Z_]+_\d+\]|https?://"
    r"|(?:i|vol|sg|subnet|vpc|ami|eni|snap|igw|rtb|nat|eipalloc)-[0-9a-f]{8,17}\b"
    r"|(?:db\.)?[a-z]\d\w{0,4}\.(?:nano|micro|small|medium|\d{0,2}x?large|metal)\b"
    r"|\d{1,3}-[a-z]+(?=[.,;:!?]*(?:\s|$))"
    r"|\w+-(?:encoded|hashed|encrypted|protected|based|generated)(?=[.,;:!?]*(?:\s|$))"
    r"|(?:sha|md|aes|rsa|tls|pbkdf|iso)-?\d+(?:-\w+)?(?=[\s.,;:!?]|$))"
)

# Six characters or more with a digit beside a letter, a symbol inside, or digits alone.
_PASSWORD_VALUE = (
    r"(?=\S{6})(?:(?=\S*\d)(?=\S*[^\W\d_])|(?=\S*[@#$%^*+=]\w)"
    r"|(?=(?-i:[^\sA-Z]*[A-Z])\S*[!&]\w)(?![a-z]+!(?:please|the|i|it|and|help)\b)|(?=\d{6}))\S+"
)

# "the password I use is Spring2026!Finance", "mật khẩu tôi đang dùng là Abc12345".
_SPOKEN_PASSWORD = (
    r"\b(?:(?:password|passwd|pwd|passcode|passphrase)"
    r"(?:\s+(?:that\s+)?(?:i|we)\s+(?:\w+\s+)?(?:use|used|set|chose|typed|tried|have|got))?"
    r"(?:\s+(?:for|of|on|to)(?:\s+(?!(?:when|while|and|but|because|if|since)\b)"
    r"[^\s]{0,62}[^\s.,;:!?]){1,4}?)?\s+(?:is|was)"
    r"|(?:mật\s*khẩu|mat\s*khau)"
    r"(?:\s+(?!(?:mã|ma|lỗi|loi|sai|và|va|nhưng|nhung|khi|không|khong)\b)\w+){0,5}?\s+(?:là|la))"
    r"(?:\s*[:=]\s*|\s+)(?:(?:now|still|currently|set\s+to)\s+)?[\"'`]?"
    + _NOT_A_PASSWORD
    + _PASSWORD_VALUE
)

# label -> (compiled pattern, PIILevel)
CRITICAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "PASSWORD": re.compile(
        r"(?i)\b(?:password|mật\s*khẩu|mat\s*khau|pass)\s*[:=]\s*\S+|" + _SPOKEN_PASSWORD
    ),
    "TOKEN": re.compile(
        r"(?i)\b(api[_ -]?key|api[_ -]?token|access[_ -]?token|bearer|secret[_ -]?key|token)\s*[:=]\s*\S+"
    ),
    "AWS_KEY": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GENERIC_SECRET_ASSIGN": re.compile(r"(?i)\b(secret|otp|mã\s*otp|ma\s*otp)\s*[:=]\s*\S+"),
    "BEARER_TOKEN": re.compile(r"(?i)\bbearer\s+(?=\S*\d)[a-z0-9._~+/=-]{16,}"),
    "JWT": re.compile(r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"),
    "URL_CREDENTIALS": re.compile(
        r"(?i)\b[a-z][a-z0-9+.-]{0,30}://[^\s:/?#@<>\"']{0,128}"
        r":(?!\d{1,5}[/?#])[^\s<>\"']{1,2048}@[^\s<>\"'/?#]+"
    ),
    "KEYED_SECRET": re.compile(
        r"(?i)(?<![a-z0-9_.-])[\"']?(?:[a-z0-9_.-]{0,40}[_.-])?"
        r"(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key)"
        r"[\"']?\s*[:=]\s*[\"']?(?!(?:null|true|false|none)\b)[^\s\"',}]+"
    ),
    "PRIVATE_KEY": re.compile(
        r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----"
        r"(?:[\s\S]*?-----END [A-Z ]{0,40}PRIVATE KEY-----|[\s\S]*)"
    ),
}

SENSITIVE_PATTERNS: dict[str, re.Pattern[str]] = {
    "CCCD": re.compile(r"\b\d{12}\b"),  # Vietnamese national ID, 12 digits
    # Keyword-anchored, in Vietnamese and English (demo tickets are English):
    # a bare 8-16 digit run is too common (order numbers, ticket ids) to mask.
    "BANK_ACCOUNT": re.compile(
        r"\b(?:STK|so\s*tai\s*khoan|số\s*tài\s*khoản"
        r"|bank\s*account(?:\s*(?:number|no\.?))?|account\s*(?:number|no\.?)|acct\.?(?:\s*no\.?)?)"
        r"\s*[:.]?\s*\d{8,16}\b",
        re.I,
    ),
}

ROUTINE_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "PHONE_VN": re.compile(
        r"(?:\+84|0)(?:3|5|7|8|9)\d{8}\b"
        r"|(?<![\w.-])(?!\d\d[ .-]\d\d[ .-](?:19|20)\d\d\b)(?:\(?\+84\)?[ .-]?|0)[35789](?:[ .-]?\d){8}(?![\w-]|\.\d)"
    ),
    "EMPLOYEE_CODE": re.compile(r"\bNV-?\d{4,7}\b", re.I),
    "INTERNAL_IP": re.compile(
        r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
        r"|192\.168\.\d{1,3}\.\d{1,3})\b"
    ),
}

LEVEL_BY_GROUP = {
    "critical": PIILevel.CRITICAL,
    "sensitive": PIILevel.SENSITIVE,
    "routine": PIILevel.ROUTINE,
}

ALL_GROUPS = {
    "critical": CRITICAL_PATTERNS,
    "sensitive": SENSITIVE_PATTERNS,
    "routine": ROUTINE_PATTERNS,
}

_PLACEHOLDER = re.compile(r"^\[([A-Z_]+)_\d+\]$")


# NER's spans (masking._spans_to_hits) carry this label at the routine level.
_ROUTINE_LABELS = frozenset(ROUTINE_PATTERNS) | {"FREEFORM"}


def placeholder_level(placeholder: str) -> PIILevel:
    """The PII level of a placeholder such as `[CCCD_1]`; critical unless its label is known."""
    match = _PLACEHOLDER.match(placeholder)
    label = match.group(1) if match else ""
    if label in SENSITIVE_PATTERNS:
        return PIILevel.SENSITIVE
    if label in _ROUTINE_LABELS:
        return PIILevel.ROUTINE
    return PIILevel.CRITICAL
