"""Minimal OpenAI-compatible chat client with JSON output, retries and usage accounting."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from openai import APIStatusError, BadRequestError, OpenAI, RateLimitError

from finguard.common.config import CopilotSettings


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0

    def add(self, other: Usage) -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.seconds += other.seconds

    def cost(self, settings: CopilotSettings) -> float:
        return (
            self.prompt_tokens * settings.price_in + self.completion_tokens * settings.price_out
        ) / 1e6


@dataclass
class ChatResult:
    content: dict[str, Any]
    usage: Usage = field(default_factory=Usage)


class ChatClient:
    def __init__(self, settings: CopilotSettings, model: str | None = None) -> None:
        if settings.api_key is None:
            raise ValueError("FINGUARD_COPILOT__API_KEY is not set")
        self.settings = settings
        self.model = model or settings.model
        self.client = OpenAI(
            api_key=settings.api_key.get_secret_value(), base_url=settings.base_url, timeout=60
        )

    def json(self, system: str, user: str, retries: int = 4) -> ChatResult:
        """Chat completion in JSON mode; retries on rate limits and malformed JSON."""
        last: Exception | None = None
        for attempt in range(retries):
            start = time.perf_counter()
            try:
                resp = self.client.chat.completions.create(
                    model=self.model,
                    temperature=self.settings.temperature,
                    response_format={"type": "json_object"},
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                )
                usage = Usage(
                    calls=1,
                    prompt_tokens=resp.usage.prompt_tokens if resp.usage else 0,
                    completion_tokens=resp.usage.completion_tokens if resp.usage else 0,
                    seconds=time.perf_counter() - start,
                )
                return ChatResult(json.loads(resp.choices[0].message.content or "{}"), usage)
            except RateLimitError as exc:  # free tiers: back off and retry
                last = exc
                time.sleep(min(60.0, 5.0 * 2**attempt))
            except json.JSONDecodeError as exc:
                last = exc
            except BadRequestError as exc:
                # Groq's JSON mode occasionally fails to produce valid JSON: retry
                if "Failed to generate JSON" not in str(exc):
                    raise
                last = exc
            except APIStatusError as exc:
                if exc.status_code < 500:
                    raise
                last = exc
                time.sleep(2.0 * (attempt + 1))
        raise RuntimeError(f"LLM call failed after {retries} attempts: {last}")
