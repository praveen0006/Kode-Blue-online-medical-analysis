"""
cloud_client.py — FR-3: Agnostic Cloud Integration API Client

Implements:
- Compliance gate enforcement (COMPLIANCE_GATE_SIGNED check)
- Provider routing: groq → llama-3.3-70b-versatile | google → gemini-1.5-pro
- Exponential backoff retry (3 attempts: 1s, 2s, 4s)
- Circuit breaker (5 failures / 60s → OPEN, 30s cooldown)
- Mock mode for compliance gate violations
"""

import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from config import config

logger = logging.getLogger(__name__)


# ─── Mock Synthetic Response ──────────────────────────────────────────────────

MOCK_RESPONSE = {
    "patient_name": "MOCK_PATIENT",
    "patient_id": "MOCK-0000",
    "doctor_name": "NOT_FOUND",
    "hospital_name": "BLU+ Mock Facility",
    "admission_date": "NOT_FOUND",
    "discharge_date": "NOT_FOUND",
    "diagnosis": ["MOCK_DIAGNOSIS"],
    "procedures": [],
    "medications": [],
    "lab_summary": "Mock mode active — no real data processed.",
    "treatment_summary": "Mock mode active.",
    "hospital_course": "Mock mode active.",
    "discharge_condition": "NOT_FOUND",
    "follow_up_instructions": "NOT_FOUND",
    "generated_discharge_summary": "This is a synthetic mock response. No real patient data was processed.",
    "validation": {
        "confidence_score": 0.0,
        "requires_review": True,
        "conflicts": [],
        "warnings": ["MOCK_MODE: Compliance gate not signed. No real data was transmitted."]
    },
    "meta": {
        "job_id": "mock_job",
        "model_used": "mock",
        "provider": "mock",
        "processing_time_ms": 0,
        "tokens_used": {"input": 0, "output": 0},
        "retry_count": 0,
        "compliance_gate": "mock"
    }
}


# ─── Circuit Breaker ──────────────────────────────────────────────────────────

class CircuitState(Enum):
    CLOSED = "CLOSED"   # Normal operation
    OPEN = "OPEN"       # Blocking — too many failures
    HALF_OPEN = "HALF_OPEN"  # Testing recovery


@dataclass
class CircuitBreaker:
    failure_threshold: int = config.CB_FAILURE_THRESHOLD
    window_seconds: float = config.CB_WINDOW_SECONDS
    cooldown_seconds: float = config.CB_COOLDOWN_SECONDS
    state: CircuitState = CircuitState.CLOSED
    failure_timestamps: list[float] = field(default_factory=list)
    opened_at: Optional[float] = None

    def _prune_old_failures(self) -> None:
        """Remove failure records outside the rolling window."""
        cutoff = time.monotonic() - self.window_seconds
        self.failure_timestamps = [t for t in self.failure_timestamps if t > cutoff]

    def record_failure(self) -> None:
        """Record a connection failure and potentially open the circuit."""
        self.failure_timestamps.append(time.monotonic())
        self._prune_old_failures()
        if len(self.failure_timestamps) >= self.failure_threshold:
            if self.state != CircuitState.OPEN:
                logger.error(
                    f"Circuit breaker OPENED after {len(self.failure_timestamps)} "
                    f"failures in {self.window_seconds}s window"
                )
                self.state = CircuitState.OPEN
                self.opened_at = time.monotonic()

    def record_success(self) -> None:
        """Reset the circuit breaker on a successful call."""
        self.failure_timestamps.clear()
        self.state = CircuitState.CLOSED
        self.opened_at = None

    def allow_request(self) -> bool:
        """
        Check if a new outbound request is permitted.
        Returns True if the circuit is CLOSED or HALF_OPEN.
        """
        if self.state == CircuitState.CLOSED:
            return True

        if self.state == CircuitState.OPEN:
            elapsed = time.monotonic() - (self.opened_at or 0)
            if elapsed >= self.cooldown_seconds:
                logger.info("Circuit breaker entering HALF_OPEN — testing recovery")
                self.state = CircuitState.HALF_OPEN
                return True
            logger.warning(
                f"Circuit breaker OPEN — blocking request. "
                f"{self.cooldown_seconds - elapsed:.1f}s remaining in cooldown."
            )
            return False

        # HALF_OPEN — allow one probe
        return True


