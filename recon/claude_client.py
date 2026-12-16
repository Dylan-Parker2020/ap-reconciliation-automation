"""Thin wrapper around the Anthropic Python SDK used by the optional --ai mode.

Every tool in this portfolio runs fully offline by default. Pass --ai to have
Claude do the judgement-heavy part (reading contracts, writing narratives).
Credentials: run `ant auth login`, or set ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import json
import os

MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")


class ClaudeError(RuntimeError):
    pass


def _client():
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise ClaudeError("Install the SDK first: pip install anthropic") from exc
    return anthropic.Anthropic()


def _call(system: str, user: str, output_config: dict, max_tokens: int):
    import anthropic

    try:
        resp = _client().beta.messages.create(
            model=MODEL,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # rerun on a fallback model if a safety classifier declines
            output_config=output_config,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.AuthenticationError as exc:
        raise ClaudeError("No valid credentials: run `ant auth login` or set ANTHROPIC_API_KEY") from exc
    except anthropic.RateLimitError as exc:
        raise ClaudeError("Rate limited after retries; try again shortly") from exc
    except anthropic.APIStatusError as exc:
        raise ClaudeError(f"API error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise ClaudeError("Could not reach the Claude API") from exc

    if resp.stop_reason == "refusal":
        raise ClaudeError("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise ClaudeError("Response was cut off; raise max_tokens")
    text = "".join(b.text for b in resp.content if b.type == "text")
    if not text:
        raise ClaudeError("Empty response")
    return text


def ask_json(system: str, user: str, schema: dict, *, effort: str = "medium", max_tokens: int = 16000) -> dict:
    """Ask Claude for output that is guaranteed to match a JSON schema."""
    text = _call(
        system,
        user,
        {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        max_tokens,
    )
    return json.loads(text)


def ask_text(system: str, user: str, *, effort: str = "medium", max_tokens: int = 8000) -> str:
    """Ask Claude for plain prose (summaries, memos, narratives)."""
    return _call(system, user, {"effort": effort}, max_tokens).strip()
