from __future__ import annotations

from dhruv.models.provider import ChatMessage, ModelProvider, ModelProviderError, ModelResponse


class OpenAIProvider(ModelProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        if not api_key:
            raise ModelProviderError("OPENAI_API_KEY is not set")
        try:
            from openai import AsyncOpenAI
        except ImportError as e:
            raise ModelProviderError(
                "openai package is not installed"
            ) from e
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model

    async def generate(self, messages: list[ChatMessage]) -> ModelResponse:
        try:
            resp = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": m.role, "content": m.content} for m in messages],
            )
        except Exception as e:
            raise ModelProviderError(f"OpenAI request failed: {e}") from e
        content = resp.choices[0].message.content or ""
        return ModelResponse(content=content, model=self._model, provider=self.name)
