from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar


T = TypeVar("T")


def run_parallel(thunks: Iterable[Callable[[], T]], *, max_workers: int) -> list[T]:
    """Run zero-argument callables concurrently in a bounded thread pool.

    Results preserve input order. The pool size is bounded by ``max_workers`` so a
    single department cannot fan out without limit. Each thunk is expected to be
    self-contained and capture its own errors; exceptions propagate to the caller
    so a buggy stage fails loudly rather than silently dropping work.

    The supervisor remains the only orchestrator: thunks submit results back, they
    never call one another, so the worker-to-worker block is preserved.
    """
    items = list(thunks)
    if not items:
        return []
    workers = max(1, min(max_workers, len(items)))
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(lambda thunk: thunk(), items))
