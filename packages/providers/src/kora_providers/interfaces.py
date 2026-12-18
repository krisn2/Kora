"""Provider abstractions for STT, TTS, LLM, Telephony, and Embeddings."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class LlmToolSpec:
    name: str
    description: str
    parameters_json_schema: dict[str, Any]


@dataclass(frozen=True)
class LlmToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LlmUsage:
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class LlmStreamEvent:
    text_delta: str = ""
    tool_calls: list[LlmToolCall] = field(default_factory=list)
    usage: LlmUsage | None = None
    model_used: str | None = None
    done: bool = False


class LlmClientProtocol(Protocol):
    def stream_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        fallback_models: list[str] | None = None,
        tools: list[LlmToolSpec] | None = None,
    ) -> AsyncIterator[LlmStreamEvent]: ...


class EmbeddingClientProtocol(Protocol):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...
