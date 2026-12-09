"""
LLM provider interface.
"""

import logging
from abc import ABC, abstractmethod

from pydantic import BaseModel, ValidationError

from app.llm.prompts import SYSTEM_PROMPT, build_retry_feedback, build_user_prompt
from app.schemas import SalesBrief

logger = logging.getLogger(__name__)

MAX_VALIDATION_ATTEMPTS = 2  # first try + one corrective retry


class LLMError(Exception):
    """Raised when the LLM call fails or never returns a valid brief."""


class LLMProvider(ABC):
    name: str = "base"
    model: str = ""

    @abstractmethod
    async def generate_json(
        self, system_prompt: str, user_prompt: str, schema: type[BaseModel]
    ) -> str:
        """Call the model and return its raw JSON text."""

    @property
    def model_label(self) -> str:
        return f"{self.name}:{self.model}"

    async def analyze_lead(
        self,
        content: str,
        lead_input: str,
        source_url: str,
        pages: list[str],
    ) -> SalesBrief:
        """Turn cleaned website content into a validated SalesBrief."""
        user_prompt = build_user_prompt(
            content=content, lead_input=lead_input, source_url=source_url, pages=pages
        )

        last_error: str | None = None
        for attempt in range(1, MAX_VALIDATION_ATTEMPTS + 1):
            prompt = user_prompt
            if last_error:
                prompt += build_retry_feedback(last_error)

            raw = await self.generate_json(SYSTEM_PROMPT, prompt, SalesBrief)

            try:
                return SalesBrief.model_validate_json(raw)
            except ValidationError as exc:
                last_error = _summarize_validation_error(exc)
                logger.warning(
                    "LLM output failed validation (attempt %d/%d) for %s: %s",
                    attempt, MAX_VALIDATION_ATTEMPTS, source_url, last_error,
                )

        raise LLMError(f"LLM output invalid after {MAX_VALIDATION_ATTEMPTS} attempts: {last_error}")


def _summarize_validation_error(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        location = ".".join(str(p) for p in err["loc"]) or "response"
        parts.append(f"- {location}: {err['msg']}")
    return "\n".join(parts)