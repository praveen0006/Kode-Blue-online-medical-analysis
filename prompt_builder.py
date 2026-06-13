"""
prompt_builder.py — FR-2: Schema Injection & Structured Prompt Engineering

Constructs the two-part prompt payload (system + user) for cloud model calls.
Loads templates from the prompts/ directory and injects:
  - schema_hint.json into the system instruction
  - assembled document corpus into the user message
"""

import json
import logging
from pathlib import Path

from config import config

logger = logging.getLogger(__name__)


def _load_file(path: str) -> str:
    """Load a text file and return its contents."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to load prompt file {path}: {e}")
        return ""


def _load_schema_hint() -> str:
    """Load and return schema_hint.json as a formatted JSON string."""
    try:
        raw = Path(config.SCHEMA_HINT_PATH).read_text(encoding="utf-8")
        parsed = json.loads(raw)
        return json.dumps(parsed, indent=2)
    except Exception as e:
        logger.error(f"Failed to load schema_hint.json: {e}")
        return "{}"


def build_system_prompt() -> str:
    """
    FR-2: Construct the system instruction string.
    Injects schema_hint.json and appends strict formatting constraints.
    """
    template = _load_file(config.SYSTEM_PROMPT_PATH)
    schema_hint = _load_schema_hint()

    system_prompt = template.replace("{schema_hint}", schema_hint)

    # FR-2: Append strict formatting constraints
    system_prompt += (
        "\n\nFORMATTING ENFORCEMENT:\n"
        "Respond ONLY with a valid JSON object. "
        "No markdown wrapping syntax blocks, no conversational text.\n"
        'Assign "NOT_FOUND" to any field that cannot be verified using the provided documentation.'
    )

    return system_prompt


def build_user_prompt(document_corpus: str) -> str:
    """
    FR-2: Construct the user message by injecting the document corpus.

    Args:
        document_corpus: Assembled, truncated clinical document text

    Returns:
        Formatted user prompt string
    """
    template = _load_file(config.USER_PROMPT_PATH)
    return template.replace("{document_corpus}", document_corpus)


def build_prompt_payload(document_corpus: str) -> dict:
    """
    Build the complete two-part prompt payload.

    Returns:
        {
            "system": "<system instruction string>",
            "user": "<user message string>"
        }
    """
    return {
        "system": build_system_prompt(),
        "user": build_user_prompt(document_corpus),
    }
