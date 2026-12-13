"""Friendly local-model diagnosis with one retry.

Diagnosis is advisory. A slow or unavailable Ollama instance must produce a
plain sentence, never a dropped connection or an HTML error page.
"""

import structlog

logger = structlog.get_logger()


def diagnose_with_ollama(
    prompt: str, model: str = "llama3:8b", timeout: float = 120.0
) -> str:
    """Return a diagnosis string, retrying once on a typed Ollama failure."""
    # Import lazily so tests and providers can patch the client module.
    from app.services.ollama_client import OllamaClient, OllamaError

    client = OllamaClient(timeout=timeout)
    for attempt in range(2):
        try:
            response = client.generate_sync(
                prompt=prompt,
                model=model,
                format=None,
                options={"temperature": 0.2},
            )
            text = (
                response.get("response", "")
                if isinstance(response, dict)
                else str(response)
            )
            if text and str(text).strip() not in ("{}", "{  }"):
                return str(text).strip()
            return "The AI could not produce a diagnosis. Check the log and the reported failures."
        except OllamaError as exc:
            if attempt == 0:
                logger.warning("diagnosis_retry", model=model, error=str(exc)[:200])
                continue
            return (
                f"Diagnosis failed: the local model '{model}' did not respond. "
                "Try again later."
            )
    return "Diagnosis failed: no response from the local model."
