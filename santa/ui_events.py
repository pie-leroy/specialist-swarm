"""Translate raw Managed Agents events into the small UI event vocabulary.

The web UI never sees raw API events. It receives dicts with a `type`:

  user_message   {text}
  speak          {agent, text}             Santa talks to the user
  delegate       {to}                      Santa hands over to a helper
  reply          {agent, text}             a helper answers Santa
  tool           {agent, name, count}      a tool call (web search...)
  thread         {agent}                   a helper joined the conversation
  active         {agent|None, activity}    who is busy and doing what
  progress       {step}                    1 accueil, 2 profil, 3 recherche, 4 idées
  profile        {markdown}
  final          {markdown}
  stats          {turns, searches, questions}
  waiting        {}                        Santa waits for the user
  end            {reason, finished}
  error          {message}
"""

from __future__ import annotations

from typing import Any

from santa.session import END_MARKER, PROFILE_RE, PROFILER_NAME, QUESTION_PREFIX, RunState, _text

TREND_NAME = "Trend Hunter"
AGENT_KEYS = {PROFILER_NAME: "profiler", TREND_NAME: "trend"}

STEP_WELCOME, STEP_PROFILE, STEP_SEARCH, STEP_IDEAS = 1, 2, 3, 4


class UiMapper:
    """Stateful translator: remembers who is active and which step the run is at."""

    def __init__(self) -> None:
        self.active: tuple[str | None, str] = (None, "idle")
        self.step = 0
        self._seen: set[str] = set()
        self._tool_counts: dict[str, int] = {}
        self._profile_sent = False
        self._stats: tuple[int, int, int] | None = None

    # -- helpers -----------------------------------------------------------
    def _activate(self, agent: str | None, activity: str) -> list[dict]:
        if (agent, activity) == self.active:
            return []
        self.active = (agent, activity)
        return [{"type": "active", "agent": agent, "activity": activity}]

    def _advance(self, step: int) -> list[dict]:
        if step <= self.step:
            return []
        self.step = step
        return [{"type": "progress", "step": step}]

    # -- entry points used by run_session ----------------------------------
    def start(self) -> list[dict]:
        return self._advance(STEP_WELCOME) + self._activate("santa", "thinking")

    def user_sent(self, text: str, *, silent: bool) -> list[dict]:
        out: list[dict] = [] if silent else [{"type": "user_message", "text": text}]
        return out + self._activate("santa", "thinking")

    def waiting(self) -> list[dict]:
        return self._activate(None, "waiting") + [{"type": "waiting"}]

    def end(self, reason: str | None, finished: bool) -> list[dict]:
        return self._activate(None, "idle") + [{"type": "end", "reason": reason, "finished": finished}]

    def map(self, event: Any, state: RunState) -> list[dict]:
        event_id = getattr(event, "id", None)
        if event_id is not None:
            if event_id in self._seen:
                return []
            self._seen.add(event_id)

        out: list[dict] = []
        etype = event.type

        if etype == "session.thread_created":
            key = AGENT_KEYS.get(event.agent_name)
            if key:
                out.append({"type": "thread", "agent": key})
        elif etype == "agent.thread_message_sent":
            key = AGENT_KEYS.get(event.to_agent_name or "")
            if key:
                step = STEP_PROFILE if key == "profiler" else STEP_SEARCH
                out += self._advance(step)
                out.append({"type": "delegate", "to": key})
                out += self._activate(key, "working")
        elif etype == "agent.thread_message_received":
            key = AGENT_KEYS.get(event.from_agent_name or "")
            if key:
                text = question_text(_text(event.content).strip())
                if text:
                    out.append({"type": "reply", "agent": key, "text": text})
                out += self._activate("santa", "thinking")
        elif etype == "agent.tool_use":
            agent = self.active[0] or "santa"
            count = self._tool_counts[agent] = self._tool_counts.get(agent, 0) + 1
            out.append({"type": "tool", "agent": agent, "name": event.name, "count": count})
            activity = "searching" if "search" in event.name.lower() else "tool"
            out += self._activate(agent, activity)
        elif etype == "agent.message":
            out += self._map_santa_message(_text(event.content), state)

        stats = (state.turns, state.searches, state.profiler_questions)
        if stats != self._stats:
            self._stats = stats
            out.append({"type": "stats", "turns": stats[0], "searches": stats[1], "questions": stats[2]})
        return out

    def _map_santa_message(self, text: str, state: RunState) -> list[dict]:
        out: list[dict] = []
        profile = PROFILE_RE.search(text)
        if profile and not self._profile_sent:
            self._profile_sent = True
            out.append({"type": "profile", "markdown": profile.group(1).strip()})
        visible = PROFILE_RE.sub("", text).strip()

        if END_MARKER in text:
            out += self._advance(STEP_IDEAS)
            out.append({"type": "final", "markdown": visible.replace(END_MARKER, "").strip()})
        elif visible:
            out.append({"type": "speak", "agent": "santa", "text": visible})
        out += self._activate("santa", "speaking")
        return out


def question_text(text: str) -> str:
    """Profiler replies carry a `QUESTION:` prefix that the UI does not need to show."""
    return text.split(QUESTION_PREFIX, 1)[1].strip() if QUESTION_PREFIX in text else text
