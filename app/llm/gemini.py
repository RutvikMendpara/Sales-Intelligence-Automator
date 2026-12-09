import asyncio
import logging

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app.llm.base import LLMError, LLMProvider

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 503}  # rate limit / temporary server errors
MAX_API_ATTEMPTS = 4


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, temperature: float = 0.1):
        if not api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        self.model = model
        self.temperature = temperature
        self._client = genai.Client(api_key=api_key)

    async def generate_json(
        self, system_prompt: str, user_prompt: str, schema: type[BaseModel]
    ) -> str:
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=self.temperature,           # low = consistent, less creative
            response_mime_type="application/json",  # force JSON output
            response_schema=schema,                  # force the SalesBrief shape
        )

        for attempt in range(1, MAX_API_ATTEMPTS + 1):
            try:
                response = await self._client.aio.models.generate_content(
                    model=self.model, contents=user_prompt, config=config
                )
            except errors.APIError as exc:
                if exc.code in RETRYABLE_STATUS and attempt < MAX_API_ATTEMPTS:
                    wait = 2 ** attempt  # 2s, 4s, 8s
                    logger.warning("Gemini %s, retrying in %ss", exc.code, wait)
                    await asyncio.sleep(wait)
                    continue
                raise LLMError(f"Gemini API error {exc.code}: {exc.message}") from exc

            if not response.text:
                raise LLMError("Gemini returned an empty response (possibly safety-blocked)")
            return response.text

        raise LLMError("Gemini API retries exhausted")