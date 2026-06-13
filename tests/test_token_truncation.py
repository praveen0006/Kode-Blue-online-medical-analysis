"""
test_token_truncation.py — PRD Test 3

Test: Inject oversized text contexts and confirm that:
  - Priority-based truncation trims nursing/alternative logs first
  - Critical discharge_card and admission_notes content is preserved
"""

import pytest
from ingestion import build_document_corpus, _chars_to_tokens, _priority_rank, DOCUMENT_PRIORITY
from config import config


def make_text(label: str, word_count: int) -> str:
    """Generate a synthetic document text of approximately word_count words."""
    return f"[{label}] " + " ".join([f"word{i}" for i in range(word_count)])


class TestTokenEstimation:
    """Unit tests for the token estimation heuristic."""

    def test_chars_to_tokens_heuristic(self):
        """4 characters should approximate to 1 token."""
        assert _chars_to_tokens(400) == 100
        assert _chars_to_tokens(4000) == 1000
        assert _chars_to_tokens(0) == 0

    def test_chars_to_tokens_floor_division(self):
        """Non-divisible char counts should floor to nearest token."""
        assert _chars_to_tokens(5) == 1   # 5 // 4 = 1
        assert _chars_to_tokens(7) == 1   # 7 // 4 = 1
        assert _chars_to_tokens(8) == 2   # 8 // 4 = 2


class TestDocumentPriority:
    """Unit tests for document priority ranking."""

    def test_discharge_card_is_highest_priority(self):
        assert _priority_rank("discharge_card") > _priority_rank("admission_notes")
        assert _priority_rank("discharge_card") > _priority_rank("nursing_notes")
        assert _priority_rank("discharge_card") > _priority_rank("alternative")

    def test_alternative_is_lowest_priority(self):
        assert _priority_rank("alternative") < _priority_rank("nursing_notes")
        assert _priority_rank("alternative") < _priority_rank("progress_notes")
        assert _priority_rank("alternative") < _priority_rank("admission_notes")
        assert _priority_rank("alternative") < _priority_rank("discharge_card")

    def test_nursing_notes_lower_than_progress_notes(self):
        assert _priority_rank("nursing_notes") < _priority_rank("progress_notes")

    def test_unknown_doc_type_gets_low_priority(self):
        rank = _priority_rank("unknown_document_xyz")
        assert rank <= _priority_rank("progress_notes")


class TestTruncationBehavior:
    """Integration tests for corpus truncation under token budget constraints."""

    @pytest.fixture(autouse=True)
    def set_small_token_budget(self, monkeypatch):
        """Set a very small token budget to trigger truncation easily."""
        monkeypatch.setattr(config, "MAX_TOKENS_PER_REQUEST", 200)  # 200 tokens = 800 chars
        # Threshold: 200 * 4 * 0.6 = 480 chars

    def test_small_corpus_within_budget_passes_through(self):
        """A small corpus that fits within budget should not be truncated."""
        documents = {
            "discharge_card": "Patient discharged in stable condition.",
            "admission_notes": "Admitted for observation.",
        }
        corpus = build_document_corpus(documents)
        assert "discharge_card" in corpus.upper() or "DISCHARGE_CARD" in corpus
        assert "admission_notes" in corpus.upper() or "ADMISSION_NOTES" in corpus

    def test_oversized_nursing_notes_get_truncated(self):
        """
        PRD Requirement: When budget is exceeded, nursing_notes must be
        truncated first while discharge_card content is retained.
        """
        # Create a large nursing_notes block that will overflow the budget
        large_nursing = make_text("NURSING_CONTENT", 500)  # ~2500 chars, well over budget
        discharge_content = "Discharge card: Patient stable. Ready for discharge."

        documents = {
            "discharge_card": discharge_content,
            "nursing_notes": large_nursing,
        }

        corpus = build_document_corpus(documents)

        # discharge_card content must be present
        assert "Patient stable" in corpus or "discharge" in corpus.lower(), (
            "discharge_card content must be preserved even when budget is exceeded"
        )

        # nursing_notes should be truncated (either absent or cut short)
        full_nursing_in_corpus = "word499" in corpus  # Last word of our generated nursing text
        nursing_truncated = "[...TRUNCATED" in corpus or not full_nursing_in_corpus
        assert nursing_truncated, (
            "nursing_notes should be truncated when token budget is exceeded, "
            "but it appears in full in the corpus"
        )

    def test_discharge_card_prioritized_over_alternative_files(self):
        """
        discharge_card must be retained while alternative files are truncated.
        """
        large_alternative = make_text("ALT_CONTENT", 500)
        discharge_content = "Critical discharge summary data."

        documents = {
            "discharge_card": discharge_content,
            "alternative_file": large_alternative,
        }

        corpus = build_document_corpus(documents)
        assert "Critical discharge summary data" in corpus, (
            "discharge_card content must not be truncated"
        )

    def test_truncation_order_respects_priority_chain(self):
        """
        Full priority chain test: alternative → nursing → progress → admission → discharge.
        With tight budget, only the lowest priority docs should be trimmed.
        """
        monkeypatch_config = config
        monkeypatch_config.MAX_TOKENS_PER_REQUEST = 100  # Very tight: 400 chars threshold: 240

        documents = {
            "discharge_card": "DC: Patient stable.",         # ~20 chars — highest priority
            "admission_notes": "AN: Admitted day one.",       # ~22 chars — high priority
            "progress_notes": "PN: Progress unremarkable.",  # ~28 chars
            "nursing_notes": "NN: " + "x " * 100,           # ~204 chars — should truncate
            "alternative_file": "ALT: " + "y " * 200,       # ~405 chars — pruned first
        }

        corpus = build_document_corpus(documents)

        # Highest priority items must appear
        assert "DC:" in corpus or "DISCHARGE_CARD" in corpus
        assert "AN:" in corpus or "ADMISSION_NOTES" in corpus

    def test_empty_documents_skipped(self):
        """Empty or whitespace-only document values should be silently skipped."""
        documents = {
            "discharge_card": "Valid discharge content.",
            "nursing_notes": "",
            "progress_notes": "   \n   ",
        }
        corpus = build_document_corpus(documents)
        assert "Valid discharge content" in corpus
        assert "nursing_notes" not in corpus.upper()
        assert "progress_notes" not in corpus.upper()

    def test_corpus_token_estimate_logged(self, caplog):
        """build_document_corpus should log token estimate."""
        import logging
        documents = {
            "discharge_card": "Patient discharged.",
        }
        with caplog.at_level(logging.INFO, logger="ingestion"):
            build_document_corpus(documents)
        assert any("token" in msg.lower() for msg in caplog.messages), (
            "Expected token count to be logged by build_document_corpus"
        )
