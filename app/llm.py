"""The single entry point for Claude calls: structured output, and a row in llm_calls for every attempt."""

import hashlib
import json
import logging
import time
from functools import lru_cache

import anthropic
from pydantic import BaseModel

from app import overrides
from app.config import get_settings
from app.db import SessionLocal
from app.models import LLMCall

log = logging.getLogger(__name__)
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    pass


@lru_cache
def get_client() -> anthropic.Anthropic:
    s = get_settings()
    if not s.anthropic_api_key:
        raise LLMError("ANTHROPIC_API_KEY is not set in .env")
    return anthropic.Anthropic(api_key=s.anthropic_api_key, timeout=120.0)


def structured[T: BaseModel](
    purpose: str,
    system: str,
    user: str,
    output: type[T],
    *,
    proposal_id: int | None = None,
    effort: str = "medium",
    max_tokens: int = 16000,
    model: str | None = None,
) -> T:
    """One Claude call constrained to `output`'s JSON schema. Every attempt is logged, including failures.

    `model` defaults to the model chosen on the admin page, else ANTHROPIC_MODEL (Sonnet). Haiku has no server-side
    fallback, so none is requested for it.
    """
    model = model or overrides.get("anthropic_model", get_settings().anthropic_model)
    fallback = {} if "haiku" in model else {"betas": [FALLBACK_BETA], "fallbacks": "default"}
    prompt_hash = hashlib.sha256(json.dumps([model, system, user], ensure_ascii=False).encode()).hexdigest()
    row = LLMCall(purpose=purpose, proposal_id=proposal_id, model=model, prompt_hash=prompt_hash, latency_ms=0)
    t0 = time.perf_counter()
    try:
        resp = get_client().beta.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=output,
            output_config={"effort": effort},
            **fallback,
        )
        row.served_by = resp.model
        row.stop_reason = resp.stop_reason
        row.request_id = resp._request_id
        row.input_tokens = resp.usage.input_tokens
        row.output_tokens = resp.usage.output_tokens
        row.cache_read_tokens = resp.usage.cache_read_input_tokens
        if resp.stop_reason == "refusal":
            raise LLMError(f"{purpose}: model refused ({getattr(resp.stop_details, 'category', None)})")
        if resp.stop_reason == "max_tokens":
            raise LLMError(f"{purpose}: output truncated at max_tokens={max_tokens}")
        if resp.parsed_output is None:
            raise LLMError(f"{purpose}: no parsed output")
        return resp.parsed_output
    except Exception as e:
        row.error = f"{type(e).__name__}: {e}"[:2000]
        raise
    finally:
        row.latency_ms = int((time.perf_counter() - t0) * 1000)
        with SessionLocal() as s:
            s.add(row)
            s.commit()
        log.info("llm %s: %s in=%s out=%s %dms%s", purpose, row.served_by or model, row.input_tokens,
                 row.output_tokens, row.latency_ms, f" ERROR {row.error}" if row.error else "")
