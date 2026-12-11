from types import SimpleNamespace as NS

import pytest

from santa import settings
from santa.session import RunState
from santa.ui_events import UiMapper, parse_verdicts

VERDICT_TEXT = """\
## Les grognements du Grinch

Quel gadget, Max.

<grinch_verdict>
1. Atelier de cuisine | ACCEPTÉ | défaut(s) : aucun | colle au profil | pour le sauver : rien
2. Machine à sushi | REJETÉ | défaut(s) : gadget inutile, incohérent | contredit le profil | pour le sauver : un objet durable
</grinch_verdict>

## Le dernier mot du Grinch

Insupportable.
"""


@pytest.fixture
def setup():
    return RunState(config=settings.load_config()), UiMapper()


def feed(state, mapper, event):
    state.handle(event)
    return mapper.map(event, state)


def grinch_reply(i, text=VERDICT_TEXT):
    return NS(type="agent.thread_message_received", id=i, from_agent_name="The Grinch",
              content=[NS(type="text", text=text)])


def test_parse_verdicts_cleans_labels_and_placeholders():
    block = VERDICT_TEXT.split("<grinch_verdict>")[1].split("</grinch_verdict>")[0]
    ok, ko = parse_verdicts(block)
    assert ok == {"name": "Atelier de cuisine", "accepted": True, "defects": "", "reason": "colle au profil", "save": ""}
    assert ko["accepted"] is False and ko["defects"] == "gadget inutile, incohérent"
    assert ko["save"] == "un objet durable"


def test_parse_verdicts_ignores_garbage_lines():
    assert parse_verdicts("pas un verdict\n1. seulement un nom\n2. X | PEUT-ÊTRE | a") == []


def test_delegation_to_grinch_counts_rounds_and_advances_to_critic_step(setup):
    state, mapper = setup
    first = feed(state, mapper, NS(type="agent.thread_message_sent", id="1", content=[], to_agent_name="The Grinch"))
    second = feed(state, mapper, NS(type="agent.thread_message_sent", id="2", content=[], to_agent_name="The Grinch"))
    assert {"type": "delegate", "to": "grinch", "again": False, "round": 1} in first
    assert {"type": "progress", "step": 4} in first
    assert {"type": "delegate", "to": "grinch", "again": True, "round": 2} in second


def test_second_delegation_to_trend_is_flagged_as_revision(setup):
    state, mapper = setup
    feed(state, mapper, NS(type="agent.thread_message_sent", id="1", content=[], to_agent_name="Trend Hunter"))
    out = feed(state, mapper, NS(type="agent.thread_message_sent", id="2", content=[], to_agent_name="Trend Hunter"))
    assert {"type": "delegate", "to": "trend", "again": True} in out


def test_grinch_reply_is_shown_whole_and_verdicts_are_split_out(setup):
    state, mapper = setup
    feed(state, mapper, NS(type="agent.thread_message_sent", id="1", content=[], to_agent_name="The Grinch"))
    out = feed(state, mapper, grinch_reply("2"))
    reply = next(e for e in out if e["type"] == "reply")
    assert reply["agent"] == "grinch"
    assert "Quel gadget, Max." in reply["text"] and "Insupportable." in reply["text"]
    assert "grinch_verdict" not in reply["text"]
    verdict = next(e for e in out if e["type"] == "verdict")
    assert verdict["round"] == 1 and len(verdict["items"]) == 2
    assert {"type": "active", "agent": "santa", "activity": "thinking"} in out
    stats = next(e for e in out if e["type"] == "stats")
    assert stats["rounds"] == 1


def test_final_message_moves_to_the_last_step(setup):
    state, mapper = setup
    msg = NS(type="agent.message", id="1", content=[NS(type="text", text="Voilà\nFIN_DE_RUN")])
    assert {"type": "progress", "step": 5} in feed(state, mapper, msg)
