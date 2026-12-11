"""Scripted conversation for trying the UI without an API key or any cost.

It plays raw API-shaped events through the real `run_session`, so the demo
exercises the same event mapping and limit handling as a live run. The script
exists in French and English; the language comes from the UI switch.
"""

from __future__ import annotations

import dataclasses
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any, Callable

from santa import session, settings

LANGS = ("fr", "en")

CONTENT: dict[str, dict[str, str]] = {
    "fr": {
        "welcome": (
            "Ho ho ho ! Je suis le Père Noël. J'appelle mes trois lutins : le **Profiler** te posera "
            "quelques questions, **Trend Hunter** cherchera des idées sur le web, puis le **Grinch**, "
            "de très mauvaise humeur, passera tout au crible. Tu pourras lire toutes ses remarques. "
            "On commence ?"
        ),
        "q1": "Pour qui est ce cadeau, et quelle est l'occasion ?",
        "q2": "Quels sont ses goûts, ton budget, et ce qu'elle possède déjà ?",
        "q2_helper": "Quels sont ses goûts, son budget, et ce qu'elle possède déjà ?",
        "thanks": "Merci ! Voici le profil que j'ai retenu :",
        "profile": (
            "# Profil du destinataire\n"
            "- Relation : mère\n- Âge : 62 ans\n- Occasion : anniversaire\n- Budget : 80 €\n"
            "- Goûts et passions : cuisine japonaise, jardinage\n- Possède déjà : robot pâtissier\n"
            "- À éviter : gadgets électroniques\n- Style recherché : expérience ou objet durable\n"
            "- Notes : aime cuisiner pour la famille"
        ),
        "candidates": (
            "1. Atelier de cuisine japonaise en duo, 70 €, https://example.org/atelier-japonais\n"
            "2. Couteau santoku artisanal, 75 €, https://example.org/santoku\n"
            "3. Coffret de plantes aromatiques japonaises, 45 €, https://example.org/coffret-aromatiques\n"
            "4. Machine à sushi électrique, 59 €, https://example.org/sushi-machine\n"
            "5. Set de sécateurs japonais, 55 €, https://example.org/secateurs\n"
            "Limites : prix non confirmés, source unique pour le coffret."
        ),
        "after_trend": "Trend Hunter a rapporté cinq pistes. Je les soumets au Grinch, qui est de mauvaise humeur.",
        "after_grinch": (
            "Le Grinch a rendu son verdict : quatre idées passent, une est rejetée. "
            "Je demande un remplaçant à Trend Hunter."
        ),
        "replacement": (
            "Remplaçant : Livre de recettes washoku illustré, 25 €, https://example.org/washoku\n"
            "Limites : prix à confirmer."
        ),
        "grinch1": """\
## Les grognements du Grinch

*Soupir.* Max, apporte-moi un thé amer : on m'a encore envoyé une liste de cadeaux.

Candidat 1, l'atelier de cuisine. Le profil dit « cuisine japonaise » et « expérience ou objet durable ». Un atelier ne prend pas de place et ne finit pas dans un tiroir. Je n'ai rien à redire, et ça m'agace.

Candidat 4, la machine à sushi électrique. Voilà. *Voilà* ce que je déteste : un gadget en plastique qui servira deux fois avant de rejoindre le robot pâtissier au fond du placard. Le profil écrit noir sur blanc « à éviter : gadgets électroniques ». Trend Hunter a-t-il lu la même page que moi ?

Candidat 2, le santoku : un objet durable, un prix dans le budget. Je grince des dents, mais il tient la route.

## Verdicts

<grinch_verdict>
1. Atelier de cuisine japonaise en duo | ACCEPTÉ | défaut(s) : aucun | colle au profil et ne s'accumule pas | pour le sauver : rien
2. Couteau santoku artisanal | ACCEPTÉ | défaut(s) : aucun | durable, dans le budget | pour le sauver : vérifier le prix
3. Coffret de plantes aromatiques | ACCEPTÉ | défaut(s) : risque de déception | source unique | pour le sauver : confirmer la disponibilité
4. Machine à sushi électrique | REJETÉ | défaut(s) : gadget inutile, incohérent | contredit « à éviter : gadgets électroniques » | pour le sauver : un objet durable et non électrique
5. Set de sécateurs japonais | ACCEPTÉ | défaut(s) : aucun | utile pour le jardinage | pour le sauver : rien
</grinch_verdict>

## Le dernier mot du Grinch

Quatre idées sur cinq tiennent. C'est insupportable. Remplacez la machine à sushi, et qu'on me laisse tranquille.
""",
        "grinch2": """\
## Les grognements du Grinch

Un livre de recettes illustré. Du papier, de l'encre, aucun moteur. Max me regarde : oui, je sais, c'est bien. Je le déteste d'autant plus.

## Verdicts

<grinch_verdict>
1. Livre de recettes washoku illustré | ACCEPTÉ | défaut(s) : aucun | cohérent avec la cuisine japonaise | pour le sauver : confirmer le prix
</grinch_verdict>

## Le dernier mot du Grinch

Mon cœur a grossi d'un cheveu. Je le regrette déjà.
""",
        "ideas": (
            "Voici mes **3 idées** pour une maman qui adore la cuisine japonaise et le jardin :\n\n"
            "1. **Atelier de cuisine japonaise en duo**, environ 70 €. Une expérience à partager, "
            "qui prolonge sa passion sans ajouter d'objet. Source : https://example.org/atelier-japonais\n"
            "2. **Couteau santoku artisanal**, environ 75 €. Un objet durable et utile, loin du gadget. "
            "Réserve du Grinch : vérifier le prix. Source : https://example.org/santoku\n"
            "3. **Livre de recettes washoku illustré**, environ 25 €. Il relie sa passion à un objet qui dure. "
            "Source : https://example.org/washoku\n\n"
            "La machine à sushi a été écartée par le Grinch (gadget). Vérifiez les prix et la disponibilité "
            "avant de commander.\nFIN_DE_RUN"
        ),
    },
    "en": {
        "welcome": (
            "Ho ho ho! I am Santa. I am calling my three helpers: the **Profiler** will ask you "
            "a few questions, **Trend Hunter** will look for ideas on the web, then the **Grinch**, "
            "in a terrible mood, will pick everything apart. You will be able to read all his remarks. "
            "Shall we start?"
        ),
        "q1": "Who is this gift for, and what is the occasion?",
        "q2": "What are her tastes, your budget, and what does she already own?",
        "q2_helper": "What are her tastes, the budget, and what does she already own?",
        "thanks": "Thanks! Here is the profile I kept:",
        "profile": (
            "# Recipient profile\n"
            "- Relationship: mother\n- Age: 62\n- Occasion: birthday\n- Budget: 80 €\n"
            "- Tastes and passions: Japanese cooking, gardening\n- Already owns: stand mixer\n"
            "- To avoid: electronic gadgets\n- Style: experience or durable object\n"
            "- Notes: loves cooking for the family"
        ),
        "candidates": (
            "1. Japanese cooking class for two, 70 €, https://example.org/japanese-class\n"
            "2. Handmade santoku knife, 75 €, https://example.org/santoku\n"
            "3. Japanese herb garden kit, 45 €, https://example.org/herb-kit\n"
            "4. Electric sushi machine, 59 €, https://example.org/sushi-machine\n"
            "5. Japanese pruning shears set, 55 €, https://example.org/shears\n"
            "Limits: prices not confirmed, single source for the herb kit."
        ),
        "after_trend": "Trend Hunter brought back five leads. I am submitting them to the Grinch, who is in a bad mood.",
        "after_grinch": (
            "The Grinch has given his verdict: four ideas pass, one is rejected. "
            "I am asking Trend Hunter for a replacement."
        ),
        "replacement": (
            "Replacement: Illustrated washoku cookbook, 25 €, https://example.org/washoku\n"
            "Limits: price to confirm."
        ),
        "grinch1": """\
## The Grinch grumbles

*Sigh.* Max, bring me a bitter tea: they sent me yet another list of presents.

Candidate 1, the cooking class. The profile says "Japanese cooking" and "experience or durable object". A class takes no shelf space and never ends up in a drawer. I have nothing to complain about, and it annoys me.

Candidate 4, the electric sushi machine. There. *There* is what I despise: a plastic gadget that will be used twice before joining the stand mixer at the back of the cupboard. The profile says in black and white "to avoid: electronic gadgets". Did Trend Hunter read the same page as I did?

Candidate 2, the santoku: a durable object, a price within budget. I grind my teeth, but it holds up.

## Verdicts

<grinch_verdict>
1. Japanese cooking class for two | ACCEPTED | flaws: none | fits the profile and does not pile up | to save it: nothing
2. Handmade santoku knife | ACCEPTED | flaws: none | durable, within budget | to save it: check the price
3. Japanese herb garden kit | ACCEPTED | flaws: risk of disappointment | single source | to save it: confirm availability
4. Electric sushi machine | REJECTED | flaws: useless gadget, inconsistent | contradicts "to avoid: electronic gadgets" | to save it: a durable, non-electric object
5. Japanese pruning shears set | ACCEPTED | flaws: none | useful for gardening | to save it: nothing
</grinch_verdict>

## The Grinch's last word

Four ideas out of five hold up. It is unbearable. Replace the sushi machine and leave me alone.
""",
        "grinch2": """\
## The Grinch grumbles

An illustrated cookbook. Paper, ink, no motor. Max is looking at me: yes, I know, it is good. I hate it all the more.

## Verdicts

<grinch_verdict>
1. Illustrated washoku cookbook | ACCEPTED | flaws: none | consistent with Japanese cooking | to save it: confirm the price
</grinch_verdict>

## The Grinch's last word

My heart grew by a hair. I already regret it.
""",
        "ideas": (
            "Here are my **3 ideas** for a mum who loves Japanese cooking and gardening:\n\n"
            "1. **Japanese cooking class for two**, about 70 €. An experience to share "
            "that feeds her passion without adding clutter. Source: https://example.org/japanese-class\n"
            "2. **Handmade santoku knife**, about 75 €. A durable, useful object, far from a gadget. "
            "Grinch's caveat: check the price. Source: https://example.org/santoku\n"
            "3. **Illustrated washoku cookbook**, about 25 €. It ties her passion to something that lasts. "
            "Source: https://example.org/washoku\n\n"
            "The sushi machine was dismissed by the Grinch (gadget). Check prices and availability "
            "before ordering.\nFIN_DE_RUN"
        ),
    },
}


