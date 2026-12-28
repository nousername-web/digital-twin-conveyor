import json
import logging
import re
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

import requests

from app.config import (
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MAX_RETRIES,
    LLM_MODEL,
    LLM_PROVIDER,
    LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS,
    PROMPT_VERSION,
)

logger = logging.getLogger(__name__)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class LlmUnavailableError(RuntimeError):
    """Raised when the configured LLM provider/model cannot be reached or times out."""


class LlmResponseFormatError(ValueError):
    """Raised when the LLM fails to return valid schema-compliant JSON after retry."""


def _strip_markdown_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = _CODE_FENCE_RE.sub("", text).strip()
    return text


def check_llm_availability(
    provider: str = LLM_PROVIDER,
    model: str = LLM_MODEL,
    base_url: str = LLM_BASE_URL,
    api_key: str = LLM_API_KEY,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """
    Probe the configured LLM provider and return availability status.
    Never logs or returns API keys.
    """
    if provider == "not_configured" or not provider:
        return {"available": False, "provider": provider, "model": model, "reason": "LLM_PROVIDER not configured"}

    if provider == "ollama":
        url = f"{base_url.rstrip('/')}/api/tags"
        try:
            resp = requests.get(url, timeout=timeout_seconds)
            resp.raise_for_status()
            models = [m.get("name", "") for m in resp.json().get("models", [])]
            has_model = any(m == model or m.startswith(f"{model}:") for m in models)
            return {
                "available": has_model,
                "provider": provider,
                "model": model,
                "installed_models": models,
                "reason": None if has_model else f"Model '{model}' not found in Ollama",
            }
        except requests.RequestException as exc:
            return {"available": False, "provider": provider, "model": model, "reason": str(exc)}

    if provider == "openai_compatible":
        if not base_url or not api_key:
            return {
                "available": False,
                "provider": provider,
                "model": model,
                "reason": "LLM_BASE_URL and LLM_API_KEY are required for openai_compatible",
            }
        return {"available": True, "provider": provider, "model": model, "reason": None}

    return {"available": False, "provider": provider, "model": model, "reason": f"Unsupported provider: {provider}"}


def _call_provider(
    messages: list[dict[str, str]],
    provider: str,
    model: str,
    base_url: str,
    api_key: str,
    temperature: float,
    timeout_seconds: float,
) -> str:
    if provider == "ollama":
        url = f"{base_url.rstrip('/')}/api/chat"
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": "json",
            "options": {
    "temperature": temperature,
    "num_predict": 220,
    "num_ctx": 4096,
    "repeat_penalty": 1.05,
    "top_k": 20,
},
        }
        try:
            resp = requests.post(url, json=payload, timeout=timeout_seconds)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise LlmUnavailableError(f"Ollama request failed: {exc}") from exc
        except ValueError as exc:
            raise LlmUnavailableError(f"Invalid HTTP JSON from Ollama: {exc}") from exc

        content = (data.get("message") or {}).get("content", "")
        if not content:
            raise LlmResponseFormatError("Ollama returned empty message content.")
        return content

    if provider == "openai_compatible":
        if not api_key:
            raise LlmUnavailableError("LLM_API_KEY is missing for openai_compatible provider.")
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout_seconds)
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            raise LlmUnavailableError(f"Hosted LLM request failed: {exc}") from exc
        except ValueError as exc:
            raise LlmUnavailableError(f"Invalid HTTP JSON from hosted LLM: {exc}") from exc

        choices = data.get("choices") or []
        content = ((choices[0].get("message") or {}).get("content", "")) if choices else ""
        if not content:
            raise LlmResponseFormatError("Hosted LLM returned empty choice content.")
        return content

    raise LlmUnavailableError(f"Unsupported LLM_PROVIDER: {provider}")


def generate_diagnostic_json(
    messages: list[dict[str, str]],
    validator_fn: Callable[[dict], Any] | None = None,
    provider: str = LLM_PROVIDER,
    model: str = LLM_MODEL,
    base_url: str = LLM_BASE_URL,
    api_key: str = LLM_API_KEY,
    temperature: float = LLM_TEMPERATURE,
    timeout_seconds: float = LLM_TIMEOUT_SECONDS,
    max_retries: int = LLM_MAX_RETRIES,
) -> dict:
    """
    Call the configured LLM, enforce JSON output + optional schema validation,
    retry at most `max_retries` (default 1) on invalid JSON or transient errors,
    and log reproducibility metadata without secrets.
    """
    current_messages = list(messages)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        started = time.perf_counter()
        try:
            raw_text = _call_provider(
                messages=current_messages,
                provider=provider,
                model=model,
                base_url=base_url,
                api_key=api_key,
                temperature=temperature,
                timeout_seconds=timeout_seconds,
            )
            cleaned_text = _strip_markdown_fences(raw_text)
            parsed = json.loads(cleaned_text)
            if not isinstance(parsed, dict):
                raise LlmResponseFormatError("LLM output must be a JSON object.")

            if validator_fn is not None:
                validator_fn(parsed)

            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            logger.info(
                "LLM diagnosis generated | provider=%s model=%s prompt_version=%s "
                "generated_at=%s duration_ms=%.2f attempt=%d",
                provider,
                model,
                PROMPT_VERSION,
                datetime.now(timezone.utc).isoformat(),
                duration_ms,
                attempt + 1,
            )
            return parsed

        except LlmUnavailableError as exc:
            last_error = exc
            if attempt < max_retries:
                logger.warning(
                    "LLM transient error on attempt %d/%d (%s); retrying once.",
                    attempt + 1,
                    max_retries + 1,
                    exc,
                )
                continue
            logger.error("LLM unavailable after %d attempt(s): %s", max_retries + 1, exc)
            raise

        except (json.JSONDecodeError, LlmResponseFormatError, ValueError) as exc:
            last_error = LlmResponseFormatError(f"Invalid LLM JSON/schema: {exc}")
            if attempt < max_retries:
                logger.warning(
                    "Malformed LLM JSON/schema on attempt %d/%d (%s); retrying with correction.",
                    attempt + 1,
                    max_retries + 1,
                    exc,
                )
                current_messages = list(messages) + [
                    {
                        "role": "user",
                        "content": (
                            f"Your previous output failed validation ({exc}). "
                            "Return ONLY a valid JSON object matching the exact schema."
                        ),
                    }
                ]
                continue
            logger.error("LLM response format failed after %d attempt(s): %s", max_retries + 1, exc)
            raise last_error from exc

    raise LlmUnavailableError(f"LLM failed: {last_error}")

