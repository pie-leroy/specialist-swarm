"""Interactive entry point: python -m santa.cli [--config path] [--sync-only]"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from anthropic import Anthropic

from santa import agents, session, settings

ENVIRONMENT_PATH = Path(".environment_id")


def ensure_environment(client, path: Path = ENVIRONMENT_PATH) -> str:
    """Reuse `.environment_id` (shared with setup_environment.py) or create the cloud environment."""
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    environment = client.beta.environments.create(
        name="specialist-swarm-env",
        config={"type": "cloud", "networking": {"type": "unrestricted"}},
    )
    path.write_text(environment.id, encoding="utf-8")
    return environment.id


@dataclass(frozen=True)
class Context:
    """Everything a run needs: API client, agent ids, environment id, config."""

    client: Anthropic
    ids: dict[str, str]
    environment_id: str
    config: settings.RunConfig


def bootstrap(config_path: Path | str = settings.DEFAULT_CONFIG_PATH, create_environment: bool = True) -> Context:
    """Load config and key, sync the remote agents, make sure the environment exists."""
    config = settings.load_config(config_path)
    settings.load_api_key()
    client = Anthropic(default_headers={"anthropic-beta": agents.BETA_HEADER})
    print("Synchronisation des agents...")
    ids = agents.sync_agents(client, config)
    environment_id = ensure_environment(client) if create_environment else ""
    return Context(client=client, ids=ids, environment_id=environment_id, config=config)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Santa's AI Workshop (iteration 1)")
    parser.add_argument("--config", default=str(settings.DEFAULT_CONFIG_PATH), help="path to run.yaml")
    parser.add_argument("--sync-only", action="store_true", help="create/update the agents and exit")
    args = parser.parse_args(argv)

    try:
        config = settings.load_config(args.config)
        settings.load_api_key()
    except settings.ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 2

    client = Anthropic(default_headers={"anthropic-beta": agents.BETA_HEADER})
    print("Synchronisation des agents...")
    ids = agents.sync_agents(client, config)
    if args.sync_only:
        return 0

    environment_id = ensure_environment(client)
    run_dir = settings.new_run_dir(config)
    settings.write_snapshot(config, run_dir)
    print(f"\nRun : {run_dir}  (réponse vide ou 'q' pour quitter)\n")

    state = session.run_session(client, ids["santa"], environment_id, config, run_dir)
    print(f"\n[fin : {state.stop_reason}] profil={'oui' if state.profile else 'non'} "
          f"tours={state.turns} recherches={state.searches}")
    return 0 if state.finished else 1


if __name__ == "__main__":
    raise SystemExit(main())
