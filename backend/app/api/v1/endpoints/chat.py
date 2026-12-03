"""Module 3: AI Decision-Support Chatbot."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.api.deps import OptionalBusinessId
from app.core.config import settings
from app.schemas.chat import ChatRequest
from app.services.chatbot import (
    answer, answer_from_stats, facts_for_llm, facts_for_llm_from_stats,
)
from app.services.dataset_store import load_dataset_stats
from app.services.llm import LLMClient, LLMError, rewrite_answer
from app.services.upload_manager import UploadError

router = APIRouter()
log = logging.getLogger(__name__)


def _client() -> LLMClient | None:
    return LLMClient.from_settings(settings.LLM_PROVIDER, settings.LLM_API_KEY, settings.LLM_MODEL,
                                   settings.LLM_BASE_URL, settings.LLM_TIMEOUT_SECONDS)


def run_chat(payload: ChatRequest, client: LLMClient | None, business_id=None) -> dict:
    ctx = payload.context.model_dump() if payload.context else None
    if payload.dataset_id:
        try:
            manifest, campaigns, daily = load_dataset_stats(payload.dataset_id, business_id=business_id)
        except UploadError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
        result = answer_from_stats(
            payload.question, manifest["overall_summary"], campaigns, daily, ctx, payload.currency_symbol
        )
        def facts_fn():
            return facts_for_llm_from_stats(
                manifest["overall_summary"], campaigns, daily, payload.currency_symbol
            )
    else:
        records = [r.model_dump(mode="json") for r in payload.records]
        result = answer(payload.question, records, ctx, payload.currency_symbol)

        def facts_fn():
            return facts_for_llm(records, payload.currency_symbol)

    result["rules_answer"] = result["answer"]
    if client is None:
        return result
    try:
        out = rewrite_answer(
            client, payload.question, result["answer"], facts_fn(),
            [t.model_dump() for t in payload.history],
        )
        result.update(answer=out["text"], engine="llm", model=client.model,
                      usage={k: out[k] for k in ("prompt_tokens", "completion_tokens", "latency_ms")})
    except LLMError as exc:
        # The grounded rules answer is always a valid response, so the user still gets one.
        log.warning("LLM rewrite failed, using rules answer: %s", exc)
        result["llm_error"] = str(exc)
    return result


@router.get("/status")
def chat_status():
    """Whether answers are written by an LLM or come straight from the rules engine."""
    client = _client()
    return {"llm_enabled": client is not None, "provider": client.provider if client else None,
            "model": client.model if client else None}


@router.post("")
def chat(payload: ChatRequest, business_id: OptionalBusinessId = None):
    """Answer a business question about the supplied records or dataset_id. Every figure comes from the analysis engines."""
    return run_chat(payload, _client(), business_id=business_id)
