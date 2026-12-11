"""End-to-end smoke test against the real API. Skipped unless SANTA_LIVE=1.

Creates/updates the four agents, runs one scripted conversation, and checks
that a profile, the Grinch's remarks and three ideas were produced. It spends API credits.
"""

import os
from pathlib import Path

import pytest
from anthropic import Anthropic

from santa import agents, cli, session, settings

pytestmark = pytest.mark.live

ANSWERS = [
    "Oui, on commence.",
    "C'est pour ma mère, 62 ans, anniversaire.",
    "Elle adore la cuisine japonaise et le jardinage. Budget 80 euros. Elle n'aime pas les gadgets.",
    "Elle a déjà un robot pâtissier. Rien d'autre à signaler, tu peux conclure.",
]


@pytest.mark.skipif(os.environ.get("SANTA_LIVE") != "1", reason="set SANTA_LIVE=1 to run")
def test_full_run_live(tmp_path):
    settings.load_api_key()
    config = settings.load_config()
    client = Anthropic(default_headers={"anthropic-beta": agents.BETA_HEADER})
    ids = agents.sync_agents(client, config)
    env_id = cli.ensure_environment(client)

    answers = iter(ANSWERS + ["q"] * 10)
    state = session.run_session(
        client, ids["santa"], env_id, config, tmp_path, input_fn=lambda _: next(answers)
    )
    assert state.finished, state.stop_reason
    assert (tmp_path / "profile.md").exists()
    assert (tmp_path / "grinch.md").read_text(encoding="utf-8").strip()
    assert (tmp_path / "propositions.md").read_text(encoding="utf-8").strip()
