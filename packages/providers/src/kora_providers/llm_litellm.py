"""LiteLLM streaming client and deterministic MockLLMClient."""

import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from kora_providers.interfaces import LlmStreamEvent, LlmToolCall, LlmToolSpec, LlmUsage


class MockLLMClient:
    """Zero-cost deterministic LLM with simulated tool calls and token metrics."""

    async def stream_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str = "mock/voice-agent",
        fallback_models: list[str] | None = None,
        tools: list[LlmToolSpec] | None = None,
    ) -> AsyncIterator[LlmStreamEvent]:
        del fallback_models
        last_user = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                last_user = str(msg.get("content", "")).strip()
                break

        lowered = last_user.lower()
        tool_names = {t.name for t in (tools or [])}
        tool_calls: list[LlmToolCall] = []

        if not last_user:
            reply = "Hello! Thanks for calling. How can I help you today?"
        elif "goodbye" in lowered or "bye" in lowered or "that's all" in lowered:
            if "setDisposition" in tool_names:
                tool_calls.append(
                    LlmToolCall(
                        id=f"tc_{uuid4().hex[:8]}",
                        name="setDisposition",
                        arguments={"disposition": "interested", "sentiment": "positive"},
                    )
                )
            if "hangUp" in tool_names:
                tool_calls.append(
                    LlmToolCall(
                        id=f"tc_{uuid4().hex[:8]}",
                        name="hangUp",
                        arguments={"reason": "caller said goodbye"},
                    )
                )
            reply = "Thank you for calling! Have a great day. Goodbye."
        elif "transfer" in lowered or "human" in lowered or "agent" in lowered:
            if "setIntent" in tool_names:
                tool_calls.append(
                    LlmToolCall(
                        id=f"tc_{uuid4().hex[:8]}",
                        name="setIntent",
                        arguments={"intent": "escalation_request", "notes": last_user[:80]},
                    )
                )
            if "transferToHuman" in tool_names:
                tool_calls.append(
                    LlmToolCall(
                        id=f"tc_{uuid4().hex[:8]}",
                        name="transferToHuman",
                        arguments={"reason": "caller asked for a person"},
                    )
                )
            reply = "Let me get you over to a team member right now, one moment."
        elif "@" in last_user and "captureField" in tool_names:
            tool_calls.append(
                LlmToolCall(
                    id=f"tc_{uuid4().hex[:8]}",
                    name="captureField",
                    arguments={
                        "field": "email",
                        "value": last_user.split()[-1],
                        "heard": last_user,
                    },
                )
            )
            reply = "Got it, I have saved that detail. Is there anything else I can help with?"
        elif (
            "schedule" in lowered or "appointment" in lowered or "consult" in lowered
        ) and "setIntent" in tool_names:
            tool_calls.append(
                LlmToolCall(
                    id=f"tc_{uuid4().hex[:8]}",
                    name="setIntent",
                    arguments={"intent": "purchase_or_booking", "notes": last_user[:80]},
                )
            )
            reply = "I would be happy to help schedule that for you. What day and time works best?"
        else:
            reply = f"I heard you say: {last_user}. How would you like to proceed?"

        if tool_calls:
            yield LlmStreamEvent(tool_calls=tool_calls, model_used=model)

        midpoint = max(1, len(reply) // 2)
        yield LlmStreamEvent(text_delta=reply[:midpoint], model_used=model)
        yield LlmStreamEvent(text_delta=reply[midpoint:], model_used=model)
        yield LlmStreamEvent(
            usage=LlmUsage(
                input_tokens=max(16, len(last_user) // 2),
                cached_input_tokens=8,
                output_tokens=max(8, len(reply) // 4),
            ),
            model_used=model,
            done=True,
        )


class LiteLLMClient:
    """Provider-agnostic streaming LLM client via LiteLLM with ordered model fallbacks."""

    async def stream_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        fallback_models: list[str] | None = None,
        tools: list[LlmToolSpec] | None = None,
    ) -> AsyncIterator[LlmStreamEvent]:
        openai_tools = (
            [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters_json_schema,
                    },
                }
                for t in tools
            ]
            if tools
            else None
        )
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if openai_tools:
            kwargs["tools"] = openai_tools
        if fallback_models:
            kwargs["fallbacks"] = fallback_models

        import litellm

        stream = await litellm.acompletion(**kwargs)
        pending_tools: dict[int, dict[str, str]] = {}
        active_model = model
        usage: LlmUsage | None = None

        async for chunk in stream:
            if getattr(chunk, "model", None):
                active_model = str(chunk.model)
            chunk_usage = getattr(chunk, "usage", None)
            if chunk_usage is not None:
                prompt_details = getattr(chunk_usage, "prompt_tokens_details", None)
                cached = getattr(prompt_details, "cached_tokens", 0) if prompt_details else 0
                usage = LlmUsage(
                    input_tokens=int(getattr(chunk_usage, "prompt_tokens", 0) or 0),
                    cached_input_tokens=int(cached or 0),
                    output_tokens=int(getattr(chunk_usage, "completion_tokens", 0) or 0),
                )
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                yield LlmStreamEvent(text_delta=content, model_used=active_model)
            tc_deltas = getattr(delta, "tool_calls", None) or []
            for tc in tc_deltas:
                idx = int(getattr(tc, "index", 0) or 0)
                entry = pending_tools.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                if getattr(tc, "id", None):
                    entry["id"] = str(tc.id)
                fn = getattr(tc, "function", None)
                if fn is not None:
                    if getattr(fn, "name", None):
                        entry["name"] += str(fn.name)
                    if getattr(fn, "arguments", None):
                        entry["arguments"] += str(fn.arguments)

        parsed_calls: list[LlmToolCall] = []
        for idx in sorted(pending_tools):
            item = pending_tools[idx]
            try:
                args = json.loads(item["arguments"]) if item["arguments"] else {}
            except json.JSONDecodeError:
                args = {}
            parsed_calls.append(
                LlmToolCall(
                    id=item["id"] or f"tc_{uuid4().hex[:8]}",
                    name=item["name"],
                    arguments=args if isinstance(args, dict) else {},
                )
            )
        yield LlmStreamEvent(
            tool_calls=parsed_calls,
            usage=usage,
            model_used=active_model,
            done=True,
        )

