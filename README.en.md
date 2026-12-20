# 予其真实 · 伴侣引擎 (Companion Engine)

Give an AstrBot character a daily routine, energy, emotions and relationship history. The engine tracks interests and milestones, can remember statements from the owner's private chats, and can bring relevant memories and current state into replies. The dashboard includes a memory map, activity controls, isolated simulation and a sandbox. For the current installable version, see the [latest release](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases/latest).

**Using other plugins?** If another memory plugin already handles recall (your own, a community plugin, or any other), turn off `memory_enabled` and `chat_memory` here and set `memory_backend` to `none` to avoid duplicate writes and injections. If another plugin supplies character state to replies, turn off `state_inject_enabled`. To display compatible existing state files, select `source_mode=external` and set `external_data_dir`. Proactive private messages are built in and **off by default** (`proactive_enabled=false`): when enabled, Companion builds a reason from real local state, asks the AstrBot chat model for one short line and sends it itself through `context.send_message`. If another plugin should keep deciding when to reach out, leave `proactive_enabled` off.

---

## What it is

| Block | What you see |
|---|---|
| **Now** | Current activity, elapsed / remaining time, room, outfit, weather, energy, mood |
| **Emotion** | Seven emotions with cause and half-life; a 24h curve |
| **Today** | A timeline of small things she did today |
| **Growth** | Milestones ("first time …"), with dates |

Plus:

- **Memory star map** — a 3D view of her memory entries, searchable by text or tag;
- **Command drawer** — seven whitelisted commands (sleep / wake / eat / go out / water / praise / quiet);
- **Heartbeat** — every 60s she advances her schedule and consumes queued commands;
- **Owner DMs** (optional) — your messages update her activity, mood, today and memory.
- **Proactive private messages** (opt-in, off by default) — real-state reasons + one LLM line, sent through AstrBot; limits live in `proactive.json`.

## Install

### From a GitHub Release (recommended)

1. Download the plugin ZIP attached to the latest version from
   [Releases](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases).
2. In the AstrBot WebUI, open the plugin page (plugin manager / market depending
   on your version) → upload / install, and pick that zip.
3. Enable the plugin; demo data is written on first start.
4. Open the panel: `http://127.0.0.1:8766` (default; if the port is taken the
   plugin walks forward — check the startup log or the `/面板` reply for the real one) — or send `/面板` to the bot (admin
   only) to get the URL.
5. Tune it in the plugin config. Defaults: demo data **on**, port **8766**,
   heartbeat **60s**.

### Manual

1. Copy the whole `astrbot_plugin_companion/` folder into:

   ```
   AstrBot/data/plugins/astrbot_plugin_companion/
   ```

2. Restart AstrBot (or reload the plugin in the plugin manager).
3. Configure it as above.

Plugin data lives in `AstrBot/data/plugin_data/astrbot_plugin_companion/`.
To reset: stop the bot, delete that data directory. Do **not** delete AstrBot's own `data/` or any memory database.

## Two modes

| Mode | `source_mode` | What it does |
|---|---|---|
| **plugin** (default) | `plugin` | Uses the built-in engine. Self-contained: seed, tick, chat bridge. |
| **external** | `external` | Reads a state directory produced by your own bot; the panel only renders it. |

Point `data_dir` / `runtime_dir` / `external_data_dir` anywhere, or use the
environment variables `COMPANION_DATA_DIR` / `COMPANION_RUNTIME_DIR` /
`COMPANION_EXTERNAL_DATA_DIR`. Relative paths resolve against the plugin data dir.
No drive letters are baked into the package.

## Simulation (v0.3)

The panel has one **Simulate** page with two tabs:

| Tab | What it does |
|---|---|
| **Self-check** | Verifies she still runs: a fixed scenario against the demo world, PASS/FAIL only |
| **Lab** | Fast-forwards her: pick a preset, 1 / 3 / 7 days, optional seed, then read the report |

Six presets ship with the package: `daily`, `away3d`, `reunion`, `quarrel`, `sick`,
`preperiod`. Each of them starts from a small demo world — never from your data.

What makes it safe:

- **Fake clock** — `DSH_NOW` (Unix seconds or ISO) makes the state modules believe it
  is another moment, so three days pass in a few seconds;
- **Isolated run** — the world is copied into a temporary directory, stepped forward,
  reported, then deleted. The report states `isolated` and `prod_data_unchanged`;
