"""Translate raw Managed Agents events into the small UI event vocabulary.

The web UI never sees raw API events. It receives dicts with a `type`:

  user_message   {text}
  speak          {agent, text}             Santa talks to the user
  delegate       {to, again, round?}       Santa hands over to a helper (again: not the first time)
  reply          {agent, text}             a helper answers Santa (the Grinch's text is shown in full)
  verdict        {round, items}            the Grinch's per-candidate verdicts
  tool           {agent, name, count}      a tool call (web search...)
  thread         {agent}                   a helper joined the conversation
  active         {agent|None, activity}    who is busy and doing what
  progress       {step}                    1 accueil, 2 profil, 3 recherche, 4 critique, 5 idées
  profile        {markdown}
  final          {markdown}
  stats          {turns, searches, questions, rounds}
  clock          {elapsed, limit}          seconds of agent work vs session_timeout_s
  waiting        {}                        Santa waits for the user
  end            {reason, finished}
  error          {message}
"""

from __future__ import annotations

import re
from typing import Any

from santa.session import END_MARKER, GRINCH_NAME, PROFILE_RE, PROFILER_NAME, QUESTION_PREFIX, RunState, _text

TREND_NAME = "Trend Hunter"
AGENT_KEYS = {PROFILER_NAME: "profiler", TREND_NAME: "trend", GRINCH_NAME: "grinch"}
VERDICT_RE = re.compile(r"<grinch_verdict>(.*?)</grinch_verdict>", re.DOTALL)

STEP_WELCOME, STEP_PROFILE, STEP_SEARCH, STEP_CRITIC, STEP_IDEAS = 1, 2, 3, 4, 5


class UiMapper:
    """Stateful translator: remembers who is active and which step the run is at."""

    def __init__(self) -> None:
        self.active: tuple[str | None, str] = (None, "idle")
        self.step = 0
        self._seen: set[str] = set()
        self._tool_counts: dict[str, int] = {}
        self._profile_sent = False
        self._stats: tuple[int, int, int, int] | None = None
        self._delegations: dict[str, int] = {}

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
                step = {"profiler": STEP_PROFILE, "trend": STEP_SEARCH, "grinch": STEP_CRITIC}[key]
                out += self._advance(step)
                count = self._delegations[key] = self._delegations.get(key, 0) + 1
                delegate = {"type": "delegate", "to": key, "again": count > 1}
                if key == "grinch":
                    delegate["round"] = count
                out.append(delegate)
                out += self._activate(key, "working")
        elif etype == "agent.thread_message_received":
            key = AGENT_KEYS.get(event.from_agent_name or "")
            if key:
                text = question_text(_text(event.content).strip())
                if key == "grinch":
                    out += self._map_grinch(text)
                elif text:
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

        stats = (state.turns, state.searches, state.profiler_questions, state.grinch_rounds)
        if stats != self._stats:
            self._stats = stats
            out.append(
                {"type": "stats", "turns": stats[0], "searches": stats[1], "questions": stats[2], "rounds": stats[3]}
            )
        return out

    def _map_grinch(self, text: str) -> list[dict]:
        """The Grinch's remarks are shown whole; his machine-readable verdict block becomes its own event."""
        out: list[dict] = []
        match = VERDICT_RE.search(text)
        round_no = self._delegations.get("grinch", 1)
        remarks = VERDICT_RE.sub("", text).strip()
        if remarks:
            out.append({"type": "reply", "agent": "grinch", "text": remarks})
        if match:
            items = parse_verdicts(match.group(1))
            if items:
                out.append({"type": "verdict", "round": round_no, "items": items})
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


def parse_verdicts(block: str) -> list[dict[str, str]]:
    """Parse `1. Name | ACCEPTÉ | défaut(s) : ... | motif | pour le sauver : ...` lines, leniently."""
    items = []
    for line in block.strip().splitlines():
        parts = [p.strip() for p in re.sub(r"^\s*\d+[.)]\s*", "", line).split("|")]
        if len(parts) < 2:
            continue
        verdict = parts[1].upper()
        rejected = "REJET" in verdict or "REJECT" in verdict
        accepted = "ACCEPT" in verdict and not rejected
        if not accepted and not rejected:
            continue
        items.append({
            "name": parts[0],
            "accepted": accepted,
            "defects": _unlabel(parts[2]) if len(parts) > 2 else "",
            "reason": parts[3] if len(parts) > 3 else "",
            "save": _unlabel(parts[4]) if len(parts) > 4 else "",
        })
    return items


def _unlabel(value: str) -> str:
    """Drop a leading `défaut(s) :` or `pour le sauver :` label, and the placeholder `aucun`."""
    cleaned = re.sub(r"^(d[ée]fauts?(\(s\))?|flaws?|pour le sauver|to save it)\s*:\s*", "", value.strip(), flags=re.IGNORECASE)
    return "" if cleaned.lower() in {"aucun", "aucune", "rien", "none", "nothing", "-"} else cleaned
