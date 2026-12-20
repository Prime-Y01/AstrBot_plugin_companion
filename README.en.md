# 予其真实 · 伴侣引擎 (Companion Engine)

Give an AstrBot character a daily routine, energy, emotions and relationship history. The engine tracks interests and milestones, can remember statements from the owner's private chats, and can bring relevant memories and current state into replies. The dashboard includes a memory map, activity controls, isolated simulation and a sandbox. For the current installable version, see the [latest release](https://github.com/Prime-Y01/AstrBot_plugin_companion/releases/latest).

**Using other plugins?** If another memory plugin already handles recall (your own, a community plugin, or any other), turn off `memory_enabled` and `chat_memory` here and set `memory_backend` to `none` to avoid duplicate writes and injections. If another plugin supplies character state to replies, turn off `state_inject_enabled`. To display compatible existing state files, select `source_mode=external` and set `external_data_dir`. Companion evaluates when to reach out; message delivery and its management UI require a separate proactive messaging plugin. Turn off `proactive_enabled` here if that plugin also decides when to send.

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

## Today thread / proactive (built in, opt-in, sends nothing)

Two optional adapters ship with the package. The plugin itself never calls them,
so they are off by default: no state written, no message sent.

- **Today thread** (`engine/thread.py`) — collects thoughts / chats / diary into one
  line per day: the same text is kept once per 24h, at most 40 items, cleared when
  the day changes. State lives in `today_thread.json` under your data directory
  (omit `store` and it uses the package's own `data/`; inside a bot, pass
  `Store(plugin_data)`).
- **Proactive decision** (`engine/proactive.py`) — four injectable providers
  (`loops_provider`, `reminders_provider`, `ambient_provider`, `thread_provider`),
  a rolling 24h cap (`daily_cap`, default 1), same-reason 24h de-duplication and a
  quiet window. It returns `{"reason_type", "reason", "text"}` or `None` and never
  sends: delivering the message is up to the host.

```python
from engine.thread import TodayThread
from engine.proactive import Proactive

line = TodayThread(store).today_line()                       # "今天：..."
hit = Proactive(store, loops_provider=my_loops).evaluate()   # dict or None
if hit:
    await send(hit["text"])                                  # the host sends
```

`store` is whatever state store your bot already has (`Store(data_dir)`).

Disable: simply do not call it, pass `enabled=False`, or write
`{"enabled": false}` to `proactive/config.json` in the data directory.

## Persona templates (v0.5)

Set identity, backstory and voice in AstrBot’s persona settings. Six JSON files under `templates/persona/` configure Companion’s display and daily-life mechanics.

| File | Controls |
|---|---|
| `example.json` | name, third-person pronoun, gender (**empty = unspecified**), speaking style |
| `emotion.json` | which feelings exist, how fast they fade, triggers, how to soothe |
| `relation.json` | what counts as a promise, what a broken one costs, sulk rounds, making up |
| `body.json` | the daily timetable (when to sleep, eat and what to do), energy curve, optional cycle module (**off by default**), sickness |
| `proactive.json` | switch, daily cap, quiet hours, minimum score, same-topic window |
| `hobbies.json` | long-running projects, steps, resuming after interruption |

The default tables ship with the plugin. Edit the five effective tables field by field in the administrator-only Templates page in AstrBot (including the daily timetable in `body.schedule`); saving validates, backs up and hot-reloads them. A manual copy under `plugin_data/astrbot_plugin_companion/persona/` also takes priority over the packaged defaults. Field reference: [docs/templates.md](docs/templates.md);
wiring proactive sending: [docs/proactive.md](docs/proactive.md).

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

## Roadmap

| Feature | Status |
|---|---|
| Today thread (thoughts / chats / diary in one line) | **open source** — `engine/thread.py` |
| Proactive decision (four reason types + limits) | **open source** — `engine/proactive.py`; decides only, the host sends |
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
python -m unittest discover -s tests -v   # 40/40
```

## License

MIT. See [LICENSE](LICENSE).