# Global circuit breaker instance (per process)
_circuit_breaker = CircuitBreaker()


def get_circuit_breaker() -> CircuitBreaker:
    """Return the global circuit breaker (injectable for testing)."""
    return _circuit_breaker


def reset_circuit_breaker() -> None:
    """Reset circuit breaker state (used in tests)."""
    global _circuit_breaker
    _circuit_breaker = CircuitBreaker()


# ─── Retryable HTTP Error ─────────────────────────────────────────────────────

class RetryableError(Exception):
    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code


class NonRetryableError(Exception):
    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code


# ─── Provider Implementations ─────────────────────────────────────────────────

def _call_groq(system: str, user: str) -> dict:
    """Call Groq API with llama-3.3-70b-versatile."""
    try:
        from groq import Groq, APIStatusError, APIConnectionError
    except ImportError:
        raise RuntimeError("groq package not installed. Run: pip install groq")

    client = Groq(api_key=config.GROQ_API_KEY, timeout=config.REQUEST_TIMEOUT_SECONDS)

    try:
        response = client.chat.completions.create(
            model=config.GROQ_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            temperature=0.1,
            max_tokens=2000,
        )
        raw_content = response.choices[0].message.content or "{}"
        return {
            "raw": raw_content,
            "model": config.GROQ_MODEL,
            "provider": "groq",
            "input_tokens": response.usage.prompt_tokens if response.usage else 0,
            "output_tokens": response.usage.completion_tokens if response.usage else 0,
        }

    except APIStatusError as e:
        if e.status_code in config.RETRYABLE_STATUS_CODES:
            raise RetryableError(str(e), e.status_code)
        elif e.status_code in config.NON_RETRYABLE_STATUS_CODES:
            raise NonRetryableError(str(e), e.status_code)
        raise RetryableError(str(e), e.status_code)

    except APIConnectionError as e:
        raise RetryableError(f"Groq connection error: {e}", 0)


def _call_google(system: str, user: str) -> dict:
    """Call Google Gemini API with gemini-1.5-pro."""
    try:
        import google.generativeai as genai
    except ImportError:
        raise RuntimeError("google-generativeai package not installed.")

    genai.configure(api_key=config.GOOGLE_API_KEY)

    generation_config = {
        "temperature": 0.1,
        "response_mime_type": "application/json",  # FR-3: structured output
    }

    model = genai.GenerativeModel(
        model_name=config.GOOGLE_MODEL,
        system_instruction=system,
        generation_config=generation_config,
    )

    try:
        response = model.generate_content(user)
        raw_content = response.text or "{}"
        usage = response.usage_metadata
        return {
            "raw": raw_content,
            "model": config.GOOGLE_MODEL,
            "provider": "google",
            "input_tokens": getattr(usage, "prompt_token_count", 0),
            "output_tokens": getattr(usage, "candidates_token_count", 0),
        }

    except Exception as e:
        err_str = str(e).lower()
        if any(code in err_str for code in ["429", "500", "502", "503", "rate"]):
            raise RetryableError(str(e))
        if any(code in err_str for code in ["400", "401", "403", "invalid"]):
            raise NonRetryableError(str(e))
        raise RetryableError(str(e))


# ─── Provider Router ──────────────────────────────────────────────────────────

PROVIDER_MAP = {
    "groq": _call_groq,
    "google": _call_google,
}


# ─── Main Client Entrypoint ───────────────────────────────────────────────────

