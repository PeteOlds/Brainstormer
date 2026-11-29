# Brainstormer

AI-driven business idea generator and evaluator. Ideas move through a V2
lifecycle (SPARK → SCOPE → MAP → SHIP → SCALE, plus DROP/FREEZE/ARCHIVE), with
AI-generated Briefs, Designs, code builds and reviews at the later stages.

The browser client is a Flutter web bundle served at `/` by Flask. The legacy
Jinja pages are retained under `/jinja` as a temporary fallback (RM-013).

## Quickstart (local development)

Prerequisites: Python 3.12+, Redis, and Ollama on `127.0.0.1:11434`.

```bash
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt

cp .env.example .env       # set SECRET_KEY, JWT_SECRET_KEY, FERNET_KEY
redis-server               # or use the provided compose stack
ollama serve
flask db upgrade
python run.py              # http://127.0.0.1:8000
```

In separate terminals, start the workers (they are not auto-started):

```bash
celery -A app.tasks worker -Q ollama -c 1 --loglevel=info
celery -A app.tasks worker -Q opencode -c 1 --loglevel=info
celery -A app.tasks worker -Q default -c 4 --loglevel=info
celery -A app.tasks beat --loglevel=info
```

If you change Dart code, rebuild the web bundle with
`./scripts/build_web.sh`. Never run plain `flutter build web` — the script
passes `--no-web-resources-cdn` so CanvasKit is served same-origin.

### Docker deployment

`docker compose up -d --force-recreate web` serves HTTPS on port 8000. Generate
local TLS material with `./scripts/gen_certs.sh` (`certs/` is gitignored).
PostgreSQL and Redis run as containers; workers and beat must be started with
the queues listed above. Check `/api/ready` before restarting.

## What it does

- **Ideas and evaluations** — idea generation, secondary analyses, voting, comments and discussion threads.
- **V2 lifecycle** — Brief after SPARK, Design after MAP, Build after SHIP/SCALE plus a current Design doc.
- **Scale collaboration** — child ideas (enhancements/bug fixes), releases, bulk actions, release notes and GitHub push.
- **Agentic builds** — typed design contract, manifest lint, server-authored `AGENTS.md`, three checkpoints, and an automatic post-build release review shown on the Build tab.
- **Chat and diagnosis** — per-idea chat, test-failure and app-startup diagnosis, log tail/copy/clear.
- **AI providers** — local Ollama by default; LiteLLM-hosted providers and OpenCode are per-instance options with budgets and DLP.
- **Internal prompts** — shared prompts are listed and maintained by Site Administrators under Admin → Internal AI Prompts. Per-instance idea prompts stay per-instance.

## Testing and checks

```bash
source venv/bin/activate
pytest                                  # full suite; coverage gate is 75%
pytest tests/unit/ -q --no-cov           # fast subset
python scripts/check_no_external_calls.py
python scripts/check_no_credentials_in_config.py
python scripts/check_no_secrets.py
python scripts/check_api_contract.py
python scripts/check_dependencies.py     # pip-audit gate
python scripts/check_types.py            # mypy baseline ratchet
python scripts/check_version_sync.py     # Flutter/backend version match

(cd flutter && flutter test && flutter analyze)
pytest -m ui tests/ui/ --no-cov          # browser UI tests
```

`fast-checks` (black, isort, mypy ratchet), `guardrails` and `drill` are
required status checks on `main`. Work happens on short-lived branches in
worktrees and lands via squash-merged PRs — see
[docs/opencode-workflow.md](docs/opencode-workflow.md).

## Documentation

- [Architecture](docs/architecture.md)
- [ERD](docs/erd.md)
- [Install & configuration](docs/install-config.md)
- [User guide](docs/user-guide.md)
- [OpenCode workflow](docs/opencode-workflow.md)
- [Security & privacy guardrails](Guardrail.md)
- [Product requirements (V2)](PRD_V2.md)
- [Roadmap](docs/ROADMAP.md) · [Release notes](ReleaseNotes.md)

## API reference (selected)

- **Auth**: `POST /api/v1/register`, `POST /api/v1/login`, `POST /api/v1/refresh`, `GET /api/v1/me`
- **Ideas**: `GET/POST /api/v1/ideas`, `GET/PATCH /api/v1/ideas/{id}`, `POST /api/v1/ideas/{id}/vote`, `POST /api/v1/ideas/{id}/actions`, `POST /api/v1/ideas/{id}/run-full`, `GET /api/v1/pipeline/status`
- **Scale**: `GET /api/v1/ideas/{id}/children`, `/api/v1/releases/...`, `/api/v1/instances/{id}/managed-apps/...`
- **Admin**: `/api/v1/admin/stats`, `/api/v1/admin/activity/stats`, `/api/v1/admin/internal-prompts` (site admin)
- **Health**: `GET /api/health` (liveness), `GET /api/ready` (readiness and queue depth)

All API responses use the `{success, data}` envelope; errors add `message`.

## Security and privacy

Local by default; hosted providers are per-instance opt-ins. Prompt configs and
GitHub PATs are Fernet-encrypted at rest. Internal prompts are site-admin only,
and instance data is scoped to members of that instance (D-01/D-11). Logging
carries hashes and IDs, never prompt bodies or secrets.

Versioning follows [Semantic Versioning](https://semver.org/); the current
build is in [VERSION](VERSION).
