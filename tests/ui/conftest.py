"""Browser (Playwright) test harness for the Flutter web shell.

Flutter paints into a canvas, so the shell tests drive the accessibility tree
rather than the DOM. They are opt-in:

    pytest -m ui tests/ui/

Nothing here touches Redis, Ollama or the network: Celery is eager and the
app is served from a throwaway SQLite database on a local port.
"""

import pytest


def pytest_collection_modifyitems(config, items):
    """Skip UI tests unless `-m ui` (or another marker expr) was passed."""
    if "ui" in (config.option.markexpr or ""):
        return
    skip = pytest.mark.skip(reason="UI tests: run with `pytest -m ui`")
    for item in items:
        if "ui" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()
