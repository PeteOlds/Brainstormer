"""Deterministic guardrails for generated build manifests."""

from app.services.build_agents import render_agents_md
from app.services.build_manifest_checks import (
    BuildManifestError,
    check_manifest_files,
    ensure_manifest_files,
)


def _files(**overrides):
    base = [
        {"path": "app.py", "content": "print('hello')\n"},
        {"path": "requirements.txt", "content": "flask\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n\nRun python app.py.\n"},
    ]
    base.extend(overrides.get("extra", []))
    return base


def test_clean_manifest_has_no_problems():
    assert check_manifest_files(_files(), require_agents_md=True) == []


def test_long_source_file_is_rejected():
    files = _files(extra=[{"path": "big.py", "content": "x = 1\n" * 301}])
    problems = check_manifest_files(files)
    assert any("big.py has 301 lines" in p for p in problems)


def test_long_data_file_is_allowed():
    files = _files(extra=[{"path": "package-lock.json", "content": "x\n" * 500}])
    assert check_manifest_files(files) == []


def test_placeholder_marker_is_rejected():
    files = _files(extra=[{"path": "stub.py", "content": "# TODO: implement later\n"}])
    problems = check_manifest_files(files)
    assert any("stub.py contains" in p for p in problems)


def test_placeholder_lint_message_names_the_offending_line():
    """BUG.172: lint messages share placeholder_offending_lines()."""
    files = _files(extra=[{"path": "stub.py", "content": "x = 1\n# FIXME: later\n"}])
    problems = check_manifest_files(files)
    assert any("stub.py:2:" in p and "FIXME" in p for p in problems)


def test_html_placeholder_attribute_and_prose_are_not_stubs():
    """BUG.172 live tails: real forms and docs were rejected because the
    regex matched the word anywhere, including HTML placeholder= attrs."""
    files = _files(
        extra=[
            {
                "path": "templates/form.html",
                "content": (
                    '<input placeholder="Enter your name">\n'
                    '<input type="text" placeholder="TODO list title">\n'
                ),
            },
            {
                "path": "README.md",
                "content": (
                    "The form uses a placeholder attribute for hints.\n"
                    "This is not a stub; every screen is implemented.\n"
                ),
            },
            {
                "path": "src/labels.py",
                "content": 'PLACEHOLDER_TEXT = "Enter your name"\n',
            },
        ]
    )
    assert check_manifest_files(files) == []


def test_real_stub_shapes_are_still_rejected():
    stubs = {
        "js_comment.js": "// TODO: wire up\nconsole.log(1)\n",
        "block.css": "/* FIXME: finish styles */\nbody {}\n",
        "html_comment.html": "<!-- STUB: page pending -->\n<p>hi</p>\n",
        "marker.py": "TODO\n",
        "raise.py": "def f():\n    raise NotImplementedError\n",
        "ellipsis.py": "def f():\n    # ...\n    pass\n",
    }
    for path, content in stubs.items():
        problems = check_manifest_files(
            _files(extra=[{"path": path, "content": content}])
        )
        assert any(f"{path} contains" in p for p in problems), path


def test_placeholder_offending_lines_supports_dicts_and_objects():
    from types import SimpleNamespace

    from app.services.build_manifest_checks import placeholder_offending_lines

    files = [
        {"path": "a.py", "content": "ok = 1\n# TODO: a\n"},
        SimpleNamespace(path="b.js", content="// FIXME: b\n// XXX: c\n"),
    ]
    assert placeholder_offending_lines(files) == [
        "a.py:2: # TODO: a",
        "b.js:1: // FIXME: b",
        "b.js:2: // XXX: c",
    ]
    assert placeholder_offending_lines(files, limit=1) == ["a.py:2: # TODO: a"]
    assert placeholder_offending_lines([]) == []


def test_unsafe_path_is_rejected():
    files = _files(extra=[{"path": "../escape.py", "content": "x = 1\n"}])
    assert any("unsafe file path" in p for p in check_manifest_files(files))


def test_missing_agents_md_is_reported():
    files = [f for f in _files() if f["path"] != "AGENTS.md"]
    problems = check_manifest_files(files, require_agents_md=True)
    assert any("AGENTS.md is missing" in p for p in problems)


