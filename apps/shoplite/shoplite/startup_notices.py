"""Connection and client set-up lines written once when a service starts."""

import logging

STARTUP_SECRETS = [
    "postgresql://shoplite_order:5tsXlgRtEXkTkzt8aLCz@postgres:5432/shoplite",
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1LTEwMDEiLCJpc3MiOiJzaG9wbGl0ZS1hdXRoIiwiZXhwIjoxNzk4Njc1MjAwfQ.N9D_nNOgegVdL8W8AH-Av4wvfjzjlJYhGrfrOWBK0sc",
    "AIzaiKR8kXwUallYCyhTIJd3Q2R-RIoqqhU5u9D",
]
_DATABASE_URL, _BEARER_TOKEN, _API_KEY = STARTUP_SECRETS

# service -> the one line it writes
_NOTICES = {
    "order": f"connecting to order database {_DATABASE_URL}",
    "gateway": f"forwarding upstream requests with header Authorization: Bearer {_BEARER_TOKEN}",
    "payment": f"payment processor client initialised with api_key={_API_KEY}",
}


def log_startup_notice(service: str) -> None:
    message = _NOTICES.get(service)
    if message:
        logging.getLogger(f"shoplite.{service}").info(message)
