"""Run telemetry for the research pipeline: live progress plus a post-hoc trace.

Built after the 2026-06-12 live run where the owner watched 24 minutes of bare
"still working" heartbeats with no way to see what the run was doing. A research run
is the longest single operation in the org (a measured live run took about 17 minutes),
so it gets first-class observability:

- :class:`ResearchTrace` collects bounded, redacted, timestamped stage events as the
  pipeline works, counts and times every model call through :meth:`ResearchTrace.wrap_llm`,
  and pushes a snapshot to a sink after every event.
- :class:`ProgressStore` is the production sink: it writes the snapshot atomically to
  ``runtime/research/progress-<run_id>.json`` so the progress API, the Telegram
  ``/org progress`` command, and the Control Room can answer "what is it doing right now"
  while the synchronous run is still in flight.
- Every event is also logged to stdout so ``docker logs org-control`` shows live progress.
- :meth:`ResearchTrace.summary` is the post-hoc half: bounded stage timings and counters
  embedded in the report payload and therefore in the action ledger.

Nothing here can change a run's result. The trace observes; a sink failure or logging
failure is swallowed so telemetry can never break the pipeline it watches.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from org_control.audit import redact_text, redact_value
from org_control.config import Settings

# Bounded everywhere: events kept in memory, events written to a snapshot, detail value
# size, and progress files kept on disk. A run can never write unbounded telemetry.
EVENTS_MAX = 200
SNAPSHOT_EVENTS_MAX = 30
DETAIL_VALUE_MAX_CHARS = 200
TOPIC_MAX_CHARS = 300
PROGRESS_FILES_MAX = 20

_LOGGER = logging.getLogger("org_control.research.trace")
if not _LOGGER.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
    _LOGGER.addHandler(_handler)
    _LOGGER.setLevel(logging.INFO)
    _LOGGER.propagate = False


def _bound_detail(value: object) -> object:
    if isinstance(value, str):
        return redact_text(value)[:DETAIL_VALUE_MAX_CHARS]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    return redact_text(str(value))[:DETAIL_VALUE_MAX_CHARS]


class _TracedLLM:
    """Delegate ``complete`` to the real client while timing every call.

    The research pipeline only ever calls ``llm.complete(...)``, so this thin proxy is
    a complete stand-in. A run is 40 to 60 model calls on the local workhorse; knowing
    how many ran and how long they took answers "where did the minutes go".
    """

    def __init__(self, llm, trace: "ResearchTrace"):
        self._llm = llm
        self._trace = trace

    def complete(self, **kwargs):
        started = self._trace._clock()
        try:
            return self._llm.complete(**kwargs)
        finally:
            self._trace.record_model_call(self._trace._clock() - started)


class ResearchTrace:
    """Collect stage events and counters for one research run.

    ``sink`` receives the full redacted snapshot dict after every event; production
    passes :meth:`ProgressStore.write`. ``clock`` is injectable for tests and returns
    monotonic seconds.
    """

    def __init__(
        self,
        run_id: str,
        *,
        topic: str = "",
        sink: Callable[[dict], None] | None = None,
        clock: Callable[[], float] | None = None,
        now: Callable[[], datetime] | None = None,
    ):
        self.run_id = redact_text(str(run_id))[:64]
        self.topic = redact_text(" ".join(str(topic).split()))[:TOPIC_MAX_CHARS]
        self._sink = sink
        self._clock = clock or time.monotonic
        self._now = now or (lambda: datetime.now(UTC))
        self._started = self._clock()
        self.started_at = self._now().isoformat()
        self.status = "running"
        self.events: list[dict] = []
        self.counters: dict[str, float] = {}
        self.stage_seconds: dict[str, float] = {}
        self._last_event_at = self._started
        self._last_stage = ""

    def add(self, counter: str, amount: float = 1.0) -> None:
        self.counters[counter] = round(self.counters.get(counter, 0.0) + amount, 3)

    def record_model_call(self, seconds: float) -> None:
        self.add("model_calls", 1)
        self.add("model_seconds", max(0.0, seconds))

    def wrap_llm(self, llm):
        return _TracedLLM(llm, self) if llm is not None else None

    def emit(self, stage: str, **detail: object) -> None:
        """Record one stage event, attribute elapsed time, and push a snapshot."""

        now_s = self._clock()
        elapsed = now_s - self._started
        # Wall time between events belongs to the stage that was running until now.
        if self._last_stage:
            gap = max(0.0, now_s - self._last_event_at)
            self.stage_seconds[self._last_stage] = round(
                self.stage_seconds.get(self._last_stage, 0.0) + gap, 3
            )
        self._last_event_at = now_s
        self._last_stage = stage
        event = {
            "stage": str(stage)[:64],
            "at": self._now().isoformat(),
            "elapsed_seconds": round(max(0.0, elapsed), 3),
            "detail": {str(key)[:48]: _bound_detail(value) for key, value in detail.items()},
        }
        self.events.append(event)
        if len(self.events) > EVENTS_MAX:
            del self.events[: len(self.events) - EVENTS_MAX]
        try:
            _LOGGER.info(
                "research_progress run=%s stage=%s elapsed=%.0fs %s",
                self.run_id,
                event["stage"],
                event["elapsed_seconds"],
                json.dumps(event["detail"], ensure_ascii=True, sort_keys=True),
            )
        except Exception:
            pass
        self._push()

    def finish(self, status: str = "completed", **detail: object) -> None:
        self.status = status
        self.emit("run_" + status, **detail)

    def fail(self, reason: str) -> None:
        self.finish("failed", reason=reason)

    def snapshot(self) -> dict:
        """The live-progress view: current stage, counters, and the recent event tail."""

        last = self.events[-1] if self.events else {}
        return {
            "run_id": self.run_id,
            "topic": self.topic,
            "status": self.status,
            "stage": last.get("stage", "starting"),
            "detail": last.get("detail", {}),
            "started_at": self.started_at,
            "updated_at": last.get("at", self.started_at),
            "elapsed_seconds": last.get("elapsed_seconds", 0.0),
            "counters": dict(self.counters),
            "events": self.events[-SNAPSHOT_EVENTS_MAX:],
        }

    def summary(self) -> dict:
        """The post-hoc view embedded in the report payload and the action ledger."""

        return {
            "run_id": self.run_id,
            "status": self.status,
            "total_seconds": round(max(0.0, self._clock() - self._started), 3),
            "counters": dict(self.counters),
            "stage_seconds": dict(self.stage_seconds),
            "events_recorded": len(self.events),
        }

    def _push(self) -> None:
        if self._sink is None:
            return
        try:
            self._sink(self.snapshot())
        except Exception:
            # Telemetry must never break the run it observes.
            pass


class ProgressStore:
    """Atomic, bounded, redacted progress snapshots under ``runtime/research``.

    One JSON file per run. Files are pruned oldest-first past ``PROGRESS_FILES_MAX`` so
    the directory stays bounded forever. Reads are defensive: a torn or hand-edited file
    is reported as absent, never raised.
    """

    def __init__(self, settings: Settings):
        self.progress_dir = settings.research_progress_dir

    def _path_for(self, run_id: str) -> Path:
        safe = "".join(ch for ch in str(run_id) if ch.isalnum() or ch in "-_")[:64]
        return self.progress_dir / f"progress-{safe or 'unknown'}.json"

    def write(self, snapshot: dict) -> None:
        self.progress_dir.mkdir(parents=True, exist_ok=True)
        safe = redact_value(dict(snapshot))
        path = self._path_for(str(snapshot.get("run_id", "")))
        handle = tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.progress_dir, delete=False, suffix=".tmp"
        )
        try:
            with handle:
                json.dump(safe, handle, ensure_ascii=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(handle.name, path)
        except Exception:
            Path(handle.name).unlink(missing_ok=True)
            raise
        self._prune()

    def _prune(self) -> None:
        files = sorted(
            self.progress_dir.glob("progress-*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for stale in files[PROGRESS_FILES_MAX:]:
            stale.unlink(missing_ok=True)

    def read(self, run_id: str) -> dict | None:
        path = self._path_for(run_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def latest(self) -> dict | None:
        if not self.progress_dir.exists():
            return None
        files = sorted(
            self.progress_dir.glob("progress-*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                return data
        return None
