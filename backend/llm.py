"""LLM clients: a common interface, a scripted client (simulated) and a Foundry client."""
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import requests

MAX_HTTP_RETRIES = 6

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMClient(Protocol):
    kind: str  # "foundry" or "simulated"

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse: ...


class ScriptedLLM:
    """Returns pre-defined responses. Runs using it are labelled simulated."""

    kind = "simulated"

    def __init__(self, responses: list[LLMResponse]):
        self._responses = list(responses)
        self.requests: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        self.requests.append(messages)
        if not self._responses:
            raise RuntimeError("ScriptedLLM has no more responses")
        return self._responses.pop(0)


class FoundryConfigError(RuntimeError):
    pass


class ContentFilterError(RuntimeError):
    """The provider's content filter rejected the request."""


class FoundryClient:
    """Calls an OpenAI-compatible chat-completions endpoint hosted in Microsoft Foundry.

    AI_FOUNDRY_ENDPOINT must be the base URL from our Foundry project's connection
    example (the URL that ends before /chat/completions). The request shape
    (api-key header, model in body) must be verified against that example.
    """

    kind = "foundry"

    def __init__(self, endpoint: str | None = None, api_key: str | None = None, model: str | None = None,
                 timeout: float = 60.0):
        self.endpoint = (endpoint or os.getenv("AI_FOUNDRY_ENDPOINT", "")).rstrip("/")
        self.api_key = api_key or os.getenv("AI_FOUNDRY_KEY", "")
        self.model = model or os.getenv("AI_CHAT_MODEL", "")
        self.timeout = timeout
        self.http_retries = 0
        self.rate_limit_retries = 0
        # gpt-6-luna rejects function tools on chat completions unless reasoning_effort is "none".
        self.reasoning_effort = os.getenv("AI_REASONING_EFFORT", "none")
        if not (self.endpoint and self.api_key and self.model) or "<" in self.endpoint:
            raise FoundryConfigError("Set AI_FOUNDRY_ENDPOINT, AI_FOUNDRY_KEY and AI_CHAT_MODEL in .env")

    def _post(self, body: dict):
        """POST with bounded retry on rate limiting (429) and transient 5xx. Rejected calls carry no tokens."""
        for attempt in range(MAX_HTTP_RETRIES + 1):
            response = requests.post(
                f"{self.endpoint}/chat/completions",
                headers={"api-key": self.api_key, "Content-Type": "application/json"},
                json=body,
                timeout=self.timeout,
            )
            if response.status_code == 429:
                self.rate_limit_retries += 1
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == MAX_HTTP_RETRIES:
                return response
            self.http_retries += 1
            try:
                delay = float(response.headers.get("Retry-After", ""))
            except ValueError:
                delay = 2.0 * (attempt + 1)
            time.sleep(min(delay, 30.0))
        return response

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMResponse:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        response = self._post(body)
        if not response.ok:
            if response.status_code == 400 and "content_filter" in response.text:
                # Provider rejection; the filtered prompt text is deliberately not kept in the error.
                raise ContentFilterError("Foundry HTTP 400: content_filter (provider rejected the prompt)")
            raise RuntimeError(f"Foundry HTTP {response.status_code}: {response.text[:500]}")
        payload = response.json()
        message = payload["choices"][0]["message"]
        usage = payload.get("usage") or {}

        calls = []
        for call in message.get("tool_calls") or []:
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except ValueError:
                arguments = {"__invalid__": call["function"].get("arguments")}
            calls.append(ToolCall(call["id"], call["function"]["name"], arguments))
        return LLMResponse(
            content=message.get("content"),
            tool_calls=calls,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )


def estimate_cost(input_tokens: int | None, output_tokens: int | None) -> str:
    """Cost only when pricing and its date are configured; never zero otherwise."""
    price_in = os.getenv("AI_PRICE_INPUT_PER_1K")
    price_out = os.getenv("AI_PRICE_OUTPUT_PER_1K")
    price_date = os.getenv("AI_PRICE_DATE")
    if not (price_in and price_out and price_date) or input_tokens is None or output_tokens is None:
        return "Cost unavailable"
    cost = input_tokens / 1000 * float(price_in) + output_tokens / 1000 * float(price_out)
    return f"{cost:.6f} (pricing as of {price_date})"
