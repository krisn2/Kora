"""Langfuse v5 OpenTelemetry tracing wrapper controlled by TRACING_ENABLED."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any


class _NoOpObservation:
    def update(self, **_kwargs: Any) -> None:
        return None


class VoiceTracer:
    """Emits OpenTelemetry spans/generations to Langfuse v5 when TRACING_ENABLED=true."""

    def __init__(self, *, enabled: bool = False) -> None:
        self.enabled = enabled

    @contextmanager
    def observe_call(
        self,
        *,
        call_sid: str,
        org_id: str | None,
        provider: str,
        direction: str,
    ) -> Iterator[Any]:
        if not self.enabled:
            yield _NoOpObservation()
            return
        from langfuse import get_client

        client = get_client()
        with client.start_as_current_observation(
            as_type="span",
            name=f"voice.call:{call_sid}",
            input={
                "call_sid": call_sid,
                "org_id": org_id,
                "provider": provider,
                "direction": direction,
            },
        ) as span:
            yield span

    @contextmanager
    def observe_generation(
        self,
        *,
        name: str,
        model: str,
        prompt_version: str | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> Iterator[Any]:
        if not self.enabled:
            yield _NoOpObservation()
            return
        from langfuse import get_client

        client = get_client()
        with client.start_as_current_observation(
            as_type="generation",
            name=name,
            model=model,
            input=messages,
            metadata={"prompt_version": prompt_version} if prompt_version else None,
        ) as gen:
            yield gen

    @contextmanager
    def observe_span(self, *, name: str, input_data: dict[str, Any] | None = None) -> Iterator[Any]:
        if not self.enabled:
            yield _NoOpObservation()
            return
        from langfuse import get_client

        client = get_client()
        with client.start_as_current_observation(
            as_type="span",
            name=name,
            input=input_data,
        ) as span:
            yield span
