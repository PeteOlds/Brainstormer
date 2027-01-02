Closes #<issue number>  <!-- or `Refs #N` for docs-only PRs -->

## What changed

<!-- One or two sentences. Name the feature or fix, not the file list. -->

## Scope

- [ ] One slice only; diff is under ~400–500 lines
- [ ] No unrelated refactors, renames or formatting churn
- [ ] Files touched are listed in the read-only plan

## Verification

- [ ] `pytest` (full suite, coverage gate met)
- [ ] `python scripts/check_no_external_calls.py`
- [ ] `python scripts/check_no_credentials_in_config.py`
- [ ] `python scripts/check_no_secrets.py`
- [ ] `python scripts/check_api_contract.py` (when API payloads changed)

## Release bookkeeping

- [ ] `VERSION` bumped (patch / minor / major) and `flutter/lib/core/theme/tokens.dart` in sync
- [ ] `docs/ReleaseNotes.md` updated with the version and date
- [ ] `python scripts/generate_roadmap.py --check` passes (roadmap regenerated from open issues)

Merge with squash once `guardrails`, `drill` and `fast-checks` are green; `Closes #N` closes the issue automatically.
