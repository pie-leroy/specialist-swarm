"""Run one conversation in a background thread and expose it to the web layer.

The manager keeps the list of UI events of the current run (so a page reload
replays them), a queue for user answers, and a stop flag.
"""

from __future__ import annotations

import queue
import re
import threading
from collections import OrderedDict
from typing import Any, Callable, Iterator

# start_fn(emit, input_fn, should_stop, lang) runs a whole conversation and returns when it is over.
StartFn = Callable[[Callable[[dict], None], Callable[[str], str], Callable[[], bool], str], None]

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

KEEPALIVE_S = 15.0


class RunManager:
    def __init__(self, start_fn: StartFn) -> None:
        self._start_fn = start_fn
        self._cond = threading.Condition()
        self._events: list[dict] = []
        self._answers: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._generation = 0

    # -- state ---------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        with self._cond:
            return {"running": self.running, "events": len(self._events), "run": self._generation}

    # -- commands ------------------------------------------------------------
    def start(self, lang: str = "fr") -> bool:
        """Start a new run. Returns False if one is already running."""
        with self._cond:
            if self.running:
                return False
            self._generation += 1
            self._events = []
            self._answers = queue.Queue()
            self._stop = threading.Event()
            stop, answers, generation = self._stop, self._answers, self._generation
            self._thread = threading.Thread(
                target=self._run, args=(stop, answers, generation, lang), name="santa-run", daemon=True
            )
            self._thread.start()
            return True

    def answer(self, text: str) -> bool:
        if not self.running:
            return False
        self._answers.put(text)
        return True

    def stop(self) -> bool:
        if not self.running:
            return False
        self._stop.set()
        self._answers.put("")  # wakes up a blocked input_fn
        return True

    # -- worker ----------------------------------------------------------------
    def _emit(self, generation: int, event: dict) -> None:
        with self._cond:
            if generation != self._generation:
                return
            self._events.append(event)
            self._cond.notify_all()

    def _run(self, stop: threading.Event, answers: "queue.Queue[str]", generation: int, lang: str) -> None:
        def emit(event: dict) -> None:
            self._emit(generation, event)

        def input_fn(_prompt: str = "") -> str:
            while not stop.is_set():
                try:
                    return answers.get(timeout=0.2)
                except queue.Empty:
                    continue
            return ""

        try:
            self._start_fn(emit, input_fn, stop.is_set, lang)
        except Exception as exc:  # surfaced to the UI instead of dying silently
            emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
            emit({"type": "end", "reason": "error", "finished": False})

    # -- consumers -------------------------------------------------------------
    def stream(self, after: int = 0) -> Iterator[tuple[int, dict] | None]:
        """Yield (index, event) as they arrive, None as keepalive; stops after an `end` event.

        Ends immediately when a newer run replaced the one being read.
        """
        with self._cond:
            generation = self._generation
        cursor = max(after, 0)
        while True:
            with self._cond:
                if generation != self._generation:
                    return
                if cursor >= len(self._events):
                    self._cond.wait(timeout=KEEPALIVE_S)
                events = self._events[cursor:]
                alive = self.running
            if not events:
                if not alive and generation == self._generation:
                    with self._cond:
                        if cursor >= len(self._events):
                            return  # worker is gone and everything was delivered
                yield None  # keepalive
                continue
            for event in events:
                yield cursor, event
                cursor += 1
                if event["type"] == "end":
                    return


class RunRegistry:
    """One RunManager per browser session, so two visitors never share a conversation.

    The id comes from the page (random, kept in sessionStorage). Idle managers are
    evicted oldest-first once `max_sessions` is exceeded; running ones are kept.
    """

    def __init__(self, start_fn: StartFn, max_sessions: int = 50, max_running: int = 3) -> None:
        self._start_fn = start_fn
        self._max_sessions = max_sessions
        self.max_running = max_running
        self._lock = threading.Lock()
        self._managers: "OrderedDict[str, RunManager]" = OrderedDict()

    def get(self, sid: str) -> RunManager:
        with self._lock:
            manager = self._managers.get(sid)
            if manager is None:
                manager = self._managers[sid] = RunManager(self._start_fn)
                for old_sid in list(self._managers):
                    if len(self._managers) <= self._max_sessions:
                        break
                    if old_sid != sid and not self._managers[old_sid].running:
                        del self._managers[old_sid]
            self._managers.move_to_end(sid)
            return manager

    def running_count(self) -> int:
        with self._lock:
            return sum(1 for m in self._managers.values() if m.running)
