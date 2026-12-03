"""Optional LLM layer for Module 3.

The rules engine (``chatbot.answer``) always produces the grounded answer. When an LLM is configured,
it may rewrite that answer more conversationally using ONLY pre-formatted facts from the analysis.
Tables, evidence and suggestions always stay the rules engine's, and any LLM error falls back to it.

Providers
---------
- ``anthropic``: Anthropic Messages API (``LLM_API_KEY`` required; ``LLM_MODEL`` defaults below).
- ``openai``: any OpenAI-compatible Chat Completions endpoint, including local servers such as
  Ollama (``LLM_BASE_URL=http://localhost:11434/v1``, no key needed) or vLLM. ``LLM_MODEL`` required.

Uses only the standard library so the optional feature adds no dependency.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"
MAX_ANSWER_TOKENS = 600

SYSTEM_PROMPT = """You are MarketMind, a marketing analyst helping a business owner understand their ad campaigns.

Rules:
- Use ONLY the facts in the FACTS block and the DRAFT ANSWER. Never invent numbers, campaigns, dates or causes.
- Copy figures exactly as written in the facts (they are already formatted).
- If the facts do not answer the question, say what you can answer instead.
- Lead with the direct answer, then the evidence, then the action. Under 150 words.
- Plain text. You may use "- " bullets and **bold**. No headings, tables or code.
- The draft answer is correct; improve its clarity and tone, keep its recommendation."""


class LLMError(RuntimeError):
    pass


@dataclass
class LLMClient:
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    timeout: float = 20.0

    @classmethod
    def from_settings(cls, provider: str, api_key: str, model: str, base_url: str, timeout: float) -> "LLMClient | None":
        """Return a client when the configuration is usable, else None (the chatbot then uses rules only)."""
        provider = (provider or "").strip().lower()
        if provider == "anthropic" and api_key:
            return cls("anthropic", model or DEFAULT_ANTHROPIC_MODEL, api_key, base_url or "https://api.anthropic.com", timeout)
        if provider in ("openai", "openai_compatible", "local") and model and (api_key or base_url):
            return cls("openai", model, api_key, base_url or "https://api.openai.com/v1", timeout)
        return None

    def _post(self, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:  # noqa: S310 (URL comes from server config)
                return json.loads(res.read().decode())
        except urllib.error.HTTPError as exc:
            raise LLMError(f"LLM provider returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError("LLM provider unreachable") from exc
        except json.JSONDecodeError as exc:
            raise LLMError("LLM provider returned invalid JSON") from exc

    def complete(self, system: str, messages: list[dict[str, str]]) -> dict[str, Any]:
        start = time.monotonic()
        if self.provider == "anthropic":
            data = self._post(f"{self.base_url.rstrip('/')}/v1/messages",
                              {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                              {"model": self.model, "max_tokens": MAX_ANSWER_TOKENS, "system": system, "messages": messages})
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            usage = data.get("usage", {})
            tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
        else:
            headers = {"authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            data = self._post(f"{self.base_url.rstrip('/')}/chat/completions", headers,
                              {"model": self.model, "max_tokens": MAX_ANSWER_TOKENS, "temperature": 0.2,
                               "messages": [{"role": "system", "content": system}, *messages]})
            choices = data.get("choices") or [{}]
            text = (choices[0].get("message") or {}).get("content") or ""
            usage = data.get("usage", {})
            tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
        if not text.strip():
            raise LLMError("LLM provider returned an empty answer")
        return {"text": text.strip(), "prompt_tokens": tokens[0], "completion_tokens": tokens[1],
                "latency_ms": int((time.monotonic() - start) * 1000)}


def rewrite_answer(client: LLMClient, question: str, draft: str, facts: dict[str, Any],
                   history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Ask the LLM to answer from facts + draft. Raises LLMError on any provider problem."""
    msgs: list[dict[str, str]] = []
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:2000]})
    # Providers require the conversation to start with a user turn.
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    # Roles must alternate and the new question is a user turn, so drop a trailing user turn
    # and collapse any repeated roles.
    while msgs and msgs[-1]["role"] == "user":
        msgs.pop()
    msgs = [m for i, m in enumerate(msgs) if i == 0 or m["role"] != msgs[i - 1]["role"]]
    msgs.append({"role": "user", "content": f"FACTS:\n{json.dumps(facts, ensure_ascii=False)}\n\n"
                                            f"DRAFT ANSWER:\n{draft}\n\nQUESTION:\n{question}"})
    return client.complete(SYSTEM_PROMPT, msgs)
