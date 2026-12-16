"""LLM backends: real Claude via the Anthropic API, or an offline mock."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_MODEL = "claude-sonnet-5-5"


@dataclass
class LLMResponse:
    text: str
    tool_calls: list = field(default_factory=list)  # [{"id","name","input"}]
    content: list = field(default_factory=list)      # assistant blocks as dicts


class MockLLM:
    """Offline mode. Agents and the coordinator use deterministic logic instead of calling a model."""
    is_mock = True

    def complete(self, *a, **k):
        raise RuntimeError("MockLLM cannot generate text")


class AnthropicLLM:
    is_mock = False

    def __init__(self, model: str | None = None):
        import anthropic  # imported lazily so offline mode needs no dependency

        self.client = anthropic.Anthropic()
        self.model = model or os.getenv("CREW_MODEL", DEFAULT_MODEL)

    def complete(self, system: str, messages: list, tools: list | None = None, max_tokens: int = 1500) -> LLMResponse:
        kwargs = dict(model=self.model, max_tokens=max_tokens, system=system, messages=messages)
        if tools:
            kwargs["tools"] = tools
        resp = self.client.messages.create(**kwargs)
        text, calls, content = "", [], []
        for b in resp.content:
            if b.type == "text":
                text += b.text
                content.append({"type": "text", "text": b.text})
            elif b.type == "tool_use":
                calls.append({"id": b.id, "name": b.name, "input": b.input})
                content.append({"type": "tool_use", "id": b.id, "name": b.name, "input": b.input})
        return LLMResponse(text=text.strip(), tool_calls=calls, content=content)


def make_llm(force_mock: bool = False, model: str | None = None):
    if force_mock or not os.getenv("ANTHROPIC_API_KEY"):
        return MockLLM()
    return AnthropicLLM(model)
