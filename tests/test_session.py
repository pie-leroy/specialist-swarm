import dataclasses
import json
from contextlib import contextmanager
from types import SimpleNamespace as NS

import pytest

from santa import session, settings


def text(t):
    return [NS(type="text", text=t)]


def msg(i, t):
    return NS(type="agent.message", id=i, content=text(t))


def idle(i, reason="end_turn"):
    return NS(type="session.status_idle", id=i, stop_reason=NS(type=reason))


def from_profiler(i, t):
    return NS(type="agent.thread_message_received", id=i, content=text(t), from_agent_name="Profiler Elf")


def from_grinch(i, t):
    return NS(type="agent.thread_message_received", id=i, content=text(t), from_agent_name=session.GRINCH_NAME)


class FakeSessionClient:
    """One scripted list of events per user turn."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.sent = []
        events = NS(stream=self._stream, send=self._send)
        self.beta = NS(
            sessions=NS(create=lambda **kw: NS(id="sesn_1"), events=events),
        )

    @contextmanager
    def _stream(self, session_id):
        yield iter(self.turns.pop(0))

    def _send(self, session_id, events):
        self.sent.extend(events)


@pytest.fixture
def config():
    return settings.load_config()


def run(client, config, tmp_path, answers):
    answers = iter(answers)
    shown = []
    state = session.run_session(
        client, "agent_santa", "env_1", config, tmp_path,
        input_fn=lambda prompt: next(answers), print_fn=shown.append,
    )
    return state, shown


def test_extract_profile():
    assert session.extract_profile("avant <profile>\n# P\n- a\n</profile> après") == "# P\n- a"
    assert session.extract_profile("pas de profil") is None


def test_full_conversation(config, tmp_path):
    profile = "<profile>\n# Profil du destinataire\n- Budget : 80 €\n</profile>"
    client = FakeSessionClient([
        [msg("e1", "Bienvenue ! On commence ?"), idle("e2")],
        [NS(type="agent.thread_message_sent", id="e3", content=[], to_agent_name="Profiler Elf"),
         from_profiler("e4", "QUESTION: Pour qui ?"),
         msg("e5", "Pour qui est ce cadeau ?"), idle("e6")],
        [from_profiler("e7", profile),
         NS(type="agent.tool_use", id="e8", name="web_search", input={}),
         msg("e9", "Voici 3 idées...\nFIN_DE_RUN"), idle("e10")],
    ])
    state, shown = run(client, config, tmp_path, ["oui", "ma mère, 60 ans, cuisine"])

    assert state.stop_reason == "completed" and state.finished
    assert state.profile == "# Profil du destinataire\n- Budget : 80 €"
    assert (tmp_path / "profile.md").read_text(encoding="utf-8").startswith("# Profil")
    assert "FIN_DE_RUN" not in (tmp_path / "propositions.md").read_text(encoding="utf-8")
    assert state.searches == 1 and state.profiler_questions == 1
    # user answers were relayed in order after the kickoff message
    texts = [e["content"][0]["text"] for e in client.sent]
    assert texts == ["Bonjour Père Noël !", "oui", "ma mère, 60 ans, cuisine"]
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(events) == 10  # one line per scripted event (type-only fallback: no model_dump)
    assert json.loads((tmp_path / "result.json").read_text())["finished"] is True
    assert any("Bienvenue" in s for s in shown)


def test_grinch_name_matches_agent_display_name():
    from santa import agents
    assert session.GRINCH_NAME == agents.DISPLAY_NAMES["grinch"]


def test_grinch_messages_are_shown_in_full_and_saved(config, tmp_path):
    monologue = "## Les grognements du Grinch\nUn air fryer ? Max, passe-moi l'aspirine.\n\n## Verdicts"
    client = FakeSessionClient([[
        from_grinch("g1", monologue),
        from_grinch("g2", "Deuxième passage : ça passe, à regret."),
        msg("e9", "Voici 3 idées...\nFIN_DE_RUN"), idle("e10"),
    ]])
    two_rounds = dataclasses.replace(config, limits=dataclasses.replace(config.limits, max_grinch_rounds=2))
    state, shown = run(client, two_rounds, tmp_path, [])

    assert state.grinch_rounds == 2 and state.stop_reason == "completed"
    assert "  | Un air fryer ? Max, passe-moi l'aspirine." in shown
    assert "  |" in shown  # blank line of the monologue is kept
    assert "  [The Grinch -> Santa]" in shown
    saved = (tmp_path / "grinch.md").read_text(encoding="utf-8")
    assert "## Tour 1" in saved and "Max, passe-moi l'aspirine." in saved and "## Tour 2" in saved
    assert json.loads((tmp_path / "result.json").read_text())["grinch_rounds"] == 2


def test_no_grinch_file_when_he_was_never_called(config, tmp_path):
    client = FakeSessionClient([[msg("e1", "On commence ?"), idle("e2")]])
    run(client, config, tmp_path, ["q"])
    assert not (tmp_path / "grinch.md").exists()


def test_grinch_round_limit_interrupts(config, tmp_path):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, max_grinch_rounds=1))
    client = FakeSessionClient([[from_grinch("g1", "un"), from_grinch("g2", "deux"), msg("e3", "jamais lu")]])
    state, _ = run(client, cfg, tmp_path, [])
    assert state.stop_reason.startswith("max_grinch_rounds")
    assert {"type": "user.interrupt"} in client.sent


def test_user_can_quit(config, tmp_path):
    client = FakeSessionClient([[msg("e1", "On commence ?"), idle("e2")]])
    state, _ = run(client, config, tmp_path, ["q"])
    assert state.stop_reason == "user_quit" and not state.finished
    assert not (tmp_path / "propositions.md").exists()


def test_profiler_question_limit_interrupts(config, tmp_path):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, max_profiler_questions=1))
    client = FakeSessionClient([[
        from_profiler("e1", "QUESTION: un ?"),
        from_profiler("e2", "QUESTION: deux ?"),
        msg("e3", "jamais lu"),
    ]])
    state, _ = run(client, cfg, tmp_path, [])
    assert state.stop_reason.startswith("max_profiler_questions")
    assert {"type": "user.interrupt"} in client.sent


def test_total_turn_limit_interrupts(config, tmp_path):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, max_total_turns=2))
    client = FakeSessionClient([[msg("a", "1"), msg("b", "2"), msg("c", "3"), msg("d", "4")]])
    state, _ = run(client, cfg, tmp_path, [])
    assert state.stop_reason.startswith("max_total_turns")
    assert state.turns == 3  # stopped at the first event over the limit


def test_search_limit_interrupts(config, tmp_path):
    cfg = dataclasses.replace(
        config, limits=dataclasses.replace(config.limits, max_trend_searches=1, max_total_turns=99)
    )
    searches = [NS(type="agent.tool_use", id=f"s{i}", name="web_search", input={}) for i in range(3)]
    client = FakeSessionClient([searches])
    state, _ = run(client, cfg, tmp_path, [])
    assert state.stop_reason.startswith("max_trend_searches") and state.searches == 2


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class SlowEvents(list):
    """Iterating advances the fake clock, as if each event took `step` seconds to arrive."""

    def __init__(self, items, clock, step):
        super().__init__(items)
        self.clock, self.step = clock, step

    def __iter__(self):
        for item in super().__iter__():
            self.clock.t += self.step
            yield item


def test_timeout_interrupts(config, tmp_path):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, session_timeout_s=90))
    clock = FakeClock()
    client = FakeSessionClient([SlowEvents([msg("a", "1"), msg("b", "2"), msg("c", "3")], clock, 50)])
    state = session.run_session(
        client, "agent_santa", "env_1", cfg, tmp_path,
        input_fn=lambda p: "", print_fn=lambda s: None, clock=clock,
    )
    assert state.stop_reason.startswith("session_timeout_s")
    assert state.turns == 2  # 50 s, then 100 s > 90 s: stopped at the second event


def test_time_spent_waiting_for_the_user_is_not_counted(config, tmp_path):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, session_timeout_s=90))
    clock = FakeClock()
    client = FakeSessionClient([
        SlowEvents([msg("a", "Bonjour"), idle("b")], clock, 10),
        SlowEvents([msg("c", "Voici\nFIN_DE_RUN"), idle("d")], clock, 10),
    ])

    def slow_user(_prompt):
        clock.t += 3600  # the user thinks for an hour
        return "oui"

    state = session.run_session(
        client, "agent_santa", "env_1", cfg, tmp_path,
        input_fn=slow_user, print_fn=lambda s: None, clock=clock,
    )
    assert state.stop_reason == "completed"


def test_clock_events_report_agent_time(config, tmp_path):
    clock = FakeClock()
    client = FakeSessionClient([SlowEvents([msg("a", "1"), msg("b", "FIN_DE_RUN"), idle("c")], clock, 5)])
    emitted = []
    session.run_session(
        client, "agent_santa", "env_1", config, tmp_path,
        input_fn=lambda p: "", print_fn=lambda s: None, clock=clock, emit=emitted.append,
    )
    ticks = [e for e in emitted if e["type"] == "clock"]
    assert [t["elapsed"] for t in ticks] == [5, 10, 15]
    assert ticks[0]["limit"] == config.limits.session_timeout_s


def test_duplicate_events_are_ignored(config):
    state = session.RunState(config=config)
    state.handle(msg("same", "hello"))
    assert state.handle(msg("same", "hello")) == []
    assert state.turns == 1


def test_non_end_turn_idle_stops(config, tmp_path):
    client = FakeSessionClient([[idle("e1", reason="retries_exhausted")]])
    state, _ = run(client, config, tmp_path, [])
    assert state.stop_reason == "idle:retries_exhausted"
