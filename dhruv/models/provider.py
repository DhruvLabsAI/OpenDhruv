"""Model provider abstraction.

Every LLM backend implements this interface so the orchestrator never
imports a vendor SDK directly. Add a new provider by subclassing
ModelProvider and registering it in router.py.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ChatMessage:
    role: Role
    content: str


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelResponse:
    content: str
    model: str
    provider: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


class ModelProviderError(RuntimeError):
    """Raised when a provider can't be reached, isn't configured, or errors."""


class ModelProvider(ABC):
    name: str

    @abstractmethod
    async def generate(self, messages: list[ChatMessage]) -> ModelResponse:
        """Return a complete response for the given message history."""

    async def stream(self, messages: list[ChatMessage]) -> AsyncIterator[str]:
        """Default streaming shim: providers can override for real token streaming."""
        response = await self.generate(messages)
        yield response.content
