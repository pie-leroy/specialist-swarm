import dataclasses
import json
import re

import pytest

from santa import agents, settings
from tests.fakes import FakeClient


@pytest.fixture
def config():
    return settings.load_config()


def test_all_default_prompts_render_without_placeholders(config):
    for key in config.agents:
        text = agents.render_prompt(config, key)
        assert not re.search(r"\$\w+", text), f"unresolved placeholder in {key}"


def test_limits_are_injected_in_prompts(config):
    limits = dataclasses.replace(config.limits, max_profiler_questions=2, max_trend_searches=3)
    cfg = dataclasses.replace(config, limits=limits, num_ideas=5)
    assert "2 questions" in agents.render_prompt(cfg, "profiler")
    assert "3 recherches" in agents.render_prompt(cfg, "trend")
    assert "exactement 5 idées" in agents.render_prompt(cfg, "santa")


def test_unknown_placeholder_raises(config, tmp_path):
    (tmp_path / "prompts").mkdir()
    for key in config.agents:
        (tmp_path / "prompts" / f"{key}.md").write_text("Hello $nope", encoding="utf-8")
    with pytest.raises(KeyError):
        agents.render_prompt(config, "santa", config_dir=tmp_path)


def test_grinch_limit_is_injected_in_prompts(config):
    cfg = dataclasses.replace(config, limits=dataclasses.replace(config.limits, max_grinch_rounds=3))
    assert "au plus 3 fois" in agents.render_prompt(cfg, "grinch")
    assert "3 passages devant le Grinch" in agents.render_prompt(cfg, "santa")


def test_grinch_prompt_demands_verbosity_and_character(config):
    text = agents.render_prompt(config, "grinch")
    assert "<grinch_verdict>" in text and "Grinch" in text
    assert "l'utilisateur te lit en direct" in text


def test_first_sync_creates_specialists_then_santa(config, tmp_path):
    client = FakeClient()
    ids = agents.sync_agents(client, config, ids_path=tmp_path / "ids.json")
    created = [c for c in client.beta.agents.calls if c[0] == "create"]
    assert [c[1]["metadata"]["role"] for c in created] == ["profiler", "trend", "grinch", "santa"]
    assert set(ids) == {"santa", "profiler", "trend", "grinch"}
    roster = created[3][1]["multiagent"]["subagents"]["predefined_agents"]
    assert [e["id"] for e in roster] == [ids["profiler"], ids["trend"], ids["grinch"]]
    assert created[3][1]["multiagent"]["subagents"]["inline_agents"] == {"type": "disabled"}
    assert json.loads((tmp_path / "ids.json").read_text()) == ids


def test_only_the_grinch_has_web_tools_disabled(config, tmp_path):
    client = FakeClient()
    agents.sync_agents(client, config, ids_path=tmp_path / "ids.json")
    by_role = {c[1]["metadata"]["role"]: c[1] for c in client.beta.agents.calls}
    disabled = {c["name"] for c in by_role["grinch"]["tools"][0]["configs"] if not c["enabled"]}
    assert disabled == {"web_search", "web_fetch"}
    assert "configs" not in by_role["trend"]["tools"][0]


def test_models_come_from_config(config, tmp_path):
    new_agents = dict(config.agents)
    new_agents["trend"] = dataclasses.replace(new_agents["trend"], model="claude-haiku-4-5-20251001")
    cfg = dataclasses.replace(config, agents=new_agents)
    client = FakeClient()
    agents.sync_agents(client, cfg, ids_path=tmp_path / "ids.json")
    by_role = {c[1]["metadata"]["role"]: c[1] for c in client.beta.agents.calls}
    assert by_role["trend"]["model"] == "claude-haiku-4-5-20251001"
    assert by_role["santa"]["model"] == config.agents["santa"].model


def test_second_sync_is_a_noop(config, tmp_path):
    client = FakeClient()
    path = tmp_path / "ids.json"
    agents.sync_agents(client, config, ids_path=path)
    client.beta.agents.calls.clear()
    agents.sync_agents(client, config, ids_path=path)
    assert client.beta.agents.calls == []


def test_changed_model_triggers_update_with_version(config, tmp_path):
    client = FakeClient()
    path = tmp_path / "ids.json"
    ids = agents.sync_agents(client, config, ids_path=path)
    new_agents = dict(config.agents)
    new_agents["profiler"] = dataclasses.replace(new_agents["profiler"], model="claude-opus-4-7")
    cfg = dataclasses.replace(config, agents=new_agents)
    client.beta.agents.calls.clear()
    agents.sync_agents(client, cfg, ids_path=path)
    calls = client.beta.agents.calls
    assert len(calls) == 1
    kind, payload = calls[0]
    assert kind == "update" and payload["id"] == ids["profiler"] and payload["version"] == 1
    assert payload["model"] == "claude-opus-4-7"


def test_changed_limit_updates_prompt(config, tmp_path):
    client = FakeClient()
    path = tmp_path / "ids.json"
    agents.sync_agents(client, config, ids_path=path)
    limits = dataclasses.replace(config.limits, max_profiler_questions=2)
    cfg = dataclasses.replace(config, limits=limits)
    client.beta.agents.calls.clear()
    agents.sync_agents(client, cfg, ids_path=path)
    updated = {c[1]["id"] for c in client.beta.agents.calls if c[0] == "update"}
    # Profiler and Santa prompts both mention the question limit
    assert len(updated) == 2
