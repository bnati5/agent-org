from __future__ import annotations

import threading
import time

from org_control.graph.pool import run_parallel


def test_run_parallel_preserves_input_order():
    thunks = [(lambda value=value: value * 2) for value in range(5)]
    assert run_parallel(thunks, max_workers=3) == [0, 2, 4, 6, 8]


def test_run_parallel_is_bounded_and_concurrent():
    lock = threading.Lock()
    state = {"active": 0, "max_observed": 0}

    def make(index: int):
        def _run() -> int:
            with lock:
                state["active"] += 1
                state["max_observed"] = max(state["max_observed"], state["active"])
            time.sleep(0.05)
            with lock:
                state["active"] -= 1
            return index

        return _run

    results = run_parallel([make(index) for index in range(6)], max_workers=3)

    assert results == list(range(6))
    assert state["max_observed"] >= 2  # genuinely ran in parallel
    assert state["max_observed"] <= 3  # never exceeded the bound


def test_run_parallel_handles_empty_input():
    assert run_parallel([], max_workers=4) == []
