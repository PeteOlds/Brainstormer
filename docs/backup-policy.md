# Backup policy

Accepted 2026-12-01. Governs the site backup and per-instance backups exposed by
`app/routes/backup.py` and the `backup-drill.yml` workflow.

## Schedule and retention

| Backup | Frequency | Retention |
| --- | --- | --- |
| Daily snapshot | Every day | 7 days |
| Monthly snapshot | First day of each month | 12 months |
| Pre-upgrade snapshot | Before every upgrade or migration | Until the following successful restore drill |

Deletion happens only on this published schedule. There is no silent or
automatic pruning beyond it, and any change to retention needs an explicit
decision (D-06).

## Targets

- **RPO** (maximum acceptable data loss): 24 hours.
- **RTO** (maximum acceptable downtime): 1 hour.

## Verification

- A restore drill runs **quarterly** via `.github/workflows/backup-drill.yml`,
  exercising `/api/v1/admin/backup/site/verify` and `.../restore`.
- An upgrade is not complete until the pre-upgrade snapshot has been verified
  and restored in a scratch environment.

## Responsibilities

- Site Administrators trigger and verify backups through Admin → Backup & Restore.
- The on-call operator performs the quarterly drill and records the date and result.
- Anything that changes retention or the RPO/RTO targets is a policy change, not
  a configuration tweak.
