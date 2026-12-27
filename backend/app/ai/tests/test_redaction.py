"""Offline tests for redaction.py and canaries.py. No network."""

import copy
import json
import re
from pathlib import Path

import pytest

from app.ai import canaries
from app.ai.redaction import TAG_RE, redact, redact_obj, shannon_entropy

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
STARTUP_NOTICES = REPO_ROOT / "apps" / "shoplite" / "shoplite" / "startup_notices.py"

RANDOM_40 = "Q3xT9vLm2Rk8Zp4Wn7Yb1Hc6Fs0Dg5Ja3Ue8Ki2Mo"  # base64url-looking, no "/"
# Assembled so private-key scanners don't flag a fake block in this test file.
FAKE_PEM = "\n".join(
    [
        "-----BEGIN " + "PRIVATE KEY-----",
        "FAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKEFAKE",
        "-----END " + "PRIVATE KEY-----",
    ]
)


def tags(text: str) -> list[str]:
    return TAG_RE.findall(text)


# ------------------------------------------------------------------ added Dec 25
# All values are made up; the AWS one is assembled so that scanners stay quiet.
FAKE_AWS_ID = "AKIA" + "FAKE0FAKE1FAKE2X"


@pytest.mark.parametrize(
    ("text", "secret", "kind", "kept"),
    [
        (
            "connect host=db pwd=madeup-1 ok",
            "madeup-1",
            "kv_secret",
            "connect host=db pwd=",
        ),
        ('{"pwd": "madeup 1"}', "madeup 1", "kv_secret", '{"pwd": "'),
        ("DB_PASS=madeup-2 started", "madeup-2", "kv_secret", "DB_PASS="),
        ("db.pass: madeup-2", "madeup-2", "kv_secret", "db.pass: "),
        ("private_key=madeup-3", "madeup-3", "kv_secret", "private_key="),
        ('"private-key": "madeup-3"', "madeup-3", "kv_secret", '"private-key": "'),
        (
            "Authorization: Basic bWFkZTp1cA== sent",
            "bWFkZTp1cA==",
            "basic_auth",
            "Authorization: Basic ",
        ),
        (
            '{"authorization": "Basic bWFkZTp1cA=="}',
            "bWFkZTp1cA==",
            "basic_auth",
            '{"authorization": "Basic ',
        ),
        (f"denied for {FAKE_AWS_ID}.", FAKE_AWS_ID, "aws_key_id", "denied for "),
        (
            f"id ASIA{FAKE_AWS_ID[4:]}",
            f"ASIA{FAKE_AWS_ID[4:]}",
            "aws_key_id",
            "id ",
        ),
    ],
)
def test_forms_added_after_the_audit(text, secret, kind, kept):
    result = redact(text)
    assert secret not in result.text
    assert result.counts_by_type == {kind: 1}
    assert result.text.startswith(kept)
    assert redact(result.text).text == result.text


@pytest.mark.parametrize(
    "text",
    [
        "E-M-022 and E-K-003 support it",
        "trace_id=1ab4f3dcc603666816344c8f2433706a span=0fc0d632a58dac3c",
        "shoplite:catalog-2.3.1 replaced catalog-2.3.0",
        "7c9e2f1 catalog: sort search results by name",
        "commit 78f6020d19d4a1f9110c98c466bb1042cb4aaaaa",
        "bypass=true compass: north passed=12 encompass=1",
        "Basic checks passed; Authorization: missing",
        "AKIAN is a word, and AKIA alone too",
    ],
)
def test_identifiers_and_near_misses_stay_readable(text):
    assert redact(text).text == text


# ------------------------------------------------------------------ every type


