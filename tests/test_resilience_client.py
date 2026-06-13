"""
test_resilience_client.py — PRD Test 2

Test: Simulate 5 consecutive 503 errors from the cloud provider and assert
that the circuit breaker switches to OPEN state, blocking subsequent calls.

Uses monkeypatching to avoid real network requests.
"""

import time
import pytest

import cloud_client
from cloud_client import (
    CircuitBreaker,
    CircuitState,
    RetryableError,
    reset_circuit_breaker,
    get_circuit_breaker,
)
from config import config


@pytest.fixture(autouse=True)
def reset_cb():
    """Reset circuit breaker state before each test."""
    reset_circuit_breaker()
    yield
    reset_circuit_breaker()


@pytest.fixture(autouse=True)
def enable_compliance_gate(monkeypatch):
    """Enable compliance gate so cloud calls are attempted."""
    monkeypatch.setattr(config, "COMPLIANCE_GATE_SIGNED", True)
    monkeypatch.setattr(config, "MAX_RETRY_ATTEMPTS", 0)  # No retries — fail fast
    monkeypatch.setattr(config, "RETRY_DELAYS", [0, 0, 0])  # Zero delay for tests


class TestCircuitBreaker:
    """Unit tests for the CircuitBreaker class itself."""

    def test_initial_state_is_closed(self):
        cb = CircuitBreaker()
        assert cb.state == CircuitState.CLOSED

    def test_failures_below_threshold_keep_circuit_closed(self):
        cb = CircuitBreaker(failure_threshold=5, window_seconds=60)
        for _ in range(4):
            cb.record_failure()
        assert cb.state == CircuitState.CLOSED

    def test_reaching_threshold_opens_circuit(self):
        """5 consecutive failures must open the circuit."""
        cb = CircuitBreaker(failure_threshold=5, window_seconds=60)
        for _ in range(5):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN

    def test_open_circuit_blocks_requests(self):
        cb = CircuitBreaker(failure_threshold=5, window_seconds=60, cooldown_seconds=30)
        for _ in range(5):
            cb.record_failure()
        assert cb.allow_request() is False

    def test_cooldown_expiry_allows_half_open(self):
        """After cooldown expires, circuit should transition to HALF_OPEN."""
        cb = CircuitBreaker(failure_threshold=5, window_seconds=60, cooldown_seconds=0.1)
        for _ in range(5):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN

        time.sleep(0.15)  # Let cooldown expire
        result = cb.allow_request()
        assert result is True
        assert cb.state == CircuitState.HALF_OPEN

    def test_success_resets_circuit_to_closed(self):
        cb = CircuitBreaker(failure_threshold=5, window_seconds=60)
        for _ in range(5):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN
        cb.record_success()
        assert cb.state == CircuitState.CLOSED
        assert len(cb.failure_timestamps) == 0

    def test_failures_outside_window_are_pruned(self):
        """Failures older than the window should not count toward the threshold."""
        cb = CircuitBreaker(failure_threshold=5, window_seconds=0.1)
        for _ in range(4):
            cb.record_failure()
        time.sleep(0.15)  # Let window expire
        cb.record_failure()  # Only 1 failure in the current window
        assert cb.state == CircuitState.CLOSED


class TestResilienceIntegration:
    """Integration tests simulating consecutive 503 failures triggering circuit breaker."""

    def test_five_consecutive_503s_open_circuit_breaker(self, monkeypatch):
        """
        PRD Requirement: 5 consecutive connection failures within 60s window
        must switch circuit breaker to OPEN state.
        """
        call_count = {"n": 0}

        def mock_provider_fn(system: str, user: str) -> dict:
            call_count["n"] += 1
            raise RetryableError("Simulated 503 Service Unavailable", status_code=503)

        # Route both providers to our mock
        monkeypatch.setitem(cloud_client.PROVIDER_MAP, "groq", mock_provider_fn)
        monkeypatch.setattr(config, "TARGET_CLOUD_PROVIDER", "groq")

        cb = get_circuit_breaker()
        assert cb.state == CircuitState.CLOSED

        # Trigger 5 failures
        for i in range(5):
            try:
                cloud_client.call_cloud_model("system", "user")
            except Exception:
                pass  # Expected — we're testing the side effects

        # Assert circuit breaker opened
        assert cb.state == CircuitState.OPEN, (
            f"Expected circuit breaker state OPEN after 5 failures, got {cb.state}"
        )

    def test_open_circuit_blocks_sixth_request(self, monkeypatch):
        """
        After circuit opens, the 6th request must be blocked immediately
        without calling the provider.
        """
        call_count = {"n": 0}

        def mock_provider_fn(system: str, user: str) -> dict:
            call_count["n"] += 1
            raise RetryableError("Simulated 503", status_code=503)

        monkeypatch.setitem(cloud_client.PROVIDER_MAP, "groq", mock_provider_fn)
        monkeypatch.setattr(config, "TARGET_CLOUD_PROVIDER", "groq")

        # Trigger 5 failures to open the breaker
        for _ in range(5):
            try:
                cloud_client.call_cloud_model("system", "user")
            except Exception:
                pass

        cb = get_circuit_breaker()
        assert cb.state == CircuitState.OPEN

        pre_open_count = call_count["n"]

        # 6th call should be blocked
        try:
            cloud_client.call_cloud_model("system", "user")
        except RuntimeError as e:
            assert "Circuit breaker OPEN" in str(e) or "circuit" in str(e).lower()
        except Exception:
            pass

        # Provider must NOT have been called again
        assert call_count["n"] == pre_open_count, (
            "Cloud provider should NOT be called when circuit breaker is OPEN"
        )

    def test_retryable_status_codes_trigger_retry(self, monkeypatch):
        """429, 500, 502, 503 should be retried (up to MAX_RETRY_ATTEMPTS)."""
        monkeypatch.setattr(config, "MAX_RETRY_ATTEMPTS", 2)
        monkeypatch.setattr(config, "RETRY_DELAYS", [0, 0, 0])

        attempt_count = {"n": 0}

        def mock_provider_fn(system: str, user: str) -> dict:
            attempt_count["n"] += 1
            raise RetryableError("429 rate limit", status_code=429)

        monkeypatch.setitem(cloud_client.PROVIDER_MAP, "groq", mock_provider_fn)
        monkeypatch.setattr(config, "TARGET_CLOUD_PROVIDER", "groq")

        try:
            cloud_client.call_cloud_model("system", "user")
        except Exception:
            pass

        # Should have attempted MAX_RETRY_ATTEMPTS + 1 = 3 times
        assert attempt_count["n"] == 3, (
            f"Expected 3 total attempts (1 + 2 retries), got {attempt_count['n']}"
        )
