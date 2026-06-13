"""
test_compliance_gate.py — PRD Test 1

Test: Initialize with COMPLIANCE_GATE_SIGNED=false and assert that:
  - POST /generate returns HTTP 403 Forbidden
  - No outbound network requests are made
"""

import os
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def set_compliance_gate_false(monkeypatch):
    """Force compliance gate to unsigned state for all tests in this module."""
    monkeypatch.setenv("COMPLIANCE_GATE_SIGNED", "false")
    # Reload config to pick up environment change
    import config as cfg
    cfg.config.COMPLIANCE_GATE_SIGNED = False
    yield
    cfg.config.COMPLIANCE_GATE_SIGNED = False


@pytest.fixture()
def client():
    """Create a TestClient with fresh app import."""
    from main import app
    return TestClient(app, raise_server_exceptions=False)


SAMPLE_PAYLOAD = {
    "documents": [
        {
            "doc_type": "discharge_card",
            "content": "Patient: John Doe. Admission: 2026-05-01. Discharge: 2026-05-05. Diagnosis: Hypertension.",
            "mime_type": "text/plain",
            "is_base64": False,
        }
    ]
}


class TestComplianceGate:
    """Test suite for compliance gate enforcement."""

    def test_unsigned_gate_returns_403(self, client):
        """
        PRD Requirement: When COMPLIANCE_GATE_SIGNED != 'true',
        the /generate endpoint must return HTTP 403 Forbidden.
        """
        response = client.post("/generate", json=SAMPLE_PAYLOAD)
        assert response.status_code == 403, (
            f"Expected 403 Forbidden when compliance gate is unsigned, "
            f"got {response.status_code}"
        )

    def test_403_response_contains_error_code(self, client):
        """Response body must contain COMPLIANCE_GATE_UNSIGNED error code."""
        response = client.post("/generate", json=SAMPLE_PAYLOAD)
        body = response.json()
        detail = body.get("detail", {})
        assert detail.get("error") == "COMPLIANCE_GATE_UNSIGNED", (
            f"Expected error code 'COMPLIANCE_GATE_UNSIGNED', got: {detail}"
        )

    def test_403_response_mentions_mock_mode(self, client):
        """Response must indicate MOCK_MODE is active."""
        response = client.post("/generate", json=SAMPLE_PAYLOAD)
        body = response.json()
        detail = body.get("detail", {})
        assert detail.get("mode") == "MOCK_MODE", (
            f"Expected mode='MOCK_MODE' in response, got: {detail}"
        )

    def test_no_cloud_call_when_gate_unsigned(self, client, monkeypatch):
        """
        Verify that call_cloud_model is never invoked when the compliance gate
        is not signed (no outbound network traffic).
        """
        call_count = {"count": 0}

        def mock_call(*args, **kwargs):
            call_count["count"] += 1
            return {}

        monkeypatch.setattr("main.call_cloud_model", mock_call)

        client.post("/generate", json=SAMPLE_PAYLOAD)
        assert call_count["count"] == 0, (
            "call_cloud_model should NOT be invoked when compliance gate is unsigned"
        )

    def test_health_check_unaffected_by_gate(self, client):
        """The /health endpoint must remain accessible regardless of compliance gate state."""
        response = client.get("/health")
        assert response.status_code == 200

    def test_status_shows_unsigned(self, client):
        """GET /status should reflect that the compliance gate is unsigned."""
        response = client.get("/status")
        assert response.status_code == 200
        body = response.json()
        assert body["compliance_gate"] == "unsigned"
        assert body["mode"] == "mock"
