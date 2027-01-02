"""Wait for Celery workers to finish active/reserved tasks before restart (BUG.200).

Called by scripts/deploy.sh. Exits 0 only when every worker reports no active
or reserved tasks; aborts with a non-zero status on timeout or when worker
inspection fails, so a deploy never kills in-flight runs and leaves them
orphaned as RUNNING.

    python scripts/celery_drain.py [--timeout 600] [--poll 10]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


def pending_tasks(inspect) -> int:
    """Count active + reserved tasks across all Celery workers."""
    active = inspect.active() or {}
    reserved = inspect.reserved() or {}
    return sum(len(v) for v in active.values()) + sum(len(v) for v in reserved.values())


def drain(
    inspect, timeout: float, poll: float = 10.0, sleep=time.sleep, clock=time.monotonic
) -> bool:
    """Return True when all workers are idle within ``timeout`` seconds."""
    deadline = clock() + timeout
    while True:
        try:
            pending = pending_tasks(inspect)
        except Exception as exc:  # noqa: BLE001 - broker/worker unreachable
            print(f"ERROR: could not inspect Celery workers: {exc}", file=sys.stderr)
            return False
        if pending == 0:
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            print(
                f"ERROR: {pending} active/reserved Celery task(s) still pending "
                f"after {timeout:.0f}s; aborting deploy to avoid orphaned runs.",
                file=sys.stderr,
            )
            return False
        print(f"Waiting for {pending} active/reserved Celery task(s) to finish...")
        sleep(min(poll, remaining))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--poll", type=float, default=10.0)
    args = parser.parse_args(argv)
    if args.timeout < 0 or args.poll <= 0:
        parser.error("--timeout must be >= 0 and --poll must be > 0")

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.tasks import celery

    return 0 if drain(celery.control.inspect(), args.timeout, args.poll) else 1


if __name__ == "__main__":
    sys.exit(main())
