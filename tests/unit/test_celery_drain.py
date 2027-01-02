"""BUG.200: deploy drain must not restart workers with tasks in flight."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "celery_drain", ROOT / "scripts" / "celery_drain.py"
)
drain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(drain)


class _Inspect:
    def __init__(self, responses):
        self._responses = iter(responses)

    def active(self):
        return next(self._responses)

    def reserved(self):
        return {}


def test_pending_tasks_counts_active_and_reserved():
    class _I:
        def active(self):
            return {"ollama@h": [1], "code@h": []}

        def reserved(self):
            return {"default@h": [1, 2]}

    assert drain.pending_tasks(_I()) == 3


def test_drain_waits_until_idle():
    slept = []
    inspector = _Inspect([{"ollama@h": [1]}, {"ollama@h": []}])
    assert drain.drain(inspector, timeout=60, poll=5, sleep=slept.append)
    assert slept == [5]


def test_drain_aborts_on_timeout():
    class _AlwaysBusy:
        def active(self):
            return {"ollama@h": [1]}

        def reserved(self):
            return {}

    slept = []
    now = [0.0]

    def _clock():
        return now[0]

    def _sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    assert not drain.drain(_AlwaysBusy(), timeout=5, poll=5, sleep=_sleep, clock=_clock)
    assert slept == [5]


def test_drain_aborts_when_inspection_fails():
    class _Broken:
        def active(self):
            raise RuntimeError("broker down")

    assert not drain.drain(_Broken(), timeout=5)