def test_ensure_raises_with_all_problems():
    files = _files(
        extra=[
            {"path": "stub.py", "content": "TODO\n"},
            {"path": "big.py", "content": "x\n" * 301},
        ]
    )
    try:
        ensure_manifest_files(files)
    except BuildManifestError as exc:
        message = str(exc)
        assert "stub.py" in message and "big.py" in message
    else:
        raise AssertionError("expected BuildManifestError")


def test_agents_md_is_server_authored_and_compact():
    content = render_agents_md(_files()[:2], target_name="IDEA-1234")
    assert "# AGENTS.md" in content
    assert "IDEA-1234" in content
    assert "python app.py" in content
    assert "pip install" in content
    assert len(content.splitlines()) < 60
    assert not check_manifest_files([{"path": "AGENTS.md", "content": content}])


def test_node_stack_detected():
    content = render_agents_md(
        [
            {"path": "package.json", "content": "{}"},
            {"path": "src/index.js", "content": "console.log(1)"},
        ]
    )
    assert "Node.js" in content
    assert "npm start" in content


def test_incremental_preview_cannot_drop_working_contracted_route():
    """REQ.150: a slice that removes a working contracted route is rejected."""
    from app.services.build_manifest_checks import (
        BuildManifestError,
        ensure_manifest_files,
    )

    existing = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
                "@app.route('/')\n"
                "def home():\n    return 'ok'\n"
                "@app.route('/api/items')\n"
                "def items():\n    return {'items': []}\n"
            ),
        },
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    # Valid slice: changes home(), keeps /api/items in the merged app.
    valid = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
                "@app.route('/')\n"
                "def home():\n    return 'new home'\n"
                "@app.route('/api/items')\n"
                "def items():\n    return {'items': []}\n"
            ),
        },
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    ensure_manifest_files(
        valid,
        require_agents_md=True,
        contract_routes=[("GET", "/"), ("GET", "/api/items")],
        existing_routes=[("GET", "/"), ("GET", "/api/items")],
        existing_files=existing,
    )
    # Preview overwrites app.py and drops the contracted /api/items route.
    broken = [
        {
            "path": "app.py",
            "content": (
                "from flask import Flask\n"
                "app = Flask(__name__)\n"
                "@app.route('/')\n"
                "def home():\n    return 'new home'\n"
            ),
        }
    ]
    try:
        ensure_manifest_files(
            broken,
            require_agents_md=True,
            contract_routes=[("GET", "/"), ("GET", "/api/items")],
            existing_routes=[("GET", "/"), ("GET", "/api/items")],
            existing_files=existing,
        )
    except BuildManifestError as exc:
        assert "GET /api/items" in str(exc)
        assert "drops working contracted route" in str(exc)
    else:
        raise AssertionError("expected BuildManifestError")


