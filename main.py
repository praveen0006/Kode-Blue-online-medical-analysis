"""
main.py — BLU+ Cloud AI Stack FastAPI Application

Entrypoint for the discharge summary generation service.
Exposes:
  POST /generate  — Main generation endpoint (compliance-gated)
  GET  /health    — Health check
  GET  /status    — Circuit breaker and system status
"""

import logging
import uuid
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from cloud_client import call_cloud_model, get_circuit_breaker, CircuitState
from storage import save_result, load_result, list_results, delete_result
from config import config
from ingestion import build_document_corpus, decode_and_extract
from prompt_builder import build_prompt_payload
from validator import validate_summary

# ── Logging Setup ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("blu_plus")

# ── FastAPI App ────────────────────────────────────────────────────────────────
app = FastAPI(
    title="BLU+ Cloud-Accelerated Discharge AI",
    version="2.0.0",
    description=(
        "Cloud-accelerated discharge summary generation with compliance gating, "
        "circuit breaker resilience, and deterministic validation."
    ),
)


# ── Request / Response Models ──────────────────────────────────────────────────

class DocumentAttachment(BaseModel):
    """A single document attachment submitted as base64-encoded content."""
    doc_type: str = Field(
        ...,
        description="Document type key (e.g. 'discharge_card', 'admission_notes', 'nursing_notes')"
    )
    content: str = Field(
        ...,
        description="Base64-encoded file content OR raw text string"
    )
    mime_type: str = Field(
        default="text/plain",
        description="MIME type hint: 'application/pdf', 'image/jpeg', 'text/plain'"
    )
    is_base64: bool = Field(
        default=False,
        description="Set true if content is base64-encoded (PDF/image). False for raw text."
    )


class GenerateRequest(BaseModel):
    """Payload for POST /generate."""
    documents: list[DocumentAttachment] = Field(
        ...,
        description="List of clinical document attachments to process"
    )
    provider_override: Optional[str] = Field(
        default=None,
        description="Override TARGET_CLOUD_PROVIDER for this request (groq | google)"
    )


# ── Endpoints ──────────────────────────────────────────────────────────────────

@app.get("/health", tags=["System"])
async def health_check():
    """Basic health check endpoint."""
    return {"status": "ok", "version": "2.0.0", "service": "BLU+ Cloud AI"}


@app.get("/status", tags=["System"])
async def system_status():
    """Return current circuit breaker state and compliance gate status."""
    cb = get_circuit_breaker()
    return {
        "compliance_gate": "signed" if config.COMPLIANCE_GATE_SIGNED else "unsigned",
        "mode": "live" if config.COMPLIANCE_GATE_SIGNED else "mock",
        "target_provider": config.TARGET_CLOUD_PROVIDER,
        "circuit_breaker": {
            "state": cb.state.value,
            "failure_count": len(cb.failure_timestamps),
            "threshold": config.CB_FAILURE_THRESHOLD,
        },
    }


@app.post("/generate", tags=["Core"])
async def generate_discharge_summary(request: GenerateRequest):
    """
    Main discharge summary generation endpoint.

    Compliance Gate:
    - If COMPLIANCE_GATE_SIGNED != 'true', returns HTTP 403 Forbidden immediately.

    Circuit Breaker:
    - If circuit is OPEN, returns HTTP 503 Service Unavailable.
    """
    # ── Compliance Gate Check ──────────────────────────────────────
    if not config.COMPLIANCE_GATE_SIGNED:
        logger.warning("Request blocked: COMPLIANCE_GATE_SIGNED is not 'true'")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "COMPLIANCE_GATE_UNSIGNED",
                "message": (
                    "Data compliance gate is not signed. "
                    "Set COMPLIANCE_GATE_SIGNED=true in environment to enable live mode. "
                    "Patient data will not be transmitted externally."
                ),
                "mode": "MOCK_MODE",
            }
        )

    # ── Circuit Breaker Pre-Check ──────────────────────────────────
    cb = get_circuit_breaker()
    if not cb.allow_request():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "CIRCUIT_BREAKER_OPEN",
                "message": (
                    f"Cloud provider circuit breaker is OPEN. "
                    f"Service is in cooldown for {config.CB_COOLDOWN_SECONDS}s. "
                    "Please retry after the cooldown period."
                ),
            }
        )

    # ── Ingest Documents ───────────────────────────────────────────
    raw_documents: dict[str, str] = {}
    for doc in request.documents:
        if doc.is_base64:
            text = decode_and_extract(doc.content, doc.mime_type)
        else:
            text = doc.content
        raw_documents[doc.doc_type] = text

    if not raw_documents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "NO_DOCUMENTS", "message": "At least one document is required."}
        )

    # ── Apply provider override if provided ────────────────────────
    original_provider = config.TARGET_CLOUD_PROVIDER
    if request.provider_override:
        config.TARGET_CLOUD_PROVIDER = request.provider_override.lower()

    try:
        # ── Build Document Corpus (FR-1 truncation applied) ────────
        corpus = build_document_corpus(raw_documents)

        # ── Build Prompt Payload (FR-2 schema injection) ───────────
        payload = build_prompt_payload(corpus)

        # ── Call Cloud Model (FR-3 routing + retry + CB) ───────────
        try:
            summary = call_cloud_model(
                system=payload["system"],
                user=payload["user"],
            )
        except RuntimeError as e:
            err_msg = str(e)
            if "Circuit breaker OPEN" in err_msg:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={"error": "CIRCUIT_BREAKER_OPEN", "message": err_msg}
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={"error": "CLOUD_MODEL_FAILURE", "message": err_msg}
            )

        # ── Deterministic Validation (FR-4) ────────────────────────
        validated_summary = validate_summary(summary, corpus)

        # ── Persist to local storage ───────────────────────────────
        save_result(validated_summary)

        return JSONResponse(content=validated_summary)

    finally:
        # Restore original provider after override
        config.TARGET_CLOUD_PROVIDER = original_provider


# ── Job History Endpoints ────────────────────────────────────────────────────────

@app.get("/jobs", tags=["History"])
async def list_jobs(limit: int = 50):
    """List all saved discharge summary jobs (newest first)."""
    return {"jobs": list_results(limit=limit), "total": len(list_results(limit=10000))}


@app.get("/jobs/{job_id}", tags=["History"])
async def get_job(job_id: str):
    """Retrieve a full saved discharge summary by job ID."""
    result = load_result(job_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "JOB_NOT_FOUND", "message": f"No saved job with id '{job_id}'."}
        )
    return JSONResponse(content=result)


@app.delete("/jobs/{job_id}", tags=["History"])
async def delete_job(job_id: str):
    """Delete a saved job from local storage."""
    deleted = delete_result(job_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "JOB_NOT_FOUND", "message": f"No saved job with id '{job_id}'."}
        )
    return {"deleted": True, "job_id": job_id}


# ── Exception Handlers ─────────────────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"error": "INTERNAL_SERVER_ERROR", "message": str(exc)},
    )


# ── Run with uvicorn ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