- **One at a time** — a second run is refused (409) instead of racing the first.

The same run from the command line:

```bash
python sandbox/run.py --days 3 --preset quarrel
python sandbox/run.py --days 3 --json      # machine-readable report
python sandbox/run.py --days 3 --keep      # keep the temporary world for inspection
```

## Proactive private messages (built in, opt-in, really sends) / Today thread

Proactive private messages are part of the plugin — no separate proactive plugin is needed. They send **private messages only** and are off by default:

1. Turn on `proactive_enabled` (default `false`) in AstrBot's plugin config and reload the plugin.
2. Target: leave `proactive_target_umo` empty. The plugin automatically remembers the UMO of the owner's latest private chat in `proactive/owner_session.json`; it survives restarts and sending needs no event context. You may instead pin a private session with `platform_id:FriendMessage:session_id` (manual wins). Only `FriendMessage` UMOs are accepted; groups/malformed targets are recorded as `invalid_target` and never receive a message.
3. Model: leave `proactive_provider_id` empty to use AstrBot's current chat provider for the target session, or pin a provider id.
4. Limits live in the editable template `templates/persona/proactive.json`: `enabled` (packaged default `true`, still requires the plugin master switch), `daily_cap` (rolling 24h, default 1, 0 = stop), `quiet_hours` (default 23:30–08:00; `[]` or equal start/end disables), `min_score` (default 0.55), `same_topic_hours` (default 24). Saving hot-reloads on the next check.
5. `proactive_check_seconds` (default 120, minimum 10) is the check interval. `external` read-only mode never sends.

Each check (`engine/proactive_service.py`) passes gates first: master switch → target (missing / not private) → 15-minute failure backoff → template `enabled` / quiet hours / rolling 24h cap. It also stays quiet while sulking, while chatting with the owner (`with_owner`) and during deep rest (`deep`). A blocked check only records `last_blocked` in `proactive/runtime.json` and writes one throttled log line per reason (6h): no message, no model call, no chat error.

Reasons come only from real local records:

- `loops` — started (`step > 0`) but unfinished projects in `hobbies.json` (names come from the `hobbies.json` template);
- `reminders` — open promises in `relation.json` that are not yet due;
- `ambient` — current activity in `rhythm/state.json` + place in `now.json`, and `reality.json` weather no older than 6h;
- `thread` — today's (date-checked) `her_life.json` events/discovery and `today_thread.json` items.

