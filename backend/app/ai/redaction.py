"""Secret redaction for evidence text. Runs on every evidence item before it is
stored or sent to Gemini.

Each match becomes [REDACTED:<type>:<first 8 hex of sha256(secret)>], so the
same secret correlates across lines without being revealed. Only the secret part
is replaced: a connection string keeps scheme, user and host; a key-value pair
keeps its key and separator.

Types, applied in this order (earlier types win):
  private_key     PEM "-----BEGIN ... PRIVATE KEY-----" blocks
  conn_password   password in scheme://user:password@host
  basic_auth      credentials after "Authorization: Basic "
  bearer          token after "Bearer "
  jwt             three base64url parts, header starting "eyJ" (base64 of '{"')
  google_api_key  "AIza" + 35 chars
  aws_key_id      AWS access key IDs: "AKIA" or "ASIA" + 16 capitals or digits
  kv_secret       value of password / passwd / pwd / secret / token / api_key / apikey /
                  private_key pairs (also with prefixes like db_password), and of "pass"
                  after a prefix (DB_PASS, not bypass), case-insensitive,
                  in key=value, key: value and JSON "key": "value" forms
  email           email addresses
  high_entropy    see below

high_entropy: runs of 32+ chars from [A-Za-z0-9_+-] (plus up to two trailing
"=" of base64 padding) whose Shannon entropy is >= 4.0 bits/char and that mix
at least two of lower case, upper case and digits. Random base64 of that length
scores about 4.4-4.9; identifiers and metric names score about 3.4-3.9.
Always kept: pure-hex strings (trace IDs, hashes; hex tops out at 4.0
bits/char), UUIDs, and runs with a 16+ char hex piece between "-" or "_"
(e.g. payment-<trace id>). "=" inside a run ends it, so trace_id=<hex> splits
into the key and a pure-hex value. Span IDs (16 hex) are below the length floor.

Known gap: "/" is not in the high_entropy alphabet, so URL paths that embed
trace IDs are never flagged. The cost is that a standard-base64 secret
containing "/" is only caught if a "/"-separated piece is itself 32+ chars, or
if it appears under a key (kv_secret), after "Bearer", or in a connection string.

Idempotent: existing tags are never re-matched. This module logs nothing.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

TAG_RE = re.compile(r"\[REDACTED:[a-z_]+:[0-9a-f]{8}\]")
_TAG_PREFIX = "[REDACTED:"

ENTROPY_THRESHOLD = 4.0
ENTROPY_MIN_LEN = 32

_PEM_RE = re.compile(
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----.*?-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    re.DOTALL,
)
_CONN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9+.-]*://[^:/\s@]+:)([^@\s/]+)(@)")
_BASIC_RE = re.compile(
    r"""(\bAuthorization[\\"']*\s*[:=]\s*[\\"']*Basic\s+)([A-Za-z0-9+/_-]{4,}={0,2})""",
    re.IGNORECASE,
)
_AWS_KEY_ID_RE = re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])")
_BEARER_RE = re.compile(r"\b(Bearer\s+)([A-Za-z0-9._~+/=-]{8,})", re.IGNORECASE)
_JWT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}(?![A-Za-z0-9_-])"
)
_GOOGLE_KEY_RE = re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}(?![A-Za-z0-9_-])")
_KV_RE = re.compile(
    r"""(?<![A-Za-z0-9_.-])
        (?P<key>"?[A-Za-z0-9_.-]*?(?:password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key|(?<=[_.-])pass)"?)
        (?P<sep>\s*[:=]\s*)
        (?P<val>"(?:[^"\\]|\\.)*"|'[^']*'|[^\s,;&"'}\]]+)""",
    re.IGNORECASE | re.VERBOSE,
)
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
)
_ENTROPY_CANDIDATE_RE = re.compile(
    rf"(?<![A-Za-z0-9_+-])[A-Za-z0-9_+-]{{{ENTROPY_MIN_LEN},}}={{0,2}}(?![A-Za-z0-9_+=-])"
)
_ID_PIECE_SPLIT_RE = re.compile(r"[-_]")
_HEX_RE = re.compile(r"[0-9a-fA-F]+")
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
_KV_EMPTY_VALUES = {"", "null", "none", "true", "false"}


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts_by_type: dict[str, int] = field(default_factory=dict)


