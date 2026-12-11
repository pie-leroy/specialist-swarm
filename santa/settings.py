"""Load, validate and snapshot the run configuration, and load the API key.

The configuration lives in `santa/config/run.yaml` (persisted and editable).
Each run copies it to `runs/<timestamp>/config.snapshot.yaml`, so a run can
always be reproduced from its own folder.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

CONFIG_DIR = Path(__file__).parent / "config"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "run.yaml"
AGENT_KEYS = ("santa", "profiler", "trend", "grinch")


class ConfigError(ValueError):
    """Raised when run.yaml is missing, malformed or inconsistent."""


@dataclass(frozen=True)
class AgentConfig:
    model: str
    prompt_file: str


@dataclass(frozen=True)
class Limits:
    max_profiler_questions: int
    max_total_turns: int
    max_trend_searches: int
    max_grinch_rounds: int
    session_timeout_s: int


@dataclass(frozen=True)
class RunConfig:
    agents: dict[str, AgentConfig]
    limits: Limits
    num_ideas: int
    runs_dir: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "agents": {k: asdict(v) for k, v in self.agents.items()},
            "limits": asdict(self.limits),
            "output": {"num_ideas": self.num_ideas},
            "persistence": {"runs_dir": self.runs_dir},
        }


def _section(raw: dict, name: str, allowed: set[str]) -> dict:
    section = raw.get(name)
    if not isinstance(section, dict):
        raise ConfigError(f"Missing or invalid section '{name}'")
    unknown = set(section) - allowed
    if unknown:
        raise ConfigError(f"Unknown key(s) in '{name}': {sorted(unknown)}")
    missing = allowed - set(section)
    if missing:
        raise ConfigError(f"Missing key(s) in '{name}': {sorted(missing)}")
    return section


def _positive_int(value: Any, label: str) -> int:
    # bool is a subclass of int: reject it explicitly
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"'{label}' must be an integer >= 1, got {value!r}")
    return value


def _non_empty_str(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"'{label}' must be a non-empty string, got {value!r}")
    return value.strip()


def parse_config(raw: Any) -> RunConfig:
    if not isinstance(raw, dict):
        raise ConfigError("Configuration root must be a mapping")
    unknown_top = set(raw) - {"agents", "limits", "output", "persistence"}
    if unknown_top:
        raise ConfigError(f"Unknown top-level key(s): {sorted(unknown_top)}")

    agents_raw = raw.get("agents")
    if not isinstance(agents_raw, dict) or set(agents_raw) != set(AGENT_KEYS):
        raise ConfigError(f"'agents' must define exactly: {list(AGENT_KEYS)}")
    agents = {}
    for key in AGENT_KEYS:
        section = _section(agents_raw, key, {"model", "prompt_file"})
        agents[key] = AgentConfig(
            model=_non_empty_str(section["model"], f"agents.{key}.model"),
            prompt_file=_non_empty_str(section["prompt_file"], f"agents.{key}.prompt_file"),
        )

    limits_raw = _section(
        raw,
        "limits",
        {
            "max_profiler_questions",
            "max_total_turns",
            "max_trend_searches",
            "max_grinch_rounds",
            "session_timeout_s",
        },
    )
    limits = Limits(**{k: _positive_int(v, f"limits.{k}") for k, v in limits_raw.items()})

    output = _section(raw, "output", {"num_ideas"})
    persistence = _section(raw, "persistence", {"runs_dir"})
    return RunConfig(
        agents=agents,
        limits=limits,
        num_ideas=_positive_int(output["num_ideas"], "output.num_ideas"),
        runs_dir=_non_empty_str(persistence["runs_dir"], "persistence.runs_dir"),
    )


def load_config(path: Path | str = DEFAULT_CONFIG_PATH) -> RunConfig:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    return parse_config(raw)


def read_prompt(config: RunConfig, agent_key: str, config_dir: Path = CONFIG_DIR) -> str:
    """Return the system prompt text of an agent (path relative to the config dir)."""
    prompt_path = config_dir / config.agents[agent_key].prompt_file
    if not prompt_path.exists():
        raise ConfigError(f"Prompt file not found for '{agent_key}': {prompt_path}")
    return prompt_path.read_text(encoding="utf-8")


def new_run_dir(config: RunConfig, base: Path | str = ".", now: datetime | None = None) -> Path:
    """Create runs/<timestamp>/ (never overwrites an existing run folder)."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    root = Path(base) / config.runs_dir
    run_dir = root / stamp
    suffix = 1
    while run_dir.exists():
        suffix += 1
        run_dir = root / f"{stamp}-{suffix}"
    run_dir.mkdir(parents=True)
    return run_dir


def write_snapshot(config: RunConfig, run_dir: Path) -> Path:
    target = run_dir / "config.snapshot.yaml"
    target.write_text(yaml.safe_dump(config.to_dict(), sort_keys=False, allow_unicode=True), encoding="utf-8")
    return target


def load_api_key(env_file: Path | str = ".env") -> str:
    """Load `.env`, expose its `KEY` variable as ANTHROPIC_API_KEY, return the key.

    An already-set ANTHROPIC_API_KEY wins over `.env`. The key value is never
    printed or logged.
    """
    load_dotenv(env_file, override=False)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        key = os.environ.get("KEY", "").strip()
        if not key:
            raise ConfigError("No API key: set KEY in .env (or ANTHROPIC_API_KEY in the environment)")
        os.environ["ANTHROPIC_API_KEY"] = key
    return os.environ["ANTHROPIC_API_KEY"]
