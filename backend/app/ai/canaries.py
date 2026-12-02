"""FAKE secrets (canaries) planted to prove redaction works. NOT real credentials.

The first three are copied verbatim from apps/shoplite/shoplite/startup_notices.py,
which logs them at service start; tests/test_redaction.py fails if either copy
changes. This whole file is exempt from gitleaks, so it holds only the canary
constants, find_canaries() and scan_for_canaries().
"""

FAKE_PG_URL = "postgresql://shoplite_order:5tsXlgRtEXkTkzt8aLCz@postgres:5432/shoplite"
FAKE_BEARER_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1LTEwMDEiLCJpc3MiOiJzaG9wbGl0ZS1hdXRoIiwiZXhwIjoxNzk4Njc1MjAwfQ.N9D_nNOgegVdL8W8AH-Av4wvfjzjlJYhGrfrOWBK0sc"
FAKE_GOOGLE_API_KEY = "AIzaiKR8kXwUallYCyhTIJd3Q2R-RIoqqhU5u9D"
FAKE_PASSWORD_PAIR = "password=FAKE_CANARY_Zq7Lm2Xv9Tr4"

# canary name -> the secret part that must never reach Gemini
CANARIES: dict[str, str] = {
    "pg_url_password": FAKE_PG_URL.split("://", 1)[1].split("@", 1)[0].split(":", 1)[1],
    "bearer_jwt": FAKE_BEARER_JWT,
    "google_api_key": FAKE_GOOGLE_API_KEY,
    "password_pair": FAKE_PASSWORD_PAIR.split("=", 1)[1],
}


def find_canaries(text: str) -> list[str]:
    """Names of canaries whose secret part appears in `text`."""
    return [name for name, secret in CANARIES.items() if secret in text]


def scan_for_canaries(text: str) -> list[str]:
    """Sorted names of canaries whose secret part appears in `text`; [] if clean.

    The public check for anything about to leave the process or already stored
    (evidence packs, prompts in llm_calls). Any non-empty result is a leak.
    """
    return sorted(find_canaries(text))
