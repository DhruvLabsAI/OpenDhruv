from __future__ import annotations

import httpx

from dhruv.models.provider import ChatMessage, ModelProvider, ModelProviderError, ModelResponse


class OllamaProvider(ModelProvider):
    """Local, offline inference via Ollama's HTTP API (default localhost:11434)."""

    name = "ollama"

    def __init__(self, base_url: str = "http://localhost:11434", model: str = "llama3.1"):
        self._base_url = base_url.rstrip("/")
        self._model = model

    async def generate(self, messages: list[ChatMessage]) -> ModelResponse:
        payload = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                resp = await client.post(f"{self._base_url}/api/chat", json=payload)
                resp.raise_for_status()
        except httpx.ConnectError as e:
            raise ModelProviderError(
                f"Could not reach Ollama at {self._base_url}. Is `ollama serve` running?"
            ) from e
        except httpx.HTTPStatusError as e:
            raise ModelProviderError(f"Ollama request failed: {e}") from e
        data = resp.json()
        content = data.get("message", {}).get("content", "")
        return ModelResponse(content=content, model=self._model, provider=self.name)