With no usable record the result is `no_anchor` and the model is not called. The model receives the real fact (plus AstrBot's persona prompt when available) and is told to write one short spoken line without inventing details; output is cleaned to one line, at most 80 characters. Delivery is a real async `context.send_message(umo, MessageChain([Plain(text=...)]))`. Only a successful delivery calls `mark_sent` and spends the 24h quota. A model error, empty reply or send failure (`False` or exception) records `last_error`, `failure_count` and `retry_after` in `proactive/runtime.json`, backs off for 15 minutes and spends no quota.

State files: `proactive/runtime.json` (last check/action/blocked/sent/error reasons), `proactive/state.json` (pending/sent dedupe and quota), `proactive/owner_session.json` (automatic target). Disable with `proactive_enabled=false` (default) or template `enabled=false`; either one stops decisions, model calls and sending. The legacy runtime override `proactive/config.json` (if present) still overrides the engine's `enabled` / `daily_cap` / `quiet`.

**Today thread** (`engine/thread.py`) — collects thoughts / chats / diary into one line per day: the same text is kept once per 24h, at most 40 items, cleared when the day changes. State lives in `today_thread.json` under your data directory. The plugin does not call it automatically; it is a library adapter, while today's `her_life.json` events are used for proactive reasons.

**Proactive decision library** (`engine/proactive.py`) — still a pure decider (no sending, no business imports): four injectable providers, a rolling 24h cap (`daily_cap`), same-reason 24h de-duplication and a quiet window. The plugin's `engine/proactive_service.py` is the host that calls it.

```python
from engine.thread import TodayThread
from engine.proactive import Proactive

line = TodayThread(store).today_line()                       # "今天：..."
hit = Proactive(store, loops_provider=my_loops).evaluate()   # dict or None
if hit:
    await send(hit["text"])                                  # the host sends
```

`store` is whatever state store your bot already has (`Store(data_dir)`). The library's own disable options remain: do not call it, pass `enabled=False` (hard off), or write `{"enabled": false}` to `proactive/config.json`.

## Persona templates (v0.5)

Set identity, backstory and voice in AstrBot’s persona settings. Six editable JSON tables under `templates/persona/` configure Companion’s display and daily-life mechanics, including proactive private messages.

| File | Controls |
|---|---|
| `example.json` | display name and third-person pronoun |
| `emotion.json` | which feelings exist, how fast they fade, triggers, how to soothe |
| `relation.json` | what counts as a promise, what a broken one costs, sulk rounds, making up |
| `body.json` | a completely customisable activity timetable (any id/label/location, per-activity energy rates), optional body module, cycle and sickness |
| `proactive.json` | proactive private messages: switch, rolling 24h cap, quiet hours, minimum score, same-topic window |
| `hobbies.json` | long-running projects bound to any custom activity id, with steps and minutes per step |

The default tables ship with the plugin. Edit the six effective tables field by field in the administrator-only Templates page in AstrBot (including the daily timetable in `body.schedule` and `proactive.json`); saving validates, backs up and hot-reloads them. A manual copy under `plugin_data/astrbot_plugin_companion/persona/` also takes priority over the packaged defaults. Field reference: [docs/templates.md](docs/templates.md).

## Pick your modules (v0.6)

Everything is optional. Turn a module off and it stops running — no loading,
no judgement, no panel card:

| Key | When off |
|---|---|
| `emotion_enabled` | no feelings, no decay, no emotion card |
| `body_enabled` | energy stops moving, no cycle, no sickness |
| `relation_enabled` | no promises, no broken-promise handling, no sulk |
| `hobbies_enabled` | long-running projects stop advancing |
| `growth_enabled` | no "first time" milestones, no growth card |
| `panel_enabled` | the panel is not started |
| `memory_enabled` | automatic memory disabled |
| `proactive_enabled` | proactive loop off: no decisions, no model calls, no messages (default off) |

For built-in recall, choose `memory_backend=core` and enter one account ID in `owner_ids` in AstrBot’s plugin configuration. Save and reload. The memory map shows binding status, data source and last write. On upgrades, confirm ownership of an existing unlabelled database using `legacy_memory_owner_id`.

## Configuration

The full table is in [README.md](README.md) (Chinese). The keys you are most likely to touch:

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Panel + heartbeat |
| `demo_mode` | `true` | Write demo data on first start; turn off for a blank slate |
| `port` | `8766` | Listens on `127.0.0.1` only |
| `persona_name` / `owner_name` | template / `你` | Names shown on the panel (`her_name` still accepted) |
| `data_dir` | `""` | State directory; empty = plugin data dir |
| `source_mode` | `plugin` | `plugin` or `external` |
| `proactive_enabled` | `false` | Master switch for built-in proactive private messages |
| `proactive_target_umo` | `""` | Target private UMO; empty = auto-remember the owner's latest private chat |
| `proactive_provider_id` | `""` | Chat provider id for writing the line; empty = current provider for the target session |
| `proactive_check_seconds` | `120` | Proactive check interval in seconds (minimum 10) |

## Roadmap

| Feature | Status |
|---|---|
| Today thread (thoughts / chats / diary in one line) | **open source** — `engine/thread.py` |
| Proactive private messages (real-state reasons + one LLM line + real sending + template limits) | **open source and built in** — `engine/proactive.py` + `engine/proactive_service.py`; sends via `context.send_message`, off by default |
| Sandbox: fake clock, isolated run, scripted owner, panel page | **v0.3** |
| Emotion layers (short-term feeling / daily mood / long-term bond) | not yet — planned for a later release |
| Growth milestones | Completed hobby projects create dated character milestones. Explicit first experiences in chat are recorded with their own source. |
| Desktop widget (Windows) | not open source |
| Voice / TTS | bring your own TTS plugin |

## Boundaries

- No chat history, no memory database, no personal data ships with this package —
  everything on screen comes from demo fixtures or from your own bot;
- Nothing leaves your machine: the panel listens on `127.0.0.1` only;
- MIT licensed.

## Tests

```bash
python -m unittest discover -s tests -v   # includes test_proactive*.py (fake context/provider, no real QQ)
```

## License

MIT. See [LICENSE](LICENSE).
