# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A hackathon starter ("Option 3 - Specialist Swarm") built on Claude Managed Agents multi-agent (beta header `managed-agents-2026-04-01`). A coordinator agent ("Deal Desk Senior Partner") fans an RFP out to specialist sub-agents, each with its own custom Skill, then produces a Word proposal. The Deal Desk part is a set of standalone Python scripts run in a fixed order, with no build system, linter or tests.

`docs/idea.md` (in French) is the target vision: "Santa's AI Workshop", a multi-agent gift-finding system. Iteration 1 (in progress, see the plan in `C:\Users\pleroy\.claude\plans\kind-swinging-phoenix.md`) builds only 3 agents (Santa orchestrator, Profiler, Trend) in a new `santa/` package; the branch `santa-grinch-agent` adds a 4th, the Grinch critic, with a persisted, editable `santa/config/run.yaml`. The Deal Desk scripts stay untouched.

## Commands

```bash
pip install -r requirements.txt        # anthropic, python-dotenv
```

API key: the user keeps it in a root `.env` under the variable name `KEY` (never read or print it). The Deal Desk scripts expect `ANTHROPIC_API_KEY` in the environment; the `santa/` package maps `KEY` to `ANTHROPIC_API_KEY` at startup.

Santa workshop (`santa/` package, iteration 1: Santa + Profiler + Trend, plus the Grinch on the `santa-grinch-agent` branch):

```bash
.venv/Scripts/python.exe -m pytest -q                      # offline tests (fake client), live test skipped
.venv/Scripts/python.exe -m pytest tests/test_session.py::test_full_conversation   # single test
SANTA_LIVE=1 .venv/Scripts/python.exe -m pytest tests/test_live.py   # real API: creates agents, spends credits
.venv/Scripts/python.exe -m santa.cli --sync-only          # create/update the agents (ids in .santa_ids.json)
.venv/Scripts/python.exe -m santa.cli                      # interactive run -> runs/<timestamp>/
```

`santa/config/run.yaml` is the persisted run config (model per agent, limits, number of ideas); prompts in `santa/config/prompts/*.md` use `$placeholders` filled from it. Editing either and re-running updates the remote agents (`agents.sync_agents` only bumps a version when model/prompt/roster differ). Session flow: the session goes idle with `end_turn` when Santa awaits the user; limits are enforced client-side by sending `user.interrupt`. Each run writes `config.snapshot.yaml`, `events.jsonl`, `profile.md`, `grinch.md`, `propositions.md`, `result.json`.

Grinch (`santa/config/prompts/grinch.md`): evaluator-optimizer loop. After Trend, Santa sends profile + candidates to the Grinch, who rules ACCEPTÉ/REJETÉ per candidate in a `<grinch_verdict>` block; Santa sends rejections back to Trend for replacements, at most `limits.max_grinch_rounds` times. The Grinch is verbose and in character on purpose: `session.RunState.handle` prints his `agent.thread_message_received` text in full (prefixed `  | `), straight from the event stream and not through Santa, and `grinch.md` keeps every round. `agent.thinking` events carry no thinking text (Managed Agents docs), so his visible "reflections" are written into his reply by the prompt. His toolset has `web_search`/`web_fetch` disabled (applied at agent creation only; `sync_agents` does not diff tools). `session.GRINCH_NAME` must equal `agents.DISPLAY_NAMES["grinch"]`.

Web UI (`santa/web/`, FastAPI + SSE, single static page, local only on 127.0.0.1):

```bash
.venv/Scripts/python.exe -m santa.web --demo      # scripted conversation, no API key, no cost (default http://127.0.0.1:8765)
.venv/Scripts/python.exe -m santa.web             # live run: agents are synced at the first "Commencer"
```

