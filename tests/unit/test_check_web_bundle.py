"""Guardrail test: detect stale Flutter web bundles (deploy process)."""

from unittest.mock import patch

from scripts import check_web_bundle


def test_current_bundle_passes(tmp_path, capsys):
    version = check_web_bundle.VERSION_FILE.read_text().strip()
    js = tmp_path / "main.dart.js"
    js.write_text(f'A.t("Brainstormer v{version}")')
    with patch.object(check_web_bundle, "BUNDLE_JS", js):
        assert check_web_bundle.main(["--require"]) == 0
    assert "Web bundle OK" in capsys.readouterr().out


def test_stale_bundle_fails_with_helpful_message(tmp_path, capsys):
    js = tmp_path / "main.dart.js"
    js.write_text('A.t("Brainstormer v0.135.1")')
    with patch.object(check_web_bundle, "BUNDLE_JS", js):
        assert check_web_bundle.main(["--require"]) == 1
    out = capsys.readouterr().out
    assert "Stale web bundle" in out
    assert "build_web.sh" in out


def test_missing_bundle_fails_only_when_required(tmp_path, capsys):
    with patch.object(check_web_bundle, "BUNDLE_JS", tmp_path / "missing.js"):
        assert check_web_bundle.main([]) == 0
        assert check_web_bundle.main(["--require"]) == 1
    assert "build_web.sh" in capsys.readouterr().out
