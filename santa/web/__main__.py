"""python -m santa.web [--demo] [--port 8765] [--config path]"""

from __future__ import annotations

import argparse
import threading
import webbrowser
from pathlib import Path

import uvicorn

from santa import cli, session, settings
from santa.web.app import create_app
from santa.web.demo import demo_config, make_demo_start_fn
from santa.web.runner import RunRegistry


KICKOFF = {
    "fr": "Bonjour Père Noël !",
    "en": (
        "Hello Santa! Please run the whole conversation in English, and tell your helpers "
        "(Profiler, Trend Hunter, Grinch) to answer in English too."
    ),
}


def make_live_start_fn(config_path: str):
    """StartFn for real runs. Agents are synced lazily, at the first conversation."""
    context: dict = {}
    lock = threading.Lock()  # concurrent first conversations must not sync the agents twice

    def start(emit, input_fn, should_stop, lang: str = "fr") -> None:
        with lock:
            if "ctx" not in context:
                emit({"type": "bootstrap", "message": "Getting the workshop ready"})
                context["ctx"] = cli.bootstrap(config_path)
        ctx = context["ctx"]
        run_dir = settings.new_run_dir(ctx.config)
        settings.write_snapshot(ctx.config, run_dir)
        session.run_session(
            ctx.client, ctx.ids["santa"], ctx.environment_id, ctx.config, run_dir,
            input_fn=input_fn, print_fn=lambda _line: None, emit=emit, should_stop=should_stop,
            kickoff=KICKOFF.get(lang, KICKOFF["fr"]),
        )

    return start


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Web interface of Santa's Workshop")
    parser.add_argument("--demo", action="store_true", help="scripted conversation, no API key and no cost")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--config", default=str(settings.DEFAULT_CONFIG_PATH))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    try:
        config = settings.load_config(args.config)
    except settings.ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 2

    start_fn = make_demo_start_fn(config_path=args.config) if args.demo else make_live_start_fn(args.config)
    app = create_app(RunRegistry(start_fn), demo_config(config) if args.demo else config, demo=args.demo)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Santa's Workshop: {url}" + ("  (demo mode)" if args.demo else ""))
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
