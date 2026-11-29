"""Security response headers."""

import re


def _script_src(csp: str) -> str:
    for part in csp.split(";"):
        if part.strip().startswith("script-src"):
            return part
    return ""


def test_csp_blocks_inline_scripts_without_a_nonce(client):
    """The CSP still refuses inline scripts now that no Jinja HTML is served."""
    res = client.get("/api/health")
    assert res.status_code in (200, 503)
    csp = res.headers.get("Content-Security-Policy", "")
    assert csp, "no Content-Security-Policy header"

    script_src = _script_src(csp)
    assert "unsafe-inline" not in script_src
    assert "nonce-" in script_src


def test_csp_nonce_changes_per_request(client):
    first = client.get("/api/health").headers["Content-Security-Policy"]
    second = client.get("/api/health").headers["Content-Security-Policy"]
    assert re.search(r"'nonce-([^']+)'", first).group(1) != re.search(
        r"'nonce-([^']+)'", second
    ).group(1)


def test_framing_and_sniffing_headers_present(client):
    res = client.get("/api/health")
    csp = res.headers.get("Content-Security-Policy", "")
    assert "frame-ancestors 'none'" in csp
    assert res.headers.get("X-Content-Type-Options") == "nosniff"
