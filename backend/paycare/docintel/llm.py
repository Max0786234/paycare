"""Chat client for Hugging Face Inference Providers (OpenAI-compatible router).

Notes
- Structured output (response_format json_schema) support varies by provider/model; if the
  provider rejects it we retry once without it. The response is ALWAYS validated by Pydantic.
- Retries on 429 / 5xx / timeouts with backoff. Failures raise LLMError (the run then fails
  visibly and the invoice goes to human review — never silently).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx


class LLMError(Exception):
    pass


@dataclass
class LLMResponse:
    content: str
    model: str
    provider: str
    latency_ms: int
    usage: dict[str, Any] = field(default_factory=dict)
    structured: bool = True


class ChatClient(Protocol):
    model: str

    def complete(self, messages: list[dict], json_schema: dict | None) -> LLMResponse: ...


class OpenAICompatibleClient:
    """Chat completions over any OpenAI-compatible endpoint (Groq, Hugging Face router, …)."""

    def __init__(self, token: str, model: str, base_url: str = "https://router.huggingface.co/v1",
                 timeout: float = 120.0, max_retries: int = 3, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep, provider: str = "huggingface"):
        self.provider = provider
        if not token:
            raise LLMError("LLM API key is not configured (set LLM_API_KEY or HF_TOKEN)")
        if not model:
            raise LLMError("No model configured for extraction")
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._client = httpx.Client(timeout=timeout, transport=transport,
                                    headers={"Authorization": f"Bearer {token}"})
        self._retries = max_retries
        self._sleep = sleep

    def complete(self, messages: list[dict], json_schema: dict | None) -> LLMResponse:
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": 8192}
        structured = json_schema is not None
        if structured:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "invoice", "schema": json_schema, "strict": False}}
        attempt = 0
        while True:
            attempt += 1
            started = time.perf_counter()
            try:
                r = self._client.post(self._url, json=body)
            except httpx.TimeoutException as exc:
                if attempt <= self._retries:
                    self._sleep(2 * attempt)
                    continue
                raise LLMError(f"LLM request timed out after {attempt} attempts") from exc
            except httpx.HTTPError as exc:
                raise LLMError(f"LLM request failed: {exc.__class__.__name__}") from exc
            latency = int((time.perf_counter() - started) * 1000)
            if r.status_code == 400 and structured and (
                    "response_format" in r.text.lower() or "json_validate_failed" in r.text
                    or "failed to generate json" in r.text.lower()):
                # Constrained decoding unsupported or failed for this input: fall back to plain JSON
                # mode with the schema stated in the prompt. Output is still validated by Pydantic.
                body["response_format"] = {"type": "json_object"}
                body["messages"] = messages + [{"role": "system", "content": (
                    "Return ONE flat JSON object that conforms exactly to this JSON Schema (same keys, "
                    "no nesting other than 'lines' and 'regions'; use null when a value is not printed):\n"
                    + json.dumps(json_schema))}]
                structured = False
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt <= self._retries:
                self._sleep(_retry_delay(r, attempt))
                continue
            if r.status_code >= 400:
                raise LLMError(f"LLM provider returned HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
            try:
                content = data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError("Malformed LLM response (no choices[0].message.content)") from exc
            return LLMResponse(content=content, model=data.get("model", self.model), provider=self.provider,
                               latency_ms=latency, usage=data.get("usage") or {}, structured=structured)


HFChatClient = OpenAICompatibleClient  # backwards-compatible name

MAX_RETRY_WAIT = 60.0


def _retry_delay(r: httpx.Response, attempt: int) -> float:
    """Honour the provider's stated wait (Retry-After header or 'try again in 15.6s'), capped."""
    header = r.headers.get("retry-after")
    if header:
        try:
            return min(MAX_RETRY_WAIT, float(header) + 0.5)
        except ValueError:
            pass
    m = re.search(r"try again in (?:(\d+)m)?([\d.]+)s", r.text)
    if m:
        return min(MAX_RETRY_WAIT, round(float(m.group(1) or 0) * 60 + float(m.group(2)) + 0.5, 1))
    return 2.0 * attempt
