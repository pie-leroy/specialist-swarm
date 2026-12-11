from types import SimpleNamespace as NS

import pytest

from santa import settings
from santa.session import RunState
from santa.ui_events import UiMapper


@pytest.fixture
def setup():
    state = RunState(config=settings.load_config())
    return state, UiMapper()


def feed(state, mapper, event):
    state.handle(event)
    return mapper.map(event, state)


def text(t):
    return [NS(type="text", text=t)]


def types(events):
    return [e["type"] for e in events]


def test_delegation_activates_helper_and_advances_step(setup):
    state, mapper = setup
    out = feed(state, mapper, NS(type="agent.thread_message_sent", id="1", content=[], to_agent_name="Profiler Elf"))
    assert {"type": "delegate", "to": "profiler", "again": False} in out
    assert {"type": "progress", "step": 2} in out
    assert {"type": "active", "agent": "profiler", "activity": "working"} in out


def test_profiler_reply_strips_question_prefix_and_returns_to_santa(setup):
    state, mapper = setup
    out = feed(state, mapper, NS(type="agent.thread_message_received", id="1",
                                 content=text("QUESTION: Pour qui ?"), from_agent_name="Profiler Elf"))
    assert {"type": "reply", "agent": "profiler", "text": "Pour qui ?"} in out
    assert {"type": "active", "agent": "santa", "activity": "thinking"} in out


def test_search_tool_is_attributed_to_active_helper(setup):
    state, mapper = setup
    feed(state, mapper, NS(type="agent.thread_message_sent", id="1", content=[], to_agent_name="Trend Hunter"))
    out = feed(state, mapper, NS(type="agent.tool_use", id="2", name="web_search", input={}))
    assert {"type": "tool", "agent": "trend", "name": "web_search", "count": 1} in out
    assert {"type": "active", "agent": "trend", "activity": "searching"} in out
    assert {"type": "progress", "step": 3} not in out  # already advanced by the delegation


def test_santa_message_with_profile_splits_profile_and_text(setup):
    state, mapper = setup
    msg = NS(type="agent.message", id="1", content=text("Voici :\n<profile>\n- Budget : 80 €\n</profile>"))
    out = feed(state, mapper, msg)
    assert {"type": "profile", "markdown": "- Budget : 80 €"} in out
    assert {"type": "speak", "agent": "santa", "text": "Voici :"} in out


def test_profile_is_sent_only_once(setup):
    state, mapper = setup
    block = "<profile>\n- a : b\n</profile>"
    first = feed(state, mapper, NS(type="agent.message", id="1", content=text(block)))
    second = feed(state, mapper, NS(type="agent.message", id="2", content=text(block)))
    assert "profile" in types(first) and "profile" not in types(second)


def test_final_message_becomes_final_event_without_marker(setup):
    state, mapper = setup
    out = feed(state, mapper, NS(type="agent.message", id="1", content=text("Mes 3 idées\nFIN_DE_RUN")))
    assert {"type": "final", "markdown": "Mes 3 idées"} in out
    assert {"type": "progress", "step": 5} in out
    assert "speak" not in types(out)


def test_duplicate_events_are_ignored_and_stats_emitted_on_change(setup):
    state, mapper = setup
    event = NS(type="agent.message", id="1", content=text("Salut"))
    first = feed(state, mapper, event)
    again = mapper.map(event, state)
    assert again == []
    assert {"type": "stats", "turns": 1, "searches": 0, "questions": 0, "rounds": 0} in first


def test_user_sent_silent_for_kickoff(setup):
    _, mapper = setup
    assert "user_message" not in types(mapper.user_sent("Bonjour", silent=True))
    assert {"type": "user_message", "text": "oui"} in mapper.user_sent("oui", silent=False)


def test_waiting_and_end_clear_the_active_agent(setup):
    _, mapper = setup
    assert mapper.waiting()[0] == {"type": "active", "agent": None, "activity": "waiting"}
    assert mapper.end("completed", True)[-1] == {"type": "end", "reason": "completed", "finished": True}