def _text(t: str) -> list[Any]:
    return [NS(type="text", text=t)]


class _Ids:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"demo_{self.n}"


def script(lang: str = "fr", ids: Callable[[], str] | None = None) -> list[list[Any]]:
    """Events per user turn. Each item is an event, or a float = pause in seconds."""
    c = CONTENT[lang if lang in CONTENT else "fr"]
    nid = ids or _Ids()
    msg = lambda t: NS(type="agent.message", id=nid(), content=_text(t))
    idle = lambda: NS(type="session.status_idle", id=nid(), stop_reason=NS(type="end_turn"))
    created = lambda name: NS(type="session.thread_created", id=nid(), agent_name=name)
    sent = lambda to: NS(type="agent.thread_message_sent", id=nid(), content=[], to_agent_name=to)
    got = lambda who, t: NS(
        type="agent.thread_message_received", id=nid(), content=_text(t), from_agent_name=who
    )
    tool = lambda name: NS(type="agent.tool_use", id=nid(), name=name, input={})
    profile = c["profile"]

    return [
        [0.8, msg(c["welcome"]), idle()],
        [0.6, created("Profiler Elf"), sent("Profiler Elf"), 1.2,
         got("Profiler Elf", "QUESTION: " + c["q1"]), msg(c["q1"]), idle()],
        [0.6, sent("Profiler Elf"), 1.2,
         got("Profiler Elf", "QUESTION: " + c["q2_helper"]), msg(c["q2"]), idle()],
        [0.6, sent("Profiler Elf"), 1.4, got("Profiler Elf", f"<profile>\n{profile}\n</profile>"),
         msg(f"{c['thanks']}\n<profile>\n{profile}\n</profile>"),
         1.0, created("Trend Hunter"), sent("Trend Hunter"), 1.0,
         tool("web_search"), 1.2, tool("web_search"), 1.2, tool("web_fetch"), 1.0,
         got("Trend Hunter", c["candidates"]),
         msg(c["after_trend"]),
         1.0, created("The Grinch"), sent("The Grinch"), 2.2, got("The Grinch", c["grinch1"]),
         msg(c["after_grinch"]),
         sent("Trend Hunter"), 1.0, tool("web_search"), 1.4,
         got("Trend Hunter", c["replacement"]),
         sent("The Grinch"), 2.0, got("The Grinch", c["grinch2"]),
         1.0, msg(c["ideas"]), idle()],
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


def demo_config(config: settings.RunConfig) -> settings.RunConfig:
    """The scripted demo plays two Grinch rounds and three searches: give it matching limits."""
    limits = dataclasses.replace(
        config.limits,
        max_profiler_questions=max(config.limits.max_profiler_questions, 4),
        max_total_turns=max(config.limits.max_total_turns, 40),
        max_trend_searches=max(config.limits.max_trend_searches, 4),
        max_grinch_rounds=max(config.limits.max_grinch_rounds, 2),
    )
    return dataclasses.replace(config, limits=limits)


def make_demo_start_fn(speed: float = 1.0, config_path: Path | str = settings.DEFAULT_CONFIG_PATH):
    """Build a StartFn (see runner.py) that plays the scripted conversation."""

    def start(emit, input_fn, should_stop, lang: str = "fr") -> None:
        config = demo_config(settings.load_config(config_path))
        turns = script(lang)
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