def call_cloud_model(system: str, user: str) -> dict:
    """
    FR-3: Main cloud client entry point.

    Enforces:
    1. Compliance gate check
    2. Circuit breaker check
    3. Provider routing
    4. Exponential backoff retry
    5. Circuit breaker state update

    Returns parsed dict or mock response.
    """
    job_id = f"job_{uuid.uuid4().hex[:8]}"
    start_time = time.monotonic()

    # ── Step 1: Compliance Gate ────────────────────────────────────
    if not config.COMPLIANCE_GATE_SIGNED:
        logger.warning(f"[{job_id}] COMPLIANCE_GATE_SIGNED is not 'true' — returning MOCK_MODE response")
        mock = MOCK_RESPONSE.copy()
        mock["meta"]["job_id"] = job_id
        return mock

    # ── Step 2: Circuit Breaker Check ─────────────────────────────
    cb = get_circuit_breaker()
    if not cb.allow_request():
        elapsed_ms = int((time.monotonic() - start_time) * 1000)
        raise RuntimeError(
            f"Circuit breaker OPEN — service unavailable. "
            f"Cooldown: {config.CB_COOLDOWN_SECONDS}s. HTTP 503."
        )

    # ── Step 3: Resolve Provider ───────────────────────────────────
    provider_key = config.TARGET_CLOUD_PROVIDER
    provider_fn = PROVIDER_MAP.get(provider_key)
    if not provider_fn:
        raise ValueError(
            f"Unknown TARGET_CLOUD_PROVIDER: '{provider_key}'. "
            f"Valid options: {list(PROVIDER_MAP.keys())}"
        )

    # ── Step 4: Retry Loop ─────────────────────────────────────────
    last_error: Optional[Exception] = None
    retry_count = 0

    for attempt in range(config.MAX_RETRY_ATTEMPTS + 1):
        try:
            logger.info(f"[{job_id}] Attempt {attempt + 1} → provider={provider_key}")
            result = provider_fn(system, user)

            # Success — update circuit breaker and build response
            cb.record_success()
            elapsed_ms = int((time.monotonic() - start_time) * 1000)

            # Parse raw JSON from model
            try:
                parsed = json.loads(result["raw"])
            except json.JSONDecodeError:
                logger.warning(f"[{job_id}] Model returned non-JSON, wrapping in error response")
                parsed = {"raw_response": result["raw"]}

            # Inject/overwrite meta fields
            parsed.setdefault("meta", {})
            parsed["meta"].update({
                "job_id": job_id,
                "model_used": result["model"],
                "provider": result["provider"],
                "processing_time_ms": elapsed_ms,
                "tokens_used": {
                    "input": result["input_tokens"],
                    "output": result["output_tokens"],
                },
                "retry_count": retry_count,
                "compliance_gate": "signed",
            })

            logger.info(f"[{job_id}] Success in {elapsed_ms}ms (attempt {attempt + 1})")
            return parsed

        except NonRetryableError as e:
            logger.error(f"[{job_id}] Non-retryable error ({e.status_code}): {e}")
            cb.record_failure()
            raise

        except RetryableError as e:
            last_error = e
            retry_count += 1
            cb.record_failure()

            if attempt < config.MAX_RETRY_ATTEMPTS:
                delay = config.RETRY_DELAYS[min(attempt, len(config.RETRY_DELAYS) - 1)]
                logger.warning(
                    f"[{job_id}] Retryable error ({e.status_code}): {e}. "
                    f"Retrying in {delay}s... (attempt {attempt + 1}/{config.MAX_RETRY_ATTEMPTS})"
                )
                time.sleep(delay)
            else:
                logger.error(f"[{job_id}] Exhausted retries after {attempt + 1} attempts")

        except Exception as e:
            last_error = e
            cb.record_failure()
            logger.error(f"[{job_id}] Unexpected error: {e}")
            if attempt < config.MAX_RETRY_ATTEMPTS:
                delay = config.RETRY_DELAYS[min(attempt, len(config.RETRY_DELAYS) - 1)]
                time.sleep(delay)

    raise RuntimeError(f"Cloud model call failed after {config.MAX_RETRY_ATTEMPTS + 1} attempts: {last_error}")
