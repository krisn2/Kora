"""Turn-end detection: heuristic mid-thought detector, latency-budgeted wrapper, composite."""

import asyncio
import re
from dataclasses import dataclass
from typing import Protocol

TRAILING_FILLER_PATTERN = re.compile(
    r"\b(and|so|but|or|because|um+|uh+|like|well|then)[.,]?$", re.IGNORECASE
)


def ends_mid_thought(text: str) -> bool:
    return bool(TRAILING_FILLER_PATTERN.search(text.strip()))


@dataclass(frozen=True)
class TurnEndInput:
    text: str
    silence_ms: int = 0


@dataclass(frozen=True)
class TurnEndDecision:
    done: bool
    by: str
    reason: str | None = None


class TurnEndDetector(Protocol):
    @property
    def name(self) -> str: ...
    async def decide(self, inp: TurnEndInput) -> TurnEndDecision: ...


class HeuristicTurnDetector:
    name = "heuristic"

    async def decide(self, inp: TurnEndInput) -> TurnEndDecision:
        if ends_mid_thought(inp.text):
            return TurnEndDecision(done=False, by=self.name, reason="mid-thought")
        return TurnEndDecision(done=True, by=self.name)


class BudgetedTurnDetector:
    """Wraps an optional semantic refiner with a strict latency budget and fallback."""

    def __init__(
        self,
        refiner: TurnEndDetector,
        fallback: TurnEndDetector,
        budget_ms: int = 120,
    ) -> None:
        self._refiner = refiner
        self._fallback = fallback
        self._budget_s = budget_ms / 1000.0
        self.name = f"budgeted({refiner.name})"

    async def decide(self, inp: TurnEndInput) -> TurnEndDecision:
        try:
            return await asyncio.wait_for(self._refiner.decide(inp), timeout=self._budget_s)
        except Exception:
            return await self._fallback.decide(inp)


class CompositeTurnDetector:
    """Runs cheap zero-I/O heuristic first; invokes refiner only when heuristic says done."""

    def __init__(
        self,
        heuristic: TurnEndDetector,
        refiner: TurnEndDetector | None = None,
    ) -> None:
        self._heuristic = heuristic
        self._refiner = refiner
        self.name = f"composite({heuristic.name}+{refiner.name})" if refiner else heuristic.name

    async def decide(self, inp: TurnEndInput) -> TurnEndDecision:
        base = await self._heuristic.decide(inp)
        if not base.done or self._refiner is None:
            return base
        return await self._refiner.decide(inp)
