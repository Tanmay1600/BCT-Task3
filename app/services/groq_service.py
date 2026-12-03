"""Groq LLM client wrapper for structured JSON NL-to-SQL generation."""

import json
import re
from typing import Any

from groq import Groq
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.schemas.query import SQLGenerationResult

logger = get_logger(__name__)


class GroqServiceError(RuntimeError):
    """Raised when Groq API call or structured JSON parsing fails."""


class GroqService:
    """Client for calling Groq chat completions with structured JSON output."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.settings.is_groq_configured:
            raise GroqServiceError(
                "GROQ_API_KEY is not configured. Set GROQ_API_KEY in .env."
            )
        self._client = Groq(api_key=self.settings.groq_api_key, timeout=20.0)
        return self._client

    def generate_structured_sql(
        self,
        system_prompt: str,
        user_question: str,
    ) -> SQLGenerationResult:
        """Send question and schema context to Groq and parse structured JSON with retry."""
        client = self._get_client()
        last_error: Exception | None = None

        # Attempt 1: primary JSON mode; Attempt 2: primary or fallback on 429/parse; Attempt 3: plain JSON extraction
        primary = self.settings.groq_model
        fallback = (self.settings.groq_fallback_model or "").strip()
        plan: list[tuple[str, bool]] = [(primary, True), (primary, False)]
        if fallback and fallback != primary:
            plan.append((fallback, True))

        for attempt_idx, (model_name, use_json_mode) in enumerate(plan, start=1):
            try:
                kwargs: dict[str, Any] = {
                    "model": model_name,
                    "temperature": 0.0,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_question},
                    ],
                }
                if use_json_mode:
                    kwargs["response_format"] = {"type": "json_object"}

                response = client.chat.completions.create(**kwargs)
                raw_content = response.choices[0].message.content or ""
                return self.parse_structured_response(raw_content)
            except GroqServiceError as exc:
                last_error = exc
                logger.warning(
                    "Groq structured parse failed (attempt %d/%d, model=%s): %s",
                    attempt_idx,
                    len(plan),
                    model_name,
                    exc,
                )
            except Exception as exc:
                last_error = exc
                err_str = str(exc).lower()
                logger.warning(
                    "Groq API request failed (attempt %d/%d, model=%s): %s",
                    attempt_idx,
                    len(plan),
                    model_name,
                    exc,
                )
                # If rate-limited on primary, skip second primary attempt and jump straight to fallback
                if "429" in err_str or "rate_limit" in err_str:
                    if model_name == primary and fallback and fallback != primary:
                        continue
                    break

        raise GroqServiceError(f"Groq API request failed: {last_error}") from last_error

    @staticmethod
    def parse_structured_response(raw_content: str) -> SQLGenerationResult:
        """Parse raw JSON string from Groq into SQLGenerationResult."""
        text = raw_content.strip()
        # Strip accidental markdown code fences if present
        fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL | re.IGNORECASE)
        if fence_match:
            text = fence_match.group(1).strip()

        # If extra prose surrounds the JSON object, extract the outermost {...}
        if not text.startswith("{"):
            start = text.find("{")
            end = text.rfind("}")
            if start != -1 and end > start:
                text = text[start : end + 1]

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GroqServiceError(f"Groq returned invalid JSON: {exc}") from exc

        if not isinstance(payload, dict):
            raise GroqServiceError("Groq JSON response must be an object.")

        try:
            return SQLGenerationResult.model_validate(payload)
        except ValidationError as exc:
            raise GroqServiceError(f"Groq JSON failed schema validation: {exc}") from exc
