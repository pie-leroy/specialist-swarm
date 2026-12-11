"""Run one Santa conversation: stream events, relay questions, enforce limits, persist artefacts.

Flow per user turn: open the event stream, send the user message, read events
until the session goes idle with `end_turn` (Santa is waiting for the user),
then ask the user and loop. Events are de-duplicated by id in case a new
stream replays history.

Artefacts written to the run folder:
  events.jsonl     every event received
  profile.md       the <profile> block produced by the Profiler
  grinch.md        every critique of the Grinch, in full, one section per round
  propositions.md  Santa's final answer (the message that ends with FIN_DE_RUN)
  result.json      stop reason and counters

The Grinch's replies are printed in full as they arrive (straight from the event
stream, not through Santa), so the user reads his remarks and reasoning unfiltered.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from santa.settings import RunConfig

PROFILE_RE = re.compile(r"<profile>(.*?)</profile>", re.DOTALL)
END_MARKER = "FIN_DE_RUN"
QUESTION_PREFIX = "QUESTION:"
PROFILER_NAME = "Profiler Elf"
GRINCH_NAME = "The Grinch"
QUIT_WORDS = {"", "q", "quit", "exit", "quitter"}


def _text(content: list[Any] | None) -> str:
    return "".join(getattr(b, "text", "") for b in content or [] if getattr(b, "type", None) == "text")


def _quote(who: str, text: str) -> list[str]:
    """Display lines for a full agent message: a header, then the text prefixed with `|` (ASCII only, safe on cp1252 consoles)."""
    return [f"  [{who} -> Santa]", *(f"  | {line}" if line else "  |" for line in text.splitlines())]


def extract_profile(text: str) -> str | None:
    match = PROFILE_RE.search(text)
    return match.group(1).strip() if match else None


@dataclass
class RunState:
    """Pure bookkeeping: counters, limits and extracted artefacts. No I/O."""

    config: RunConfig
    turns: int = 0
    searches: int = 0
    profiler_questions: int = 0
    grinch_rounds: int = 0
    grinch_notes: list[str] = field(default_factory=list)
    profile: str | None = None
    propositions: str | None = None
    stop_reason: str | None = None
    seen: set[str] = field(default_factory=set)

    @property
    def finished(self) -> bool:
        return self.propositions is not None

    def limit_hit(self) -> str | None:
        limits = self.config.limits
        if self.turns > limits.max_total_turns:
            return f"max_total_turns ({limits.max_total_turns}) exceeded"
        if self.searches > limits.max_trend_searches:
            return f"max_trend_searches ({limits.max_trend_searches}) exceeded"
        if self.profiler_questions > limits.max_profiler_questions:
            return f"max_profiler_questions ({limits.max_profiler_questions}) exceeded"
        if self.grinch_rounds > limits.max_grinch_rounds:
            return f"max_grinch_rounds ({limits.max_grinch_rounds}) exceeded"
        return None

    def handle(self, event: Any) -> list[str]:
        """Update state from one event. Returns lines to display to the user."""
        event_id = getattr(event, "id", None)
        if event_id is not None:
            if event_id in self.seen:
                return []
            self.seen.add(event_id)

        etype = event.type
        shown: list[str] = []
        if etype == "agent.message":
            self.turns += 1
            text = _text(event.content)
            if text:
                shown.append(text)
            self._scan_final_text(text)
        elif etype == "agent.tool_use":
            self.turns += 1
            if "search" in event.name.lower():
                self.searches += 1
            shown.append(f"  [outil: {event.name}]")
        elif etype == "agent.thread_message_sent":
            self.turns += 1
            shown.append(f"  [Santa -> {event.to_agent_name or '?'}]")
        elif etype == "agent.thread_message_received":
            text = _text(event.content)
            who = event.from_agent_name or "?"
            if who == GRINCH_NAME and text:
                self.grinch_rounds += 1
                self.grinch_notes.append(text)
                shown.extend(_quote(who, text))
            else:
                shown.append(f"  [{who} -> Santa]")
            if who == PROFILER_NAME:
                if QUESTION_PREFIX in text:
                    self.profiler_questions += 1
                profile = extract_profile(text)
                if profile:
                    self.profile = profile
        elif etype == "session.thread_created":
            shown.append(f"  [lutin appelé : {event.agent_name}]")
        return shown

    def _scan_final_text(self, text: str) -> None:
        if self.profile is None:
            profile = extract_profile(text)
            if profile:  # fallback when the Profiler's own reply was not seen
                self.profile = profile
        if END_MARKER in text:
            self.propositions = text.replace(END_MARKER, "").strip()


def _dump(event: Any) -> dict:
    return event.model_dump(mode="json") if hasattr(event, "model_dump") else {"type": event.type}


def _persist(run_dir: Path, state: RunState) -> None:
    if state.profile:
        (run_dir / "profile.md").write_text(state.profile + "\n", encoding="utf-8")
    if state.propositions:
        (run_dir / "propositions.md").write_text(state.propositions + "\n", encoding="utf-8")
    if state.grinch_notes:
        sections = [f"## Tour {i}\n\n{note.strip()}" for i, note in enumerate(state.grinch_notes, 1)]
        body = "# Les remarques du Grinch\n\n" + "\n\n".join(sections) + "\n"
        (run_dir / "grinch.md").write_text(body, encoding="utf-8")
    result = {
        "stop_reason": state.stop_reason,
        "turns": state.turns,
        "searches": state.searches,
        "profiler_questions": state.profiler_questions,
        "grinch_rounds": state.grinch_rounds,
        "finished": state.finished,
    }
    (run_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


def run_session(
    client: Any,
    santa_id: str,
    environment_id: str,
    config: RunConfig,
    run_dir: Path,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
    emit: Callable[[dict], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    kickoff: str = "Bonjour Père Noël !",
) -> RunState:
    """Drive one conversation.

    `emit` receives UI events (see santa.ui_events) and `should_stop` lets a UI
    cancel the run: it is polled for every incoming event and before each turn.
    """
    from santa.ui_events import UiMapper  # local import: ui_events imports this module

    mapper = UiMapper()

    def out(events: list[dict]) -> None:
        if emit:
            for ui_event in events:
                emit(ui_event)

    state = RunState(config=config)
    started = clock()
    waited = 0.0  # time spent waiting for the user: it does not count against session_timeout_s
    last_second = -1

    def worked() -> float:
        """Seconds the agents have been working (user think/typing time excluded)."""
        return clock() - started - waited

    session = client.beta.sessions.create(
        agent=santa_id, environment_id=environment_id, title="Santa's AI Workshop"
    )
    (run_dir / "session_id.txt").write_text(session.id, encoding="utf-8")

    next_message = kickoff
    silent = True  # the kickoff message is not a user utterance
    out(mapper.start())
    log = (run_dir / "events.jsonl").open("a", encoding="utf-8")
    try:
        while state.stop_reason is None:
            if should_stop and should_stop():
                state.stop_reason = "stopped_by_user"
                break
            waiting_for_user = False
            with client.beta.sessions.events.stream(session.id) as stream:
                client.beta.sessions.events.send(
                    session.id,
                    events=[{"type": "user.message", "content": [{"type": "text", "text": next_message}]}],
                )
                out(mapper.user_sent(next_message, silent=silent))
                silent = False
                for event in stream:
                    log.write(json.dumps(_dump(event), ensure_ascii=False, default=str) + "\n")
                    log.flush()
                    for line in state.handle(event):
                        print_fn(line)
                    out(mapper.map(event, state))

                    reason = state.limit_hit()
                    if reason is None and should_stop and should_stop():
                        reason = "stopped_by_user"
                    elapsed = int(worked())
                    if elapsed != last_second:
                        last_second = elapsed
                        out([{"type": "clock", "elapsed": elapsed, "limit": config.limits.session_timeout_s}])
                    if reason is None and worked() > config.limits.session_timeout_s:
                        reason = f"session_timeout_s ({config.limits.session_timeout_s}) exceeded"
                    if reason:
                        state.stop_reason = reason
                        client.beta.sessions.events.send(session.id, events=[{"type": "user.interrupt"}])
                        break

                    if event.type == "session.status_terminated":
                        state.stop_reason = "session_terminated"
                        break
                    if event.type == "session.status_idle":
                        stop_type = getattr(event.stop_reason, "type", None)
                        if state.finished:
                            state.stop_reason = "completed"
                        elif stop_type == "end_turn":
                            waiting_for_user = True
                        else:
                            state.stop_reason = f"idle:{stop_type}"
                        break

            if state.stop_reason is None and waiting_for_user:
                out(mapper.waiting())
                asked_at = clock()
                answer = input_fn("\nVous > ").strip()
                waited += clock() - asked_at
                if answer.lower() in QUIT_WORDS:
                    state.stop_reason = "user_quit"
                else:
                    next_message = answer
            elif state.stop_reason is None:
                state.stop_reason = "stream_ended"
    finally:
        log.close()
        _persist(run_dir, state)
        out(mapper.end(state.stop_reason, state.finished))
    return state
