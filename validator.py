"""
validator.py — FR-4: Dual Layer Post-Processing Validation

Performs deterministic validation on the structured JSON output from cloud models:
1. Date chronology check (admission before discharge)
2. Missing required fields detection
3. Diagnosis consistency check
4. Medication stop-order conflict detection (40-word proximity window)
5. Deduplication of conflicts already flagged by cloud model
"""

import re
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)

# Required top-level fields in a valid discharge summary response
REQUIRED_FIELDS = [
    "patient_name", "patient_id", "doctor_name", "hospital_name",
    "admission_date", "discharge_date", "diagnosis", "medications",
    "lab_summary", "treatment_summary", "hospital_course",
    "discharge_condition", "follow_up_instructions",
    "generated_discharge_summary",
]

# Stop words indicating medication discontinuation (case-insensitive)
STOP_WORDS = [
    "stop", "stopped", "discontinued", "discontinue", "held", "hold",
    "suspended", "suspend", "halted", "halt", "withdrawn", "withdraw",
    "ceased", "cease", "terminated",
]

# Proximity window in words for stop-order conflict detection
STOP_ORDER_PROXIMITY_WORDS = 40


def _parse_date(date_str: str) -> Optional[datetime]:
    """Attempt to parse a date string; return None if not parseable or NOT_FOUND."""
    if not date_str or date_str.strip().upper() == "NOT_FOUND":
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(date_str.strip(), fmt)
        except ValueError:
            continue
    return None


def _check_date_chronology(summary: dict) -> list[dict]:
    """Verify that admission_date occurs before discharge_date."""
    conflicts = []
    admission = _parse_date(summary.get("admission_date", ""))
    discharge = _parse_date(summary.get("discharge_date", ""))

    if admission and discharge and discharge < admission:
        conflicts.append({
            "field": "admission_date / discharge_date",
            "severity": "HIGH",
            "rule": "DATE_CHRONOLOGY_ERROR",
            "source": "DETERMINISTIC_VALIDATOR",
            "message": (
                f"discharge_date ({summary.get('discharge_date')}) is before "
                f"admission_date ({summary.get('admission_date')}). "
                "Dates may be swapped or incorrectly extracted."
            ),
            "confidence_impact": -0.20,
        })
    return conflicts


def _check_missing_fields(summary: dict) -> list[dict]:
    """Flag required fields that are missing or set to NOT_FOUND."""
    conflicts = []
    for field in REQUIRED_FIELDS:
        value = summary.get(field)
        if value is None:
            conflicts.append({
                "field": field,
                "severity": "MEDIUM",
                "rule": "MISSING_REQUIRED_FIELD",
                "source": "DETERMINISTIC_VALIDATOR",
                "message": f"Required field '{field}' is absent from the response.",
                "confidence_impact": -0.05,
            })
        elif isinstance(value, str) and value.strip().upper() == "NOT_FOUND":
            conflicts.append({
                "field": field,
                "severity": "LOW",
                "rule": "FIELD_NOT_FOUND",
                "source": "DETERMINISTIC_VALIDATOR",
                "message": f"Field '{field}' could not be located in the source documents.",
                "confidence_impact": -0.02,
            })
    return conflicts


def _check_diagnosis_consistency(summary: dict) -> list[dict]:
    """Check that at least one diagnosis is present and not empty."""
    conflicts = []
    diagnoses = summary.get("diagnosis", [])

    if not diagnoses:
        conflicts.append({
            "field": "diagnosis",
            "severity": "HIGH",
            "rule": "EMPTY_DIAGNOSIS",
            "source": "DETERMINISTIC_VALIDATOR",
            "message": "No diagnoses found in the response. At least one diagnosis is expected.",
            "confidence_impact": -0.20,
        })
        return conflicts

    if all(
        (isinstance(d, str) and d.strip().upper() in ("NOT_FOUND", ""))
        for d in diagnoses
    ):
        conflicts.append({
            "field": "diagnosis",
            "severity": "MEDIUM",
            "rule": "DIAGNOSIS_ALL_NOT_FOUND",
            "source": "DETERMINISTIC_VALIDATOR",
            "message": "All diagnosis entries are NOT_FOUND. Clinical documentation may be incomplete.",
            "confidence_impact": -0.15,
        })

    return conflicts