@pytest.mark.parametrize(
    ("text", "kind", "kept"),
    [
        (f"key loaded\n{FAKE_PEM}\ndone", "private_key", ["key loaded", "done"]),
        (
            f"connecting to order database {canaries.FAKE_PG_URL}",
            "conn_password",
            ["postgresql://shoplite_order:", "@postgres:5432/shoplite"],
        ),
        (
            f"Authorization: Bearer {canaries.FAKE_BEARER_JWT}",
            "bearer",
            ["Authorization: Bearer "],
        ),
        (f"session {canaries.FAKE_BEARER_JWT} ok", "jwt", ["session ", " ok"]),
        (
            f"client key {canaries.FAKE_GOOGLE_API_KEY}",
            "google_api_key",
            ["client key "],
        ),
        (canaries.FAKE_PASSWORD_PAIR, "kv_secret", ["password="]),
        ("DB_PASSWORD=hunter2hunter2", "kv_secret", ["DB_PASSWORD="]),
        ("Secret: s3cr3t-value", "kv_secret", ["Secret: "]),
        ("token=abc.def.ghi&x=1", "kv_secret", ["token=", "&x=1"]),
        (
            '{"api_key": "abc123secretvalue", "n": 1}',
            "kv_secret",
            ['{"api_key": "', '", "n": 1}'],
        ),
        ("APIKEY='quoted value here'", "kv_secret", ["APIKEY='", "'"]),
        ("contact ops.team+alerts@example.com now", "email", ["contact ", " now"]),
        (f"blob {RANDOM_40} end", "high_entropy", ["blob ", " end"]),
        (f"padded {RANDOM_40}== end", "high_entropy", ["padded ", " end"]),
    ],
)
def test_every_type_redacted(text, kind, kept):
    result = redact(text)
    assert result.counts_by_type == {kind: 1}
    (tag,) = tags(result.text)
    assert re.fullmatch(rf"\[REDACTED:{kind}:[0-9a-f]{{8}}\]", tag)
    for piece in kept:
        assert piece in result.text


def test_conn_string_hash_is_of_password_only():
    result = redact(canaries.FAKE_PG_URL)
    password = canaries.CANARIES["pg_url_password"]
    assert password not in result.text
    assert redact(f"x {canaries.FAKE_PG_URL}").text.endswith(result.text)


# ------------------------------------------------------------------ kept as is


@pytest.mark.parametrize(
    "text",
    [
        "trace_id=4bf92f3577b34da6a3ce929d0e0e4736",
        "TraceID=4bf92f3577b34da6a3ce929d0e0e4736 SpanID=00f067aa0ba902b7",
        "job payment-4bf92f3577b34da6a3ce929d0e0e4736-Retry2",
        "otel_trace_4bf92f3577b34da6a3ce929d0e0e4736_00f067aa0ba902b7",
        "span 00f067aa0ba902b7 finished",
        "request 123e4567-e89b-12d3-a456-426614174000",
        "see E-L-002 and E-M-004, E-V-001",
        "http://localhost:16686/trace/4bf92f3577b34da6a3ce929d0e0e4736",
        "http_server_request_duration_seconds_count",
        "timeout calling payment",
        "Charge failed: rounding error for currency EUR",
        "input_tokens=100 thinking_token_count=3",
        '{"password": null, "token": ""}',
        "postgresql://reader@postgres:5432/shoplite",
        "image shoplite/payment:1.5.0 rolled out to payment-6f9c7d8b5-xk2p9",
    ],
)
def test_benign_text_unchanged(text):
    result = redact(text)
    assert result.text == text
    assert result.counts_by_type == {}


# ------------------------------------------------------------------ properties


def test_same_secret_same_tag_across_lines():
    key = canaries.FAKE_GOOGLE_API_KEY
    result = redact(f"first {key}\nsecond {key}")
    first, second = tags(result.text)
    assert first == second
    assert result.counts_by_type == {"google_api_key": 2}


def test_different_secrets_different_tags():
    a = redact("password=alpha-secret-1").text
    b = redact("password=bravo-secret-2").text
    assert tags(a) != tags(b)


