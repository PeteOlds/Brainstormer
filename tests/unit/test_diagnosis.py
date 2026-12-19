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


def test_actionability_gate_rejects_deflection():
    from app.services.diagnosis import actionable_fallback, is_actionable_diagnosis

    deflection = (
        "It appears your application is having trouble with a specific part "
        "of its functionality. To fix this, you'll need to contact the "
        "developers and ask them to investigate the image analysis code."
    )
    assert not is_actionable_diagnosis(deflection)
    assert is_actionable_diagnosis(
        "src/app.py: the /upload route returns 400 because it expects a "
        "different field name; return 2xx after saving the file."
    )
    fallback = actionable_fallback(["POST /upload -> 400"])
    assert "Fix failing tests" in fallback
    assert "POST /upload -> 400" in fallback