`session.run_session` takes optional `emit` (UI events) and `should_stop`; `santa/ui_events.py` maps raw API events to the small UI vocabulary documented in its docstring, and `santa/web/runner.py` runs the session in a thread and replays events after a page reload. `limits.session_timeout_s` counts seconds of agent work only (time waiting for the user is excluded) and the UI shows it as a meter; the default limits in `run.yaml` are tuned for an exchange under ~90 s (1 Grinch round, 3 searches, 3 questions), while the demo relaxes them (`demo.demo_config`) to play its scripted revision loop. The Grinch has his own card, bubble (full text) and verdict card. Agent pixel-art icons are in `santa/web/static/img/` (sources in `images/santa_agents_pixel_art/`, only santa/profiler/trend are used). Each browser tab gets its own run: the page keeps a random id in `sessionStorage` and sends it as `X-Session-Id` (`sid` query param for the SSE stream); `runner.RunRegistry` maps it to one `RunManager` (max 3 runs at once, idle ones evicted). The UI is bilingual (FR default, EN) through the FR/EN switch at the top right: texts live in `static/i18n.js`, the choice is kept in `localStorage`, `/api/start` receives `{lang}` (the demo plays its script in that language, live runs send a language-specific kickoff message to Santa; agent prompts stay French, so English replies are best effort), and changing language replays the received events to re-render the log. The demo conversation is hardcoded (always the same mother, 62): that is the script, not a prompt bug. The page must keep a strict CSP (no inline script or style) and the WCAG 2.2 AA contrast of the palette in `style.css`.

Deal Desk run order (each step reads the state files written by the previous ones):

```bash
python create_specialists.py     # -> .specialist_ids.json
python setup_environment.py      # -> .environment_id (idempotent; delete the file to re-provision)
python upload_skills.py          # -> .skill_ids.json, attaches skills to specialists
python create_coordinator.py     # -> .coordinator_id (needs .specialist_ids.json)
python run_deal_desk.py          # -> .last_session_id, outputs/
python download_deliverable.py [session_id]   # re-download files from last (or a given) session
python stretch_critic_subagent.py             # optional: adds a Critic agent to the roster
```

Scripts must be run from the repo root: all paths (`skills/`, `synthetic-data/`, `.*_id` files, `outputs/`) are relative to the current directory.

## Architecture

- **State lives in dotfiles at the repo root**, not in a database: `.specialist_ids.json` (key -> agent id), `.coordinator_id`, `.environment_id`, `.skill_ids.json`, `.last_session_id`. Deleting them does not delete the remote agents/environment/skills; re-running `create_*` creates duplicates remotely.
- **Specialists** (`create_specialists.py`): the `SPECIALISTS` list is the single source of truth for roster, system prompts and models (Sonnet for pricing/legal/technical, Haiku for competitive). The dict key (`pricing`, `legal`, `technical_fit`, `competitive`) is reused by other scripts.
- **Skills** (`skills/<name>/SKILL.md`, YAML frontmatter `name` + `description`): `upload_skills.py` maps skill dir -> specialist key through `SKILL_TO_SPECIALIST`, uploads via the Skills API (reusing an existing skill by unique `display_title`), then attaches it with `agents.update(version=...)`. `technical_fit` has no skill: it relies on `product-overview.md` passed in the user message.
- **Coordinator** (`create_coordinator.py`): `multiagent={"type": "coordinator", "agents": [...]}` built from `.specialist_ids.json`; the system prompt hardcodes the roster names and the "delegate to ALL FOUR in parallel" flow. Adding a specialist means updating both the roster and this prompt.
- **Run** (`run_deal_desk.py`): inlines the RFP, `past-wins.json` and `product-overview.md` into one `user.message`, streams session events (`session.thread_created`, `agent.thread_message_sent/received`, ...) until `session.status_idle`, then downloads every session file via `files.list(scope_id=session.id)` into `outputs/`.
- Agent updates use optimistic concurrency: `agents.update` needs the current `version` from `agents.retrieve`.
- In a multi-agent session all agents share one sandbox/filesystem, and sub-agent threads persist across turns (can be re-called with context).

## Gotchas

- The README is out of sync with the scripts: it omits `setup_environment.py` (required for `.environment_id`), refers to a `03-specialist-swarm/` folder, and says the output is `outputs/proposal-response.docx` (the real filename is whatever the agents produce).
- Only `create_*` and the stretch script set the beta header explicitly; other scripts use a bare `Anthropic()` and `client.beta.*`.
- The coordinator prompt mentions a "BTS branding skill" and the docx skill, but no script uploads or attaches either.
- Model IDs are hardcoded in the scripts; check they are still valid before running.
- Synthetic content (USD prices, fictional "BTS-Synthetic" company, Acme Corp RFP) is demo data, not Ippon data.
- The machine's C: drive is nearly full (~10 MB free at last check); writes can fail with `ENOSPC`.
