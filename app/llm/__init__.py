from functools import lru_cache

from app.config import settings
from app.llm.base import LLMError, LLMProvider

__all__ = ["LLMError", "LLMProvider", "get_llm_provider"]


@lru_cache
def get_llm_provider() -> LLMProvider:
    """Return the configured LLM provider (LLM_PROVIDER env var)."""
    provider = settings.llm_provider.lower()

    if provider == "gemini":
        from app.llm.gemini import GeminiProvider

        return GeminiProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)

    raise LLMError(f"Unknown LLM_PROVIDER: {settings.llm_provider!r}")