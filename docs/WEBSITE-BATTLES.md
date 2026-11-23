# Tinkaton website battles

The Tinkatool `/tinkaton-bot` tab uses saved Poképaste text from device teams and
the signed-in user's My Teams. The website proxies `/session`, `/choice`, `/cancel`, `/log` and `/import` to a separate loopback service on port 3002. A random HttpOnly,
SameSite cookie identifies the browser's private battle. No account password or
Showdown login is involved. The simulator validates all submitted teams under the
pinned training version of Champions M-C; current website balance previews do not
change this version.

`tools/web_battle5.cjs` runs the pinned Showdown BattleStream with separate player
channels. Only the human's p1 request and public p1-channel events reach the
browser. Only the bot's p2 request and p2-channel history reach its feature encoder.
The omniscient and spectator streams are drained and discarded. Neither the bot's
packed team, team ID, hidden sets nor private request is exposed to the browser.
`vgc_pipeline/web_policy5.py` loads the exported frozen Stage 5 Final checkpoint,
verifies bundle hashes and performs CPU inference using one shared model. Each
active battle has its own recurrent memory, addressed by a server-generated ID;
replies are routed only to that battle's pending request. State is released when
the battle ends. Every battle randomly draws from the 472 unique training teams.
There are no updates to weights or training datasets.

Battles are CTS, best of one, bring four from six, with ordered leads. A legal
candidate list provides human move, target, switch and Mega choices. Refreshing
the page resumes the current battle through its cookie. Queued users need to keep
the tab open. Sessions and teams remain in memory and disappear on service
restart. Finished sessions expire after 15 minutes; inactive turns after three
minutes; total battle duration is limited to 45 minutes.

## Priority for primary website work

- A website-wide maximum of four active simulators sharing one CPU inference
  worker; at most four additional queued teams. Each browser session can hold
  one battle or queue entry. Queued battles start in order as slots become free.
- `tinkaton-battle.slice` caps the whole process tree at 50% of one CPU and 900 MB
  RAM, throttles memory above 700 MB, and forbids swap. On the current 2-vCPU,
  3.7-GB host this leaves at least 1.5 CPUs and roughly 2.8 GB outside the battle
  workload's hard limits (including OS and primary website operations).
- Nice 15, CPUWeight 10 and idle I/O scheduling give other work higher priority.
- New battles require at least 1.5 GB of available host memory and no active
  `tinkatool-daily`, `tinkatool-tournaments`, `tinkatool-tournaments-live` or
  `tinkatool-ladder` service. Existing battles continue under the hard limits.
- Primary refresh timers are preserved. The previous external Showdown player is
  disabled when installing this service so it does not consume a second model's
  memory. Discord Tinkaton runs independently.

Install the slice and `tinkaton-battle.service` from `deploy/`. It uses the existing
CPU-only Python venv and frozen serving bundle under `/opt/tinkatool-player/`.
No new public port is opened. Check `systemctl show tinkaton-battle.slice` for
actual resource limits, and `journalctl -u tinkaton-battle` for model readiness.

The battle interface uses a field panel, sequential left/right action selection
and a turn-grouped log. Weather and terrain are rendered from public events.
Move details and the human team’s current stats, ability, item and HP come from
the pinned simulator’s own-player request. Opponent tooltips contain only
publicly revealed information. Routine snapshots include the latest 600 protocol
lines; the complete in-memory log is available to its owner after the battle
finishes, with readable text and the player-visible protocol in the download.
Snapshots include a battle key and absolute log offsets so browser playback can
append events exactly once, catch up after a missed poll, and avoid replaying old
turns on refresh. Animations and replay viewing run entirely in the browser.

Field-effect timers are derived only from public events and the human player’s
known held items. Hidden opponent duration extenders are represented by a range;
counters decrease at the simulator’s public upkeep event and reset on renewal.
The lobby also accepts pasted team text or a strict HTTPS pokepast.es URL. Remote
imports have an eight-second timeout, a 100 KB response limit, no redirects and
a maximum of two concurrent imports. All imports pass the pinned format validator.

The six-Pokémon roster uses two rows of pixel icons. Own selection comes from
the own-player request; opponent selection markers use public switch/replace
events only, with extra caution around unrevealed Illusion users. Snowscape is
recognised as five-turn snow (or eight with Icy Rock). Log percentages use active
position HP baselines including Pain Split and position swaps; these calculations
are presentation only and do not change simulator damage or policy actions.

## Capacity measurement, 20 November 2026

The Lighthouse host has two vCPUs and 3,723 MiB RAM. With the normal services
running, available host memory was about 2,519 MiB. The production battle service
used about 340 MiB idle, with a previously observed peak of about 454 MiB.

A short isolated benchmark used the production simulator and frozen policy,
sharing one model between battles while keeping recurrent state separately for
each battle. It ran inside the existing battle slice with its aggregate half-core
CPU cap, with the production battle service briefly stopped and automatically
restarted. The main website, Discord and refresh schedules remained running.
Human choices were submitted immediately, up to eight decisions per battle;
there was no training or external Showdown connection.

| Simultaneous battles | Sampled process-tree peak RAM | Bot decisions sampled | 95th percentile decision round trip |
| --- | --- | --- | --- |
| 1 | 368 MiB | 7 | 0.27 s |
| 2 | 372 MiB | 11 | 0.80 s |
| 4 | 390 MiB | 23 | 1.20 s |
| 8 | 403 MiB | 53 | 2.70 s |

Model-loaded baseline was 347 MiB. The batches consumed approximately
0.14–0.20 CPU-seconds per bot decision including simulation and feature encoding,
so the reserved half-core supports roughly 2.5–3.6 bot decisions per second under
sustained load. RAM growth is small when the model is shared; loading a separate
model for every match would duplicate roughly 300–350 MiB per worker.

Four concurrent battles is now the enforced production maximum;
eight completed this short burst test but is not a proven sustained capacity.
These samples cover early turns, not full-length battles, long-lived logs or
peak primary refresh load. More simultaneous users increase inference queue
latency even before memory limits are reached. Production allows **four active
battles and four queued**, with per-battle policy state and request routing.
`tests/test_web_concurrency5.cjs` exercises four simultaneous complete matches,
the global cap, queue promotion, late replies, cleanup and worker failure.
`tests/test_web_policy5.py` verifies that interleaved matches retain separate
recurrent memory and replacement matches start with fresh memory. The primary-site
resource reservations and admission checks remain in place.

## Saved and shared replays

The website offers Watch replay, Save replay HTML, Share replay and the existing
text log download after a battle. Its lobby and `/tinkaton-bot/replay` can import
old text logs containing the Battle protocol section, replay JSON, or exported
HTML. Readable text alone cannot reconstruct the field. The HTML contains the
log, styles and player code; sprite images still load from their recorded URLs.

Playback supports play/pause, previous/next turn, a turn slider and playback
speed. Live battles use the same scene renderer for ordered move, HP, switch,
Mega and faint animations, with a skip button and reduced-motion support. The
simulator continues independently while controls wait for playback to catch up.

Sharing is explicit and creates an unlisted 96-bit random URL at
`/tinkaton-bot/replay/<id>`. No listing or automatic publishing is provided.
The website saves only normalized battle events: private requests, sent choices,
team sheets and chat are excluded, and exact HP is converted to percentages.
Replays and their events are escaped when rendered. Imported HTML is treated as
a data container; its scripts and markup are never executed by the importer.

Storage lives outside releases at `/var/lib/tinkatool/replays` in production,
configurable with `TINKATON_REPLAY_DIR`. Records survive website/battle restarts
and contain no account credentials or bot state. Local storage is ignored by Git.
Each normalized replay is limited to 1 MB and 50,000 lines. Storage is capped at
100 MiB and 1,000 files; reaching the cap rejects new shares without deleting
existing links, while HTML export remains available. Writes are serialized and
limited to five per browser owner per hour and 60 globally per hour. Existing
records have no automatic expiry. Replay reads need no battle cookie, inference
worker or battle slot; replay pages are marked noindex and suppress referrers.

Live playback uses Showdown-derived, type-colored move effects, projectile/beam
paths, contact hits and field shakes. The normal move stage lasts 1.8 seconds;
Slow/Normal/Fast buttons persist a browser-local preference. Successful Protect
variants display a shield on the protected Pokémon until upkeep. Inactive
Revival Blessing heals are matched by Pokémon identity and update bench/roster
state without touching active field HP. Stat bars sit above sprite regions;
roster icons scale with the field container. Idle polls preserve the native team
picker element. See the website repository's docs/ANIMATION-SOURCES.md for the
pinned CC0 move recipe attribution.

Battle presentation uses an independent background/terrain/weather/room stack.
Rain is static blue dashes, and Trick Room is a transparent pink grid room. A
random uint32 background seed is assigned once per battle and exported with logs
for consistent shared/HTML replay backgrounds. Damage does not animate the
sprite; an explicit faint flag removes it once at the faint event. The client
shows all six preview Pokémon standing in rows and uses a custom image listbox
for saved teams. These changes do not alter the four-battle limit or model.
