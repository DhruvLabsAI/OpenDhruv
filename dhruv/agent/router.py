"""Picks a ModelProvider from settings, with an explicit auto-detect fallback order."""

from __future__ import annotations

from dhruv.config import Settings
from dhruv.models.provider import ModelProvider, ModelProviderError

# openjarvis first: it wraps the same models and adds tools. Skipped if not installed.
_AUTO_ORDER = ("openjarvis", "anthropic", "openai", "ollama")


def build_plain_provider(settings: Settings) -> ModelProvider:
    """A provider without tools, for reading untrusted text such as email."""
    if settings.model_provider in ("auto", "openjarvis"):
        return _first_available([n for n in _AUTO_ORDER if n != "openjarvis"], settings)
    return _build_named(settings.model_provider, settings)


def build_provider(settings: Settings, extra_tools=()) -> ModelProvider:
    """`extra_tools` only apply to the openjarvis provider; the others have no tools."""
    if settings.model_provider == "auto":
        return _first_available(_AUTO_ORDER, settings, extra_tools)
    return _build_named(settings.model_provider, settings, extra_tools)


def _first_available(names, settings: Settings, extra_tools=()) -> ModelProvider:
    for name in names:
        try:
            return _build_named(name, settings, extra_tools)
        except ModelProviderError:
            continue
    raise ModelProviderError(
        "No model provider is configured. Set ANTHROPIC_API_KEY, OPENAI_API_KEY, "
        "or run `ollama serve` locally, then set MODEL_PROVIDER accordingly in .env."
    )


def _build_named(name: str, settings: Settings, extra_tools=()) -> ModelProvider:
    if name == "openjarvis":
        from dhruv.models.openjarvis_provider import OpenJarvisProvider

        return OpenJarvisProvider(settings, extra_tools=extra_tools)
    if name == "openai":
        from dhruv.models.openai_provider import OpenAIProvider

        return OpenAIProvider(api_key=settings.openai_api_key, model=settings.openai_model)
    if name == "anthropic":
        from dhruv.models.anthropic_provider import AnthropicProvider

        return AnthropicProvider(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    if name == "ollama":
        from dhruv.models.ollama_provider import OllamaProvider

        provider = OllamaProvider(base_url=settings.ollama_base_url, model=settings.ollama_model)
        _probe_ollama(settings.ollama_base_url)
        return provider
    raise ModelProviderError(f"Unknown model provider: {name}")


def _probe_ollama(base_url: str) -> None:
    import httpx

    try:
        httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.5).raise_for_status()
    except Exception as e:
        raise ModelProviderError(f"Ollama not reachable at {base_url}") from e
