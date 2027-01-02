#!/usr/bin/env bash
# Repeatable live deploy helper for Brainstormer.
#
# Order matters: pull -> verify version sync -> pre-upgrade backup ->
# rebuild Flutter web bundle (flutter/build/ is git-ignored!) -> verify
# bundle version -> restart containers -> verify live health AND served JS.
#
# Manual prerequisites before running (see docs/install-config.md):
#   - any Postgres enum ADD VALUE via psql autocommit + `flask db stamp`
#   - image rebuild/recreate when Dockerfile changed (`git`, ca-certificates)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Work with or without an activated venv; never depend on bare `python`.
if [[ -x "$ROOT/venv/bin/python" ]]; then
  PYTHON="$ROOT/venv/bin/python"
else
  PYTHON="$(command -v python3 || command -v python)"
fi

VERSION="$(cat VERSION)"
echo "==> Deploying v${VERSION}"

# 1. Source version sync (VERSION == Flutter kAppVersion).
"$PYTHON" scripts/check_version_sync.py

# 2. Fast-forward to main (never deploy a dirty or unmerged tree).
if [[ -n "$(git status --porcelain)" ]]; then
  echo "ERROR: working tree is dirty; commit or stash via a patch file first." >&2
  exit 1
fi
git pull --ff-only origin main

# 3. Pre-upgrade backup (golden rule; verify restore drill separately).
STAMP="$(date +%F-%H%M)"
BACKUP="/app/backups/pre-v${VERSION}-${STAMP}.json"
docker exec brainstormer-web flask backup-site --output "$BACKUP"

# 4. Rebuild the git-ignored Flutter web bundle and check its embedded version.
#    Skipping this step is what caused v0.135.1 to remain visible after v0.140.0.
./scripts/build_web.sh
"$PYTHON" scripts/check_web_bundle.py --require

# 5. Drain in-flight Celery tasks before restarting workers (BUG.200).
#    Otherwise a restart kills active tasks and leaves their PromptRun rows
#    stuck as RUNNING ("Orphaned: no live job") until the reconciler fires.
docker exec brainstormer-web python3 scripts/celery_drain.py \
  --timeout "${DEPLOY_DRAIN_TIMEOUT:-600}"

# 6. Restart web and workers so Python changes take effect.
curl -sk --max-time 5 https://127.0.0.1:8000/api/ready >/dev/null
docker restart brainstormer-web \
  brainstormer-worker-default \
  brainstormer-worker-ollama \
  brainstormer-worker-code \
  brainstormer-worker-opencode \
  brainstormer-beat

# 7. Verify backend, DB head and the actual served JS bundle.
sleep 8
curl -sk --max-time 5 https://127.0.0.1:8000/api/ready
docker exec brainstormer-web cat /app/VERSION
docker exec brainstormer-web flask db heads
curl -sk --max-time 15 https://127.0.0.1:8000/main.dart.js \
  | grep -q "Brainstormer v${VERSION}"
echo "==> Live web bundle verified: Brainstormer v${VERSION}"