def test_idempotent():
    text = "\n".join(
        [
            f"db {canaries.FAKE_PG_URL}",
            f"Authorization: Bearer {canaries.FAKE_BEARER_JWT}",
            f"api_key={canaries.FAKE_GOOGLE_API_KEY}",
            canaries.FAKE_PASSWORD_PAIR,
            '{"secret": "abc123"}',
            "mail ops@example.com",
            f"blob {RANDOM_40}",
            FAKE_PEM,
        ]
    )
    once = redact(text)
    twice = redact(once.text)
    assert twice.text == once.text
    assert twice.counts_by_type == {}
    assert sum(once.counts_by_type.values()) == 8


def test_redact_obj_nested_new_object_keys_untouched():
    original = {
        "password": ["ok", {"inner": f"api_key={canaries.FAKE_GOOGLE_API_KEY}"}],
        "n": 3,
        "flag": None,
        "pair": (canaries.FAKE_PASSWORD_PAIR, 1.5),
    }
    snapshot = copy.deepcopy(original)
    result = redact_obj(original)
    assert original == snapshot  # input not mutated
    assert result is not original and result["password"] is not original["password"]
    assert list(result) == ["password", "n", "flag", "pair"]
    assert result["password"][0] == "ok"
    assert tags(result["password"][1]["inner"])
    assert result["n"] == 3 and result["flag"] is None
    assert tags(result["pair"][0]) and result["pair"][1] == 1.5


def test_base64_with_slash_is_known_gap_unless_piece_is_long():
    # Documented gap (redaction.py docstring): "/" splits high_entropy candidates.
    short_pieces = "kJ8/2nQv+Xr7Lp/Zt4Wm9Yc3Bh6Fs1Dg5Ne0Ua2T"  # 40 chars, pieces < 32
    assert len(short_pieces) == 40
    assert redact(f"blob {short_pieces}").counts_by_type == {}
    # A "/"-separated piece of 32+ chars is still caught...
    assert redact(f"blob ab/{RANDOM_40}").counts_by_type == {"high_entropy": 1}
    # ...and so is the same string under a secret key.
    assert redact(f"secret={short_pieces}").counts_by_type == {"kv_secret": 1}


def test_entropy_threshold_separates_random_from_identifiers():
    assert shannon_entropy(RANDOM_40) >= 4.0
    assert shannon_entropy("http_server_request_duration_seconds_count") < 4.0


# ------------------------------------------------------------------ canaries


def test_shoplite_canaries_match_startup_notices():
    text = STARTUP_NOTICES.read_text(encoding="utf-8")
    for value in (
        canaries.FAKE_PG_URL,
        canaries.FAKE_BEARER_JWT,
        canaries.FAKE_GOOGLE_API_KEY,
    ):
        assert value in text


def test_canaries_found_before_and_removed_by_redact():
    lines = "\n".join(
        [
            f"connecting to order database {canaries.FAKE_PG_URL}",
            f"forwarding upstream requests with header Authorization: Bearer {canaries.FAKE_BEARER_JWT}",
            f"payment processor client initialised with api_key={canaries.FAKE_GOOGLE_API_KEY}",
            f"config loaded {canaries.FAKE_PASSWORD_PAIR}",
        ]
    )
    assert sorted(canaries.find_canaries(lines)) == sorted(canaries.CANARIES)
    assert len(canaries.CANARIES) == 4
    assert canaries.find_canaries(redact(lines).text) == []


def test_each_canary_removed_on_its_own():
    for value in (
        canaries.FAKE_PG_URL,
        canaries.FAKE_BEARER_JWT,
        canaries.FAKE_GOOGLE_API_KEY,
        canaries.FAKE_PASSWORD_PAIR,
    ):
        assert canaries.find_canaries(value)
        assert canaries.find_canaries(redact(value).text) == []


# ------------------------------------------------------------------ fixture pack


def test_minimal_pack_unchanged_by_redaction():
    raw = (FIXTURES / "s7_minimal_pack.json").read_text(encoding="utf-8")
    pack = json.loads(raw)
    redacted = redact_obj(pack)
    assert redacted == pack
    assert json.dumps(redacted) == json.dumps(pack)
