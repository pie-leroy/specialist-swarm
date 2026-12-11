"""Scripted conversation for trying the UI without an API key or any cost.

It plays raw API-shaped events through the real `run_session`, so the demo
exercises the same event mapping and limit handling as a live run.
"""

from __future__ import annotations

import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any, Callable

from santa import session, settings


def _text(t: str) -> list[Any]:
    return [NS(type="text", text=t)]


class _Ids:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"demo_{self.n}"


def script(ids: Callable[[], str] | None = None) -> list[list[Any]]:
    """Events per user turn. Each item is an event, or a float = pause in seconds."""
    nid = ids or _Ids()
    msg = lambda t: NS(type="agent.message", id=nid(), content=_text(t))
    idle = lambda: NS(type="session.status_idle", id=nid(), stop_reason=NS(type="end_turn"))
    created = lambda name: NS(type="session.thread_created", id=nid(), agent_name=name)
    sent = lambda to: NS(type="agent.thread_message_sent", id=nid(), content=[], to_agent_name=to)
    got = lambda who, t: NS(
        type="agent.thread_message_received", id=nid(), content=_text(t), from_agent_name=who
    )
    tool = lambda name: NS(type="agent.tool_use", id=nid(), name=name, input={})

    profile = (
        "# Profil du destinataire\n"
        "- Relation : mère\n- Âge : 62 ans\n- Occasion : anniversaire\n- Budget : 80 €\n"
        "- Goûts et passions : cuisine japonaise, jardinage\n- Possède déjà : robot pâtissier\n"
        "- À éviter : gadgets électroniques\n- Style recherché : expérience ou objet durable\n"
        "- Notes : aime cuisiner pour la famille"
    )
    ideas = (
        "Voici mes **3 idées** pour une maman qui adore la cuisine japonaise et le jardin :\n\n"
        "1. **Atelier de cuisine japonaise en duo**, environ 70 €. Une expérience à partager, "
        "qui prolonge sa passion sans ajouter d'objet. Source : https://example.org/atelier-japonais\n"
        "2. **Couteau santoku artisanal**, environ 75 €. Un objet durable et utile, loin du gadget. "
        "Source : https://example.org/santoku\n"
        "3. **Coffret de plantes aromatiques japonaises (shiso, yuzu nain)**, environ 45 €. "
        "Il relie cuisine et jardinage. Source : https://example.org/coffret-aromatiques\n\n"
        "Vérifiez les prix et la disponibilité avant de commander.\nFIN_DE_RUN"
    )
    return [
        [0.8, msg("Ho ho ho ! Je suis le Père Noël. Je vais appeler mes deux lutins : le **Profiler** "
                  "te posera quelques questions, puis **Trend Hunter** cherchera des idées sur le web. "
                  "On commence ?"), idle()],
        [0.6, created("Profiler Elf"), sent("Profiler Elf"), 1.2,
         got("Profiler Elf", "QUESTION: Pour qui est ce cadeau, et quelle est l'occasion ?"),
         msg("Pour qui est ce cadeau, et quelle est l'occasion ?"), idle()],
        [0.6, sent("Profiler Elf"), 1.2,
         got("Profiler Elf", "QUESTION: Quels sont ses goûts, son budget, et ce qu'elle possède déjà ?"),
         msg("Quels sont ses goûts, ton budget, et ce qu'elle possède déjà ?"), idle()],
        [0.6, sent("Profiler Elf"), 1.4, got("Profiler Elf", f"<profile>\n{profile}\n</profile>"),
         msg(f"Merci ! Voici le profil que j'ai retenu :\n<profile>\n{profile}\n</profile>"),
         1.0, created("Trend Hunter"), sent("Trend Hunter"), 1.0,
         tool("web_search"), 1.4, tool("web_search"), 1.4, tool("web_fetch"), 1.2,
         got("Trend Hunter",
             "1. Atelier de cuisine japonaise en duo, 70 €, https://example.org/atelier-japonais\n"
             "2. Couteau santoku artisanal, 75 €, https://example.org/santoku\n"
             "3. Coffret de plantes aromatiques japonaises, 45 €, https://example.org/coffret-aromatiques\n"
             "4. Livre de recettes washoku, 25 €, https://example.org/washoku\n"
             "5. Set de sécateurs japonais, 55 €, https://example.org/secateurs\n"
             "Limites : prix non confirmés, source unique pour le coffret."),
         1.0, msg(ideas), idle()],
    ]


@contextmanager
def _scripted_stream(turns: list[list[Any]], speed: float):
    events = turns.pop(0) if turns else []

    def gen():
        for item in events:
            if isinstance(item, float):
                time.sleep(item * speed)
            else:
                yield item

    yield gen()


def make_demo_start_fn(speed: float = 1.0, config_path: Path | str = settings.DEFAULT_CONFIG_PATH):
    """Build a StartFn (see runner.py) that plays the scripted conversation."""

    def start(emit, input_fn, should_stop) -> None:
        config = settings.load_config(config_path)
        turns = script()
        sent: list[Any] = []
        events_api = NS(
            stream=lambda _sid: _scripted_stream(turns, speed),
            send=lambda _sid, events: sent.extend(events),
        )
        client = NS(beta=NS(sessions=NS(create=lambda **_: NS(id="demo_session"), events=events_api)))
        run_dir = Path(tempfile.mkdtemp(prefix="santa-demo-"))
        session.run_session(
            client, "demo_santa", "demo_env", config, run_dir,
            input_fn=input_fn, print_fn=lambda _line: None, emit=emit, should_stop=should_stop,
        )

    return start