def test_existing_repo_modules_exempt_local_import_on_confirm():
    """BUG.127: `from app import db` with src/app.py already in the
    target repo must not be rejected as an unmapped package."""
    from app.services.build_manifest_checks import check_manifest_files

    files = [
        {"path": "src/models.py", "content": "from app import db\n"},
        {"path": "requirements.txt", "content": "Flask==3.0\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    assert any("imports app" in p for p in check_manifest_files(files))
    assert check_manifest_files(files, existing_modules={"app"}) == []


def test_no_runnable_entry_point_is_a_problem():
    from app.services.build_manifest_checks import check_manifest_files

    files = [
        {"path": "src/initial.sql", "content": "CREATE TABLE t();\n"},
        {"path": "src/file.txt", "content": "notes\n"},
        {"path": "requirements.txt", "content": "Flask==3.0\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    problems = check_manifest_files(files, require_agents_md=True)
    assert any("no runnable entry point" in p for p in problems)
    assert any("app.py/main.py/server.py" in p for p in problems)


def test_undefined_name_is_rejected_with_line_number():
    """REQ.144 live tail (IDEA-3638): secure_filename used, never imported."""
    files = _files(
        extra=[
            {
                "path": "src/app.py",
                "content": (
                    "from flask import Flask\n"
                    "app = Flask(__name__)\n"
                    "name = secure_filename('x')\n"
                ),
            }
        ]
    )
    problems = check_manifest_files(files)
    assert any("src/app.py:3: undefined name 'secure_filename'" in p for p in problems)


def test_defined_names_and_imports_pass_pyflakes_check():
    files = _files(
        extra=[
            {
                "path": "src/app.py",
                "content": (
                    "from werkzeug.utils import secure_filename\n"
                    "name = secure_filename('x')\n"
                    "print(name)\n"
                ),
            }
        ]
    )
    assert not any("undefined name" in p for p in check_manifest_files(files))


def test_syntax_error_does_not_also_report_undefined_names():
    files = _files(extra=[{"path": "broken.py", "content": "def f(:\n    pass\n"}])
    problems = check_manifest_files(files)
    assert any("syntax error" in p for p in problems)
    assert not any("undefined name" in p for p in problems)


SCREEN_DESIGN = {
    "screen_specs": [{"name": "Home", "purpose": "List ideas"}],
}


def test_screen_design_without_ui_files_is_rejected():
    problems = check_manifest_files(_files(), design=SCREEN_DESIGN)
    assert any("no UI files" in p for p in problems)


def test_screen_design_with_ui_files_passes():
    for ui_path in (
        "templates/index.html",
        "src/App.jsx",
        "frontend/app.tsx",
        "static/style.css",
        "web/pages/Home.vue",
    ):
        files = _files(extra=[{"path": ui_path, "content": "<h1>Hi</h1>\n"}])
        problems = check_manifest_files(files, design=SCREEN_DESIGN)
        assert not any("no UI files" in p for p in problems), ui_path


def test_prose_screens_design_also_requires_ui():
    design = {"screens": "Home list and idea detail with empty states."}
    assert any(
        "no UI files" in p for p in check_manifest_files(_files(), design=design)
    )


def test_api_only_design_opts_out_of_ui_gate():
    for screens in (
        "API only — no UI/screens; clients consume the JSON API.",
        "Backend-only service, headless JSON endpoints.",
        "No screens: a pure REST API.",
    ):
        design = {"screens": screens}
        assert check_manifest_files(_files(), design=design) == [], screens
    assert (
        check_manifest_files(_files(), design={"screens": "x", "api_only": True}) == []
    )
    assert check_manifest_files(_files(), design={"screens": "x", "ui": False}) == []


def test_existing_repo_ui_satisfies_the_gate_for_incremental_builds():
    problems = check_manifest_files(_files(), design=SCREEN_DESIGN, existing_ui=True)
    assert not any("no UI files" in p for p in problems)


def test_no_design_means_no_ui_gate():
    assert check_manifest_files(_files()) == []
    assert check_manifest_files(_files(), design=None) == []
    assert check_manifest_files(_files(), design={"screens": ""}) == []


WIRED_APP = (
    "from flask import Flask, render_template\n"
    "app = Flask(__name__)\n"
    "@app.route('/')\n"
    "def home():\n"
    "    return render_template('index.html')\n"
)


def test_screen_design_with_dead_template_is_rejected():
    """BUG.173 live tail (IDEA-7121): template existed at src/templates/
    instance_ports.html but app.py never rendered it and src/routes.py was
    never imported, so the designed screen never reached the user."""
    files = [
        {"path": "src/app.py", "content": "print('hello')\n"},
        {
            "path": "src/templates/instance_ports.html",
            "content": "<h1>Instance Ports</h1>\n",
        },
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    problems = check_manifest_files(files, design=SCREEN_DESIGN)
    assert any("never renders instance_ports.html" in p for p in problems)
    assert any("no '/' route" in p for p in problems)


def test_screen_design_rendered_only_by_unimported_module_is_rejected():
    files = [
        {"path": "src/app.py", "content": "print('hello')\n"},
        {
            "path": "src/routes.py",
            "content": (
                "from flask import render_template\n"
                "@app.route('/instance_ports')\n"
                "def ports():\n"
                "    return render_template('instance_ports.html')\n"
            ),
        },
        {
            "path": "src/templates/instance_ports.html",
            "content": "<h1>Instance Ports</h1>\n",
        },
    ]
    problems = check_manifest_files(files, design=SCREEN_DESIGN)
    assert any("never renders instance_ports.html" in p for p in problems)


def test_wired_screen_app_passes():
    files = [
        {"path": "app.py", "content": WIRED_APP},
        {"path": "templates/index.html", "content": "<h1>Hi</h1>\n"},
        {"path": "AGENTS.md", "content": "# AGENTS.md\n"},
    ]
    assert check_manifest_files(files, design=SCREEN_DESIGN) == []


def test_wired_screen_imported_from_package_passes():
    files = [
        {"path": "app.py", "content": "from src.views import bp\n"},
        {
            "path": "src/__init__.py",
            "content": "",
        },
        {
            "path": "src/views.py",
            "content": (
                "from flask import Flask, render_template\n"
                "app = Flask(__name__)\n"
                "@app.route('/')\n"
                "def home():\n"
                "    return render_template('index.html')\n"
            ),
        },
        {"path": "src/templates/index.html", "content": "<h1>Hi</h1>\n"},
    ]
    problems = check_manifest_files(files, design=SCREEN_DESIGN)
    assert not any("never renders" in p for p in problems)
    assert not any("no '/' route" in p for p in problems)


def test_incremental_repo_with_ui_skips_dead_template_check_only():
    """An incremental manifest may touch the entry app while the render
    call lives in a repo module not restated in the manifest. The root
    route is still required (BUG.178)."""
    files = [
        {"path": "app.py", "content": WIRED_APP},
        {"path": "templates/index.html", "content": "<h1>Hi</h1>\n"},
    ]
    problems = check_manifest_files(files, design=SCREEN_DESIGN, existing_ui=True)
    assert not any("never renders" in p for p in problems)
    assert not any("no '/' route" in p for p in problems)


def test_wiring_check_skipped_for_api_only_designs():
    files = [
        {"path": "app.py", "content": "print('hello')\n"},
        {"path": "templates/index.html", "content": "<h1>Hi</h1>\n"},
    ]
    design = {"screens": "API only - no UI/screens."}
    assert check_manifest_files(files, design=design) == []


def test_missing_relative_local_module_is_rejected():
    """BUG.173 live tail: src/routes.py did `from .models import Instance`
    with no src/models.py in the manifest."""
    files = [
        {"path": "app.py", "content": "print('hello')\n"},
        {
            "path": "src/routes.py",
            "content": ("from . import app, db\n" "from .models import Instance\n"),
        },
    ]
    problems = check_manifest_files(files)
    assert any(
        "src/routes.py:2: imports src.models which is not in the manifest" in p
        for p in problems
    )


def test_missing_relative_name_without_package_init_is_rejected():
    files = [
        {"path": "app.py", "content": "print('hello')\n"},
        {"path": "src/routes.py", "content": "from . import db\n"},
    ]
    problems = check_manifest_files(files)
    assert any(
        "src/routes.py:1: imports src.db which is not in the manifest" in p
        for p in problems
    )


def test_provided_local_modules_pass():
    files = [
        {"path": "app.py", "content": "from src.models import Instance\n"},
        {"path": "src/models.py", "content": "class Instance:\n    pass\n"},
        {"path": "src/views.py", "content": "from .models import Instance\n"},
    ]
    problems = check_manifest_files(files)
    assert not any("which is not in the manifest" in p for p in problems)


def test_missing_absolute_local_module_is_rejected():
    files = [
        {"path": "app.py", "content": "from src.models import Instance\n"},
        {"path": "src/views.py", "content": "x = 1\n"},
    ]
    problems = check_manifest_files(files)
    assert any(
        "app.py:1: imports src.models which is not in the manifest" in p
        for p in problems
    )


def test_existing_repo_modules_satisfy_local_imports():
    files = [
        {"path": "src/views.py", "content": "from .models import Instance\n"},
    ]
    problems = check_manifest_files(files, existing_modules={"models"})
    assert not any("which is not in the manifest" in p for p in problems)


def test_third_party_imports_are_not_local_import_problems():
    files = [
        {"path": "app.py", "content": "from flask import Flask\nimport requests\n"},
    ]
    problems = check_manifest_files(files)
    assert not any("which is not in the manifest" in p for p in problems)


def test_incremental_screen_build_still_needs_a_root_route():
    """BUG.178: existing UI on disk must not excuse a rootless entry app."""
    from app.services.build_manifest_checks import ui_wiring_problems

    files = [
        {
            "path": "src/app.py",
            "content": (
                "from flask import Flask, jsonify\n"
                "app = Flask(__name__)\n"
                "@app.route('/api/ports')\n"
                "def ports():\n"
                "    return jsonify([])\n"
            ),
        }
    ]
    problems = ui_wiring_problems(files, SCREEN_DESIGN, existing_ui=True)
    assert any("no '/' route" in p for p in problems)


def test_incremental_screen_build_with_wired_root_passes():
    from app.services.build_manifest_checks import ui_wiring_problems

    problems = ui_wiring_problems(
        [{"path": "src/app.py", "content": WIRED_APP}],
        SCREEN_DESIGN,
        existing_ui=True,
    )
    assert problems == []
