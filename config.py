"""
config.py — Central configuration loader for BLU+ Cloud AI Stack.
Reads all settings from environment variables (loaded from .env).
"""

import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # ── Compliance Gate ────────────────────────────────────────────
    COMPLIANCE_GATE_SIGNED: bool = os.getenv("COMPLIANCE_GATE_SIGNED", "false").strip().lower() == "true"

    # ── Provider & Models ──────────────────────────────────────────
    TARGET_CLOUD_PROVIDER: str = os.getenv("TARGET_CLOUD_PROVIDER", "groq").strip().lower()
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")
    GOOGLE_MODEL: str = os.getenv("GOOGLE_MODEL", "gemini-1.5-pro")

    # ── Token Settings ─────────────────────────────────────────────
    MAX_TOKENS_PER_REQUEST: int = int(os.getenv("MAX_TOKENS_PER_REQUEST", "8000"))
    TOKEN_TRUNCATION_THRESHOLD: float = 0.6  # Truncate if estimated tokens > 60% of max

    # ── Timeout ────────────────────────────────────────────────────
    REQUEST_TIMEOUT_SECONDS: int = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "8"))

    # ── Retry ──────────────────────────────────────────────────────
    MAX_RETRY_ATTEMPTS: int = int(os.getenv("MAX_RETRY_ATTEMPTS", "3"))
    RETRY_DELAYS: list[float] = [1.0, 2.0, 4.0]  # Exponential backoff delays (seconds)
    RETRYABLE_STATUS_CODES: set[int] = {429, 500, 502, 503}
    NON_RETRYABLE_STATUS_CODES: set[int] = {400, 401, 403}

    # ── Circuit Breaker ────────────────────────────────────────────
    CB_FAILURE_THRESHOLD: int = int(os.getenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5"))
    CB_WINDOW_SECONDS: float = float(os.getenv("CIRCUIT_BREAKER_WINDOW_SECONDS", "60"))
    CB_COOLDOWN_SECONDS: float = float(os.getenv("CIRCUIT_BREAKER_COOLDOWN_SECONDS", "30"))

    # ── Paths ──────────────────────────────────────────────────────
    PROMPTS_DIR: str = os.path.join(os.path.dirname(__file__), "prompts")
    SCHEMA_HINT_PATH: str = os.path.join(PROMPTS_DIR, "schema_hint.json")
    SYSTEM_PROMPT_PATH: str = os.path.join(PROMPTS_DIR, "system_prompt.txt")
    USER_PROMPT_PATH: str = os.path.join(PROMPTS_DIR, "user_prompt.txt")


config = Config()