def _tag(kind: str, secret: str) -> str:
    digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()[:8]
    return f"[REDACTED:{kind}:{digest}]"


def shannon_entropy(s: str) -> float:
    """Bits per character."""
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def _looks_random(s: str) -> bool:
    if _HEX_RE.fullmatch(s) or _UUID_RE.fullmatch(s):
        return False
    # An embedded trace/span ID (hex piece of 16+ between "-" or "_") marks an identifier.
    if any(
        len(piece) >= 16 and _HEX_RE.fullmatch(piece)
        for piece in _ID_PIECE_SPLIT_RE.split(s)
    ):
        return False
    classes = sum(
        (
            any(c.islower() for c in s),
            any(c.isupper() for c in s),
            any(c.isdigit() for c in s),
        )
    )
    return classes >= 2 and shannon_entropy(s) >= ENTROPY_THRESHOLD


# Each rule: (pattern, kind, replacer(match, counts) -> replacement text)
_Replacer = Callable[[re.Match[str], Counter[str]], str]


def _whole(kind: str) -> _Replacer:
    def repl(m: re.Match[str], counts: Counter[str]) -> str:
        counts[kind] += 1
        return _tag(kind, m.group(0))

    return repl


def _middle(kind: str) -> _Replacer:
    """Pattern with three groups: keep 1 and 3, redact 2."""

    def repl(m: re.Match[str], counts: Counter[str]) -> str:
        secret = m.group(2)
        if secret.startswith(_TAG_PREFIX):
            return m.group(0)
        counts[kind] += 1
        return (
            f"{m.group(1)}{_tag(kind, secret)}{m.group(3) if m.lastindex == 3 else ''}"
        )

    return repl


def _kv(m: re.Match[str], counts: Counter[str]) -> str:
    val = m.group("val")
    quote = (
        val[0] if val[:1] in {'"', "'"} and len(val) >= 2 and val[-1] == val[0] else ""
    )
    inner = val[1:-1] if quote else val
    if inner.startswith(_TAG_PREFIX) or inner.lower() in _KV_EMPTY_VALUES:
        return m.group(0)
    counts["kv_secret"] += 1
    return f"{m.group('key')}{m.group('sep')}{quote}{_tag('kv_secret', inner)}{quote}"


def _entropy(m: re.Match[str], counts: Counter[str]) -> str:
    s = m.group(0)
    if not _looks_random(s):
        return s
    counts["high_entropy"] += 1
    return _tag("high_entropy", s)


_RULES: list[tuple[re.Pattern[str], _Replacer]] = [
    (_PEM_RE, _whole("private_key")),
    (_CONN_RE, _middle("conn_password")),
    (_BASIC_RE, _middle("basic_auth")),
    (_BEARER_RE, _middle("bearer")),
    (_JWT_RE, _whole("jwt")),
    (_GOOGLE_KEY_RE, _whole("google_api_key")),
    (_AWS_KEY_ID_RE, _whole("aws_key_id")),
    (_KV_RE, _kv),
    (_EMAIL_RE, _whole("email")),
    (_ENTROPY_CANDIDATE_RE, _entropy),
]


def _apply(
    pattern: re.Pattern[str], repl: _Replacer, text: str, counts: Counter[str]
) -> str:
    # Split around existing tags so no rule ever sees (or re-redacts) a tag.
    parts = TAG_RE.split(text)
    tags = TAG_RE.findall(text)
    out = []
    for i, part in enumerate(parts):
        out.append(pattern.sub(lambda m: repl(m, counts), part))
        if i < len(tags):
            out.append(tags[i])
    return "".join(out)


def redact(text: str) -> RedactionResult:
    counts: Counter[str] = Counter()
    for pattern, repl in _RULES:
        text = _apply(pattern, repl, text, counts)
    return RedactionResult(text=text, counts_by_type=dict(counts))


def redact_obj(obj: Any) -> Any:
    """New object with every string value redacted (dict keys untouched). Input is not mutated."""
    if isinstance(obj, str):
        return redact(obj).text
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(redact_obj(v) for v in obj)
    return obj
