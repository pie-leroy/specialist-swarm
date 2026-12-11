"""Create or update the four Managed Agents (Santa, Profiler, Trend, Grinch) from run.yaml.

Idempotent: ids are stored in `.santa_ids.json`; an agent whose stored
definition already matches the config is left untouched (no version bump).
Order matters: the specialists first, because Santa's roster references them.
The tool list is only applied at creation: changing it later needs a manual update.
"""

from __future__ import annotations

import json
from pathlib import Path
from string import Template
from typing import Any

from santa.settings import CONFIG_DIR, RunConfig, read_prompt

BETA_HEADER = "managed-agents-2026-04-01"
IDS_PATH = Path(".santa_ids.json")
TOOLS = [{"type": "agent_toolset_20260401"}]
# The Grinch judges from the profile and Trend's sources: no web access, so he
# cannot burn the shared search budget and has to say what he cannot verify.
GRINCH_TOOLS = [
    {
        "type": "agent_toolset_20260401",
        "configs": [
            {"name": "web_search", "enabled": False},
            {"name": "web_fetch", "enabled": False},
        ],
    }
]
TOOLS_BY_AGENT = {"grinch": GRINCH_TOOLS}
DISPLAY_NAMES = {
    "santa": "Santa (orchestrateur)",
    "profiler": "Profiler Elf",
    "trend": "Trend Hunter",
    "grinch": "The Grinch",
}
SPECIALISTS = ("profiler", "trend", "grinch")


def render_prompt(config: RunConfig, agent_key: str, config_dir: Path = CONFIG_DIR) -> str:
    """Fill the `$placeholders` of a prompt from the run limits. Unknown names raise."""
    values = {
        "max_profiler_questions": config.limits.max_profiler_questions,
        "max_trend_searches": config.limits.max_trend_searches,
        "max_grinch_rounds": config.limits.max_grinch_rounds,
        "num_ideas": config.num_ideas,
    }
    return Template(read_prompt(config, agent_key, config_dir)).substitute(values)


def build_specs(config: RunConfig, config_dir: Path = CONFIG_DIR) -> dict[str, dict[str, Any]]:
    """Desired definition of each agent (without the Santa roster, which needs ids)."""
    return {
        key: {
            "name": DISPLAY_NAMES[key],
            "model": config.agents[key].model,
            "system": render_prompt(config, key, config_dir),
            "tools": TOOLS_BY_AGENT.get(key, TOOLS),
            "metadata": {"project": "santa-workshop", "role": key},
        }
        for key in config.agents
    }


def santa_multiagent(specialist_ids: dict[str, str]) -> dict[str, Any]:
    """Santa may only spawn the predefined specialists (no inline agents, no workflows)."""
    return {
        "type": "multiagent_20261001",
        "subagents": {
            "type": "enabled",
            "inline_agents": {"type": "disabled"},
            "predefined_agents": [{"type": "agent", "id": specialist_ids[k]} for k in SPECIALISTS],
        },
        "workflows": {"type": "disabled"},
        "advisor": {"type": "disabled"},
    }


def _load_ids(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _model_id(agent: Any) -> str:
    model = agent.model
    return model if isinstance(model, str) else getattr(model, "id", str(model))


def _needs_update(current: Any, spec: dict[str, Any]) -> bool:
    return _model_id(current) != spec["model"] or (current.system or "") != spec["system"]


def sync_agents(
    client: Any,
    config: RunConfig,
    ids_path: Path = IDS_PATH,
    config_dir: Path = CONFIG_DIR,
) -> dict[str, str]:
    """Create missing agents, update drifted ones, return {key: agent_id}."""
    specs = build_specs(config, config_dir)
    ids = _load_ids(ids_path)

    for key in (*SPECIALISTS, "santa"):
        spec = dict(specs[key])
        if key == "santa":
            spec["multiagent"] = santa_multiagent(ids)

        agent_id = ids.get(key)
        if agent_id is None:
            agent = client.beta.agents.create(**spec)
            ids[key] = agent.id
            print(f"  created  {spec['name']:24s} -> {agent.id}")
        else:
            current = client.beta.agents.retrieve(agent_id)
            drifted = _needs_update(current, spec) or (key == "santa" and _santa_roster_changed(current, spec))
            if drifted:
                client.beta.agents.update(
                    agent_id,
                    version=current.version,
                    model=spec["model"],
                    system=spec["system"],
                    **({"multiagent": spec["multiagent"]} if key == "santa" else {}),
                )
                print(f"  updated  {spec['name']:24s} -> {agent_id}")
            else:
                print(f"  unchanged {spec['name']:23s} -> {agent_id}")
        # Persist after every agent so a mid-way failure does not orphan the created ones.
        ids_path.write_text(json.dumps(ids, indent=2), encoding="utf-8")
    return ids


def _santa_roster_changed(current: Any, spec: dict[str, Any]) -> bool:
    wanted = [e["id"] for e in spec["multiagent"]["subagents"]["predefined_agents"]]
    multiagent = getattr(current, "multiagent", None)
    subagents = getattr(multiagent, "subagents", None)
    stored = [getattr(a, "id", a) for a in (getattr(subagents, "predefined_agents", None) or [])]
    return sorted(stored) != sorted(wanted)
