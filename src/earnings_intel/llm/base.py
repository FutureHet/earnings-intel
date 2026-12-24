"""LLMClient protocol and response metadata envelope."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class LLMResponse:
    """Raw structured completion plus token and cost accounting."""

    text: str
    model: str
    provider: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class LLMClient(Protocol):
    """Provider-agnostic generation interface for commentary synthesis."""

    def generate(self, system_prompt: str, user_prompt: str) -> LLMResponse:
        """Generate a completion given system and user instructions."""
