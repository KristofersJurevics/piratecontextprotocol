"""Bounded HTTP counters. No request strings, capabilities or workspace data."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from threading import Lock

INTERVAL = 5
MINUTES = 24 * 60


def report_path(db: Path) -> Path:
    return db.with_name(db.name + ".metrics.json")


def read_report(path: Path) -> dict | None:
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(file)
            data["seen"] = os.fstat(file.fileno()).st_mtime
        if type(data["running"]) is not bool or not isinstance(data["started"], (float, int)):
            return None
        data["minutes"] = {
            int(m): counts
            for m, counts in data["minutes"].items()
            if isinstance(counts, list)
            and len(counts) == 3
            and all(type(n) is int and n >= 0 for n in counts)
        }
        return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


class Traffic:
    """One listener, one minute bucket per UTC minute. Only the standalone server publishes."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.started = clock()
        self._minutes: dict[int, list[int]] = {}
        self._lock = Lock()
        self._changed = False

    def record(self, status: int, reader: bool) -> None:
        minute = int(self.clock() // 60)
        with self._lock:
            if minute not in self._minutes:
                self._prune(minute)
            values = self._minutes.setdefault(minute, [0, 0, 0])
            values[0] += 1
            values[1] += int(status >= 400)
            values[2] += int(reader)
            self._changed = True

    def _prune(self, minute: int):
        self._minutes = {m: v for m, v in self._minutes.items() if minute - MINUTES < m <= minute}

    def snapshot(self) -> dict:
        with self._lock:
            now = self.clock()
            self._prune(int(now // 60))
            return {
                "started": self.started,
                "seen": now,
                "running": True,
                "minutes": {m: counts.copy() for m, counts in self._minutes.items()},
            }

    async def publish(self, path: Path, stop: asyncio.Event) -> None:
        """Share a small atomic snapshot with the cockpit, off the HTTP execution path."""
        previous = await asyncio.to_thread(read_report, path)
        if previous:
            with self._lock:
                for minute, counts in previous["minutes"].items():
                    current = self._minutes.get(minute, [0, 0, 0])
                    self._minutes[minute] = [a + b for a, b in zip(counts, current)]
                self._prune(int(self.started // 60))
        force = True
        warned = False
        while True:
            running = not stop.is_set()
            try:
                await asyncio.to_thread(self._write, path, running, force)
                force = False
            except OSError:
                force = True
                if not warned:
                    logging.getLogger(__name__).warning("Could not publish local PCP traffic statistics")
                    warned = True
            if not running:
                return
            try:
                await asyncio.wait_for(stop.wait(), INTERVAL)
            except TimeoutError:
                pass

    def _write(self, path: Path, running: bool, force: bool) -> None:
        with self._lock:
            dirty = self._changed
            self._changed = False
        if not (dirty or force or not running):
            os.utime(path)
            return
        data = self.snapshot()
        data["running"] = running
        temp = path.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        temp.replace(path)


def aggregate(snapshot: dict, now: float) -> dict:
    """Rolling windows including the current, partially filled minute."""
    minute = int(now // 60)
    values = [snapshot["minutes"].get(m, [0, 0, 0]) for m in range(minute - MINUTES + 1, minute + 1)]

    def window(count: int, size: int):
        selected = values[-count:]
        buckets = [sum(v[0] for v in selected[i : i + size]) for i in range(0, count, size)]
        return {
            "buckets": buckets,
            "requests": sum(buckets),
            "errors": sum(v[1] for v in selected),
            "readers": sum(v[2] for v in selected),
        }

    return {"day": window(MINUTES, 60), "hour": window(60, 2), "end": (minute + 1) * 60}
