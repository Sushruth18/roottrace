"""The only module that imports the Google GenAI SDK (see CLAUDE.md).

Day-1 stub: one call per invocation, SDK retries off. Bounded retries (max 3
attempts), daily-cap accounting and error mapping land here next.
"""

from __future__ import annotations

import os
from typing import Any

from google import genai
from google.genai import types
from google.genai.errors import APIError

__all__ = ["APIError", "GenerateResult", "generate_json", "make_client"]

GenerateResult = types.GenerateContentResponse

_TIMEOUT_MS = 120_000


def make_client() -> genai.Client:
    """Client with SDK retries disabled. Reads GEMINI_API_KEY from the environment."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set (put it in .env)")
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=_TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def generate_json(
    client: genai.Client,
    *,
    model: str,
    system_instruction: str,
    contents: str,
    response_json_schema: dict[str, Any],
    max_output_tokens: int = 4096,
    thinking_level: str = "low",
) -> GenerateResult:
    """Exactly one generate_content call with JSON structured output. No retries.

    thinking_level defaults to 'low' (blueprint): thinking tokens share the
    max_output_tokens budget, so higher levels risk truncated JSON.
    """
    return client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_json_schema=response_json_schema,
            max_output_tokens=max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=thinking_level.upper()),
        ),
    )
