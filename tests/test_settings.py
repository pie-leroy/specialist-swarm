import copy
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from santa import settings
from santa.settings import ConfigError


@pytest.fixture(autouse=True)
def _isolate_key_env(monkeypatch):
    # Register both variables with monkeypatch so anything load_api_key() sets
    # is undone at teardown, even when the variable was absent beforehand.
    for name in ("KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)


@pytest.fixture
def raw():
    return yaml.safe_load(settings.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


def test_default_config_loads():
    cfg = settings.load_config()
    assert set(cfg.agents) == {"santa", "profiler", "trend", "grinch"}
    assert cfg.limits.max_grinch_rounds >= 1
    assert cfg.num_ideas == 3
    assert cfg.limits.max_profiler_questions >= 1


def test_roundtrip_to_dict_is_parseable(raw):
    cfg = settings.parse_config(raw)
    assert settings.parse_config(cfg.to_dict()) == cfg


def test_override_model_via_file(tmp_path, raw):
    raw["agents"]["trend"]["model"] = "claude-haiku-4-5-20251001"
    raw["limits"]["max_profiler_questions"] = 2
    path = tmp_path / "run.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    cfg = settings.load_config(path)
    assert cfg.agents["trend"].model == "claude-haiku-4-5-20251001"
    assert cfg.limits.max_profiler_questions == 2


@pytest.mark.parametrize("key", ["max_total_turns", "max_grinch_rounds"])
@pytest.mark.parametrize("value", [0, -1, "3", 2.5, True, None])
def test_invalid_limit_rejected(raw, key, value):
    raw["limits"][key] = value
    with pytest.raises(ConfigError, match=key):
        settings.parse_config(raw)


def test_unknown_key_rejected(raw):
    raw["limits"]["max_turns"] = 5  # typo-like extra key
    with pytest.raises(ConfigError, match="Unknown key"):
        settings.parse_config(raw)


def test_missing_key_rejected(raw):
    del raw["limits"]["session_timeout_s"]
    with pytest.raises(ConfigError, match="Missing key"):
        settings.parse_config(raw)


def test_agent_set_must_be_exact(raw):
    raw["agents"]["scrooge"] = copy.deepcopy(raw["agents"]["trend"])
    with pytest.raises(ConfigError, match="exactly"):
        settings.parse_config(raw)


def test_empty_model_rejected(raw):
    raw["agents"]["santa"]["model"] = "  "
    with pytest.raises(ConfigError, match="agents.santa.model"):
        settings.parse_config(raw)


def test_missing_and_invalid_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        settings.load_config(tmp_path / "nope.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("agents: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="Invalid YAML"):
        settings.load_config(bad)


def test_snapshot_matches_config(tmp_path):
    cfg = settings.load_config()
    run_dir = settings.new_run_dir(cfg, base=tmp_path, now=datetime(2026, 12, 11, 10, 30, 0))
    assert run_dir == tmp_path / "runs" / "20261211-103000"
    snap = settings.write_snapshot(cfg, run_dir)
    assert settings.load_config(snap) == cfg


def test_run_dir_never_overwrites(tmp_path):
    cfg = settings.load_config()
    now = datetime(2026, 12, 11, 10, 30, 0)
    first = settings.new_run_dir(cfg, base=tmp_path, now=now)
    second = settings.new_run_dir(cfg, base=tmp_path, now=now)
    assert first != second and first.exists() and second.exists()


def test_read_prompt(tmp_path):
    cfg = settings.load_config()
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "santa.md").write_text("Ho ho ho", encoding="utf-8")
    assert settings.read_prompt(cfg, "santa", config_dir=tmp_path) == "Ho ho ho"
    with pytest.raises(ConfigError, match="Prompt file not found"):
        settings.read_prompt(cfg, "trend", config_dir=tmp_path)


def test_api_key_mapped_from_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("KEY=sk-test-123\n", encoding="utf-8")
    assert settings.load_api_key(env) == "sk-test-123"


def test_existing_anthropic_key_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    monkeypatch.delenv("KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("KEY=from-dotenv\n", encoding="utf-8")
    assert settings.load_api_key(env) == "from-env"


def test_missing_api_key_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("KEY", raising=False)
    with pytest.raises(ConfigError, match="No API key"):
        settings.load_api_key(tmp_path / "missing.env")
