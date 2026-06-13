"""
storage.py — Local JSON File Storage

Saves generated discharge summaries to disk as JSON files.
Each job is stored as: jobs/<job_id>.json

No database required — files can be migrated to a DB later
by reading each JSON and inserting into the target schema.
"""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Storage directory ─────────────────────────────────────────────
JOBS_DIR = Path(__file__).parent / "jobs"


def _ensure_dir() -> None:
    """Create jobs/ directory if it doesn't exist."""
    JOBS_DIR.mkdir(parents=True, exist_ok=True)


def save_result(result: dict) -> str:
    """
    Persist a discharge summary result to a local JSON file.

    Args:
        result: Full summary dict (includes meta.job_id)

    Returns:
        job_id string
    """
    _ensure_dir()
    job_id = result.get("meta", {}).get("job_id", f"job_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}")

    # Attach a saved_at timestamp
    result.setdefault("meta", {})["saved_at"] = datetime.now(timezone.utc).isoformat()

    file_path = JOBS_DIR / f"{job_id}.json"
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        logger.info(f"Saved result → {file_path}")
    except Exception as e:
        logger.error(f"Failed to save result for {job_id}: {e}")

    return job_id


def load_result(job_id: str) -> Optional[dict]:
    """
    Load a single saved result by job_id.

    Returns:
        Parsed dict or None if not found
    """
    file_path = JOBS_DIR / f"{job_id}.json"
    if not file_path.exists():
        return None
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"Failed to load {job_id}: {e}")
        return None


def list_results(limit: int = 50) -> list[dict]:
    """
    Return a summary list of all saved jobs, newest first.

    Each item contains lightweight metadata only (no full content)
    so the list loads quickly.

    Args:
        limit: Max number of jobs to return

    Returns:
        List of job summary dicts
    """
    _ensure_dir()
    summaries = []

    job_files = sorted(JOBS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)

    for file_path in job_files[:limit]:
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            meta = data.get("meta", {})
            validation = data.get("validation", {})

            summaries.append({
                "job_id":           meta.get("job_id", file_path.stem),
                "patient_name":     data.get("patient_name", "Unknown"),
                "patient_id":       data.get("patient_id", "—"),
                "diagnosis":        data.get("diagnosis", []),
                "provider":         meta.get("provider", "—"),
                "model_used":       meta.get("model_used", "—"),
                "processing_time_ms": meta.get("processing_time_ms", 0),
                "confidence_score": validation.get("confidence_score", 0),
                "requires_review":  validation.get("requires_review", False),
                "conflicts_count":  len(validation.get("conflicts", [])),
                "compliance_gate":  meta.get("compliance_gate", "—"),
                "saved_at":         meta.get("saved_at", "—"),
            })
        except Exception as e:
            logger.warning(f"Skipping corrupt file {file_path.name}: {e}")

    return summaries


def delete_result(job_id: str) -> bool:
    """
    Delete a saved result file.

    Returns:
        True if deleted, False if not found
    """
    file_path = JOBS_DIR / f"{job_id}.json"
    if not file_path.exists():
        return False
    try:
        file_path.unlink()
        logger.info(f"Deleted job {job_id}")
        return True
    except Exception as e:
        logger.error(f"Failed to delete {job_id}: {e}")
        return False
