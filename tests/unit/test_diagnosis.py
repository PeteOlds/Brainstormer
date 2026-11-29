"""Diagnosis retries once and always returns a friendly string."""

from unittest.mock import patch

from app.services.diagnosis import diagnose_with_ollama
from app.services.ollama_client import OllamaError


def test_retry_then_success():
    with patch("app.services.ollama_client.OllamaClient") as client_cls:
        client_cls.return_value.generate_sync.side_effect = [
            OllamaError("Ollama did not respond"),
            {"response": "Likely a missing dependency."},
        ]
        result = diagnose_with_ollama("prompt")
    assert "missing dependency" in result
    assert client_cls.return_value.generate_sync.call_count == 2


def test_two_failures_are_friendly():
    with patch("app.services.ollama_client.OllamaClient") as client_cls:
        client_cls.return_value.generate_sync.side_effect = [
            OllamaError("timeout"),
            OllamaError("timeout"),
        ]
        result = diagnose_with_ollama("prompt")
    assert "did not respond" in result
    assert "Traceback" not in result
