# OpenCode + GitHub workflow

How to work on brainstormer with local models without corrupting `main`. Project `AGENTS.md` rules override the global agent defaults; `main` is protected and PR-only.

## 1. Start from an issue

Every piece of work has a roadmap ID (`RM-xxx`, `BUG.xxx`, `REQ.xxx`) and a GitHub issue. Reference the issue in the read-only planning prompt:

```text
Read-only plan for issue #4 (RM-052). Map affected files, data flow and edge
cases. List the files you intend to change. Do not edit anything yet.
```

Approve the plan before switching to build mode.

## 2. Isolate the work in a worktree

Switching branches in one checkout breaks dev servers, migrations and the venv. Use a worktree instead. `git stash` is broken in this repo; move uncommitted work with a patch file if needed.

```bash
git worktree add ../brainstormer-rm052 -b feat/RM-052 main
cd ../brainstormer-rm052
```

In OpenCode, move the session into that directory with `session_move` so all edits stay inside the worktree. Activate the primary checkout's venv by absolute path — worktrees have no venv of their own:

```bash
source /mnt/General/OpenCode/brainstormer/venv/bin/activate
```

## 3. Build in thin, verified slices

One slice = one branch. Keep PR diffs under roughly 400–500 lines. Order work as: schema/contract → handler + happy-path test → UI/polish → hardening. Commit at each verified checkpoint with a semantic prefix (`feat:`, `fix:`, `docs:`), so a bad later stage can be discarded with `git reset --hard HEAD` without losing earlier work.

Before each checkpoint:

```bash
python scripts/check_no_external_calls.py
python scripts/check_no_credentials_in_config.py
python scripts/check_no_secrets.py
pytest <target tests> -q --no-cov
```

Before pushing, run the full suite (`pytest`) and re-run the guardrail scripts.

## 4. PR, checks, squash merge

```bash
git push -u origin feat/RM-052
gh pr create --base main --title "feat: typed design contract (RM-052)" \
  --body "Closes #4 ..."
gh pr checks <number> --watch
```

For a UI-style review of job status, duration and annotations (including failures), use:

```bash
python scripts/pr_checks_report.py <number>
```

It uses the authenticated `gh` CLI and needs no extra dependencies. Required checks are `guardrails` and `drill`. Only squash-merge after they pass:

```bash
gh pr merge <number> --squash --delete-branch
```

Then clean up and, before any risky work, tag a known-good point:

```bash
git worktree remove ../brainstormer-rm052
git tag v0.102.0-stable && git push --tags
```

## 5. Release bookkeeping

Every build bumps `VERSION` (patch, minor or major) and adds a `docs/ReleaseNotes.md` section. GitHub owns outstanding work: `Closes #N` in the PR body closes the issue as `completed`, `scripts/generate_roadmap.py` regenerates `docs/ROADMAP.md` from open issues, and the `release` workflow creates the `vX.Y.Z` tag and GitHub Release on merge to `main`. Do not hand-edit the roadmap table. On deploy, run `./scripts/deploy.sh` (or the steps in `docs/install-config.md`): `flutter/build/` is git-ignored, so rebuilding the Flutter web bundle with `./scripts/build_web.sh` and checking `python scripts/check_web_bundle.py --require` is mandatory before declaring the release live.

## 6. Issue statuses, abandonment and secrets

- **GitHub Issues are the single source of truth.** Titles are `<LEGACY-ID> — Short title` (e.g. `BUG.188 — Chat answer lost`). Type (`type:bug`, `type:enhancement`, `type:task`, `type:question`), status (`status:planned`, `status:in-progress`, `status:blocked`, `status:hold`, `status:deferred`), `phase:*` and `priority:*` are orthogonal. `hold` is a status, never a type, and requires a hold reason / revival trigger in the issue body.
- **Abandoning work:** close with `gh issue close N --reason "not planned"` (or `"duplicate"`), leaving a comment explaining why. Never delete issues and never park dead items on `status:hold`.
- **Design gate:** requirements touching schema/migrations, a new screen or a cross-cutting flow get `design-required` plus `docs/design/REQ.xxx-<slug>.md` before implementation (`scripts/check_issue_traceability.py` enforces this).
- **Secrets:** `.env` and `certs/` are git-ignored; pre-commit and CI run `check_no_secrets.py`, `check_no_credentials_in_config.py` and `gitleaks`; GitHub Secret Scanning + Push Protection are enabled on this public repo. Never paste raw logs or tokens into issues/PRs. If a secret reaches GitHub, rotate it first, then clean history.

## Notes

- Ollama runs locally through `app/services/ollama_client.py`; agentic runs use the serial `opencode` queue via `enqueue_generation()`.
- Actions secret `CI_TEST_PAT` is exposed to tests as `GITHUB_TEST_PAT`; GitHub reserves the `GITHUB_` prefix for secret names.
- Broker topology, migrations and build roots are documented in the root `AGENTS.md`.

## Generated-app agentic config (REQ.149 / REQ.153)

Every generated build ships its own contract-backed `AGENTS.md`, `.gitignore`,
V2 `opencode.json` permissions and read-only `.opencode/agent/reviewer.md` +
`explorer.md`. When you open a built app in OpenCode, use `@explorer` for
repo discovery and `@reviewer` for an adversarial `git diff` audit before
accepting changes.

With `OPENCODE_WORKSPACE_DIR` set to the repo workspace and a local
(non-attached) OpenCode run, `BUILD_CODE` executes inside an isolated
`git worktree` of the target build repo using those agents and harvests the
changed files back into the preview manifest. Attached runs fall back to
the single-shot JSON path until shared-workspace auth (RM-004) is confirmed;
set `OPENCODE_WORKTREE_ATTACH=1` only after verifying that setup.
