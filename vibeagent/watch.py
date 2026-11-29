"""Automatic maintenance: watch a repository and refresh its map when the code changes.

A Watcher polls instead of using operating-system file events, so it needs nothing beyond the
standard library. Each poll takes a cheap snapshot (the name, size and modification time of every
mapped source file, plus the git HEAD). When the snapshot changes and then stays the same for a
short settle time, it runs the same incremental update as `vibe update`. It can also run on a
timer whether or not anything was seen to change.

`vibe watch` runs watchers in the foreground; `vibe web` runs them in the background for
repositories where auto-maintenance is switched on.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from . import history, layer, scan

LOCK = threading.Lock()  # one map build at a time, shared with the web interface
HISTORY = 50


class Watcher:
    def __init__(self, repo, interval: float = 5.0, settle: float = 2.0, every: float = 0.0, say=None):
        """`interval`: seconds between polls. `settle`: seconds a change must stay unchanged before
        maintenance runs, so a file is not read half-saved. `every`: also run this often, in
        seconds, even if no change was seen (0 turns that off)."""
        self.repo = Path(repo).resolve()
        self.interval, self.settle, self.every = interval, settle, every
        self.say = say or (lambda line: None)
        self.runs: list[dict] = []          # most recent last
        self._seen = None
        self._dirty_since: float | None = None
        self._last_run = 0.0

    def snapshot(self) -> tuple:
        files = []
        for rel in scan.list_sources(self.repo, layer._exclude(self.repo)):
            try:
                st = (self.repo / rel).stat()
                files.append((rel, st.st_size, st.st_mtime_ns))
            except OSError:
                continue  # deleted between listing and stat; the next poll sees it gone
        return (history.head(self.repo), tuple(files))

    def maintain(self, reason: str) -> dict:
        """Run one incremental update and record what it did."""
        run = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": reason, "ok": True}
        try:
            with LOCK:
                rep = layer.build(self.repo, incremental=True)
                res = layer.check(self.repo)
            run.update(reanalysed=len(rep["reanalysed"]), written=len(rep["written"]),
                       changes=[f"{mod}: {msg}" for mod, msgs in rep["changes"].items() for msg in msgs],
                       new_duplicates=rep["new_duplicates"], drift=len(res["drift"]))
        except SystemExit as e:      # layer's "no map yet" for the CLI
            run.update(ok=False, error=str(e))
        except Exception as e:       # keep watching; one bad run should not end the watcher
            run.update(ok=False, error=f"{type(e).__name__}: {e}")
        self.runs = (self.runs + [run])[-HISTORY:]
        self._last_run = time.monotonic()
        self.say(describe(self.repo, run))
        return run

    def tick(self, now: float | None = None) -> dict | None:
        """One polling step. Returns the run record if maintenance ran."""
        now = time.monotonic() if now is None else now
        snap = self.snapshot()
        if self._seen is None:                       # first look: bring the map up to date once
            self._seen = snap
            return self.maintain("started")
        if snap != self._seen:
            self._seen, self._dirty_since = snap, now
        if self._dirty_since is not None and now - self._dirty_since >= self.settle:
            self._dirty_since = None
            return self.maintain("change detected")
        if self.every and self._dirty_since is None and now - self._last_run >= self.every:
            return self.maintain("scheduled")
        return None

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.tick()
            stop.wait(self.interval)


def describe(repo: Path, run: dict) -> str:
    """One readable log entry for a maintenance run."""
    head = f"[{run['time'][11:]}] {repo.name}: {run['reason']}"
    if not run["ok"]:
        return f"{head}: FAILED: {run['error']}"
    if not run["written"]:
        return f"{head}: map already up to date"
    lines = [f"{head}: {run['reanalysed']} file(s) re-analysed, {run['written']} map file(s) written"
             + (f", {run['drift']} disagreement(s) remain" if run["drift"] else "")]
    lines += [f"    {c}" for c in run["changes"]]
    lines += [f"    NEW DUPLICATE: {d}" for d in run["new_duplicates"]]
    return "\n".join(lines)


def main(repos: list[str], interval: float, every_minutes: float) -> int:
    watchers = []
    for r in repos:
        p = Path(r).resolve()
        if not p.is_dir():
            raise SystemExit(f"not a directory: {p}")
        watchers.append(Watcher(p, interval=interval, every=every_minutes * 60, say=print))
    stop = threading.Event()
    print(f"watching {len(watchers)} repositor{'y' if len(watchers) == 1 else 'ies'}; checking every {interval:g}s"
          + (f", and running every {every_minutes:g} min regardless" if every_minutes else "") + ". Press Ctrl+C to stop.")
    threads = [threading.Thread(target=w.run, args=(stop,), daemon=True) for w in watchers]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nstopped.")
    finally:
        stop.set()
    return 0
