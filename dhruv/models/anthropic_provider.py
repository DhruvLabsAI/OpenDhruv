from __future__ import annotations

from dhruv.models.provider import ChatMessage, ModelProvider, ModelProviderError, ModelResponse


class AnthropicProvider(ModelProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str = "claude-sonnet-5"):
        if not api_key:
            raise ModelProviderError("ANTHROPIC_API_KEY is not set")
        try:
            from anthropic import AsyncAnthropic
        except ImportError as e:
            raise ModelProviderError(
                "anthropic package is not installed"
            ) from e
        self._client = AsyncAnthropic(api_key=api_key)
        self._model = model

    async def generate(self, messages: list[ChatMessage]) -> ModelResponse:
        system = "\n".join(m.content for m in messages if m.role == "system") or None
        turns = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        try:
            resp = await self._client.messages.create(
                model=self._model,
                max_tokens=1024,
                system=system,
                messages=turns,
            )
        except Exception as e:
            raise ModelProviderError(f"Anthropic request failed: {e}") from e
        content = "".join(block.text for block in resp.content if getattr(block, "type", None) == "text")
        return ModelResponse(content=content, model=self._model, provider=self.name)
