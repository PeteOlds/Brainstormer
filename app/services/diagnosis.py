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


# BUG.170: a diagnosis that tells a non-technical user to "contact the
# developers" is not actionable. Reject these and fall back to concrete
# steps the user can actually take in the UI.
_DEFLECTION_PHRASES = (
    "contact the developers",
    "contact developer",
    "contact support",
    "ask them to investigate",
    "they will likely need to",
    "they'll likely need to",
    "review the code",
    "test it thoroughly",
    "consult a developer",
    "seek help from",
)

_ACTION_ARTIFACTS = (
    "src/",
    "app.py",
    "tests.py",
    "requirements.txt",
    "endpoint",
    "route",
    "status code",
    "return",
    "fix failing tests",
    "re-verify",
)


def is_actionable_diagnosis(text: str | None) -> bool:
    """A diagnosis must name a concrete artefact and avoid deflection."""
    value = (text or "").strip()
    if len(value) < 40:
        return False
    lowered = value.lower()
    if any(phrase in lowered for phrase in _DEFLECTION_PHRASES):
        return False
    return any(artifact in lowered for artifact in _ACTION_ARTIFACTS)


def actionable_fallback(
    failed_tests: list[str] | None = None,
    last_error: str | None = None,
) -> str:
    """Plain-language, UI-actionable result when the model deflects."""
    parts = []
    if last_error and not failed_tests:
        parts.append("The app failed to start.")
    if failed_tests:
        parts.append(
            "Failing checks: " + ", ".join(str(x)[:160] for x in failed_tests[:5]) + "."
        )
    if last_error:
        parts.append(f"Last error: {str(last_error)[:200]}.")
    parts.append(
        "In the Build tab choose Fix failing tests to queue a code repair, "
        "review the generated src/app.py and requirements.txt, confirm the "
        "preview with Write files, then Re-verify and run the tests again. "
        "If a check targets an endpoint you did not ask for, remove that "
        "check on the Tests tab."
    )
    return " ".join(parts)