def _check_medication_stop_conflicts(summary: dict, document_corpus: str = "") -> list[dict]:
    """
    FR-4: Scan for medications that are listed as active but appear near
    stop-order words in the source corpus (within 40-word proximity window).
    """
    conflicts = []
    medications = summary.get("medications", [])

    if not medications or not document_corpus:
        return conflicts

    corpus_lower = document_corpus.lower()
    words = corpus_lower.split()

    for med in medications:
        med_name = med.get("medicine_name", "")
        if not med_name or med_name.upper() == "NOT_FOUND":
            continue

        med_lower = med_name.lower()

        # Find all positions where this medication name appears in the corpus
        for i, word in enumerate(words):
            if med_lower in word:
                # Check surrounding words within ±20 words (total 40-word window)
                window_start = max(0, i - 20)
                window_end = min(len(words), i + 20)
                window = words[window_start:window_end]

                for stop_word in STOP_WORDS:
                    if stop_word in window:
                        # Check if this conflict already exists
                        conflicts.append({
                            "field": "medications",
                            "severity": "HIGH",
                            "rule": "STOP_ORDER_CONFLICT",
                            "source": "DETERMINISTIC_VALIDATOR",
                            "message": (
                                f"Medication '{med_name}' is listed as active in the summary "
                                f"but a stop/discontinuation order ('{stop_word}') was found "
                                f"within {STOP_ORDER_PROXIMITY_WORDS} words in the source documents."
                            ),
                            "confidence_impact": -0.15,
                        })
                        break  # One conflict per medication per occurrence
                break  # Found the med — move on

    return conflicts


def _deduplicate_conflicts(existing: list[dict], new_conflicts: list[dict]) -> list[dict]:
    """
    FR-4: Merge new deterministic conflicts with cloud-model-flagged conflicts,
    removing duplicates based on (field, rule) composite key.
    """
    seen_keys: set[tuple] = set()
    merged: list[dict] = []

    for conflict in existing + new_conflicts:
        key = (conflict.get("field", ""), conflict.get("rule", ""))
        if key not in seen_keys:
            seen_keys.add(key)
            merged.append(conflict)

    return merged


def _calculate_confidence(base_score: float, conflicts: list[dict]) -> float:
    """Recalculate confidence score applying all conflict impacts."""
    total_impact = sum(c.get("confidence_impact", 0) for c in conflicts)
    return max(0.0, min(1.0, base_score + total_impact))


def validate_summary(summary: dict, document_corpus: str = "") -> dict:
    """
    FR-4: Main validation entry point. Runs all deterministic validation checks
    and merges results with any existing cloud-model conflicts.

    Args:
        summary: Parsed discharge summary dict from cloud model
        document_corpus: Original assembled document text for stop-order scanning

    Returns:
        Updated summary dict with merged validation block
    """
    # Extract existing cloud-flagged conflicts
    existing_validation = summary.get("validation", {})
    existing_conflicts = existing_validation.get("conflicts", [])
    existing_warnings = existing_validation.get("warnings", [])
    base_confidence = existing_validation.get("confidence_score", 1.0)

    # Run all deterministic checks
    new_conflicts: list[dict] = []
    new_conflicts.extend(_check_date_chronology(summary))
    new_conflicts.extend(_check_missing_fields(summary))
    new_conflicts.extend(_check_diagnosis_consistency(summary))
    new_conflicts.extend(_check_medication_stop_conflicts(summary, document_corpus))

    # Deduplicate and merge
    merged_conflicts = _deduplicate_conflicts(existing_conflicts, new_conflicts)

    # Recalculate confidence
    final_confidence = _calculate_confidence(base_confidence, new_conflicts)

    high_severity_exists = any(c.get("severity") == "HIGH" for c in merged_conflicts)
    requires_review = final_confidence < 0.85 or high_severity_exists

    summary["validation"] = {
        "confidence_score": round(final_confidence, 4),
        "requires_review": requires_review,
        "conflicts": merged_conflicts,
        "warnings": existing_warnings,
    }

    logger.info(
        f"Validation complete — confidence: {final_confidence:.2f}, "
        f"conflicts: {len(merged_conflicts)}, requires_review: {requires_review}"
    )

    return summary
