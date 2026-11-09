# Mechanics, public-information beliefs and overnight ladder evaluation

Implemented for the 29–30 October 2026 evaluation window. This is a frozen Stage 4 policy with an **experimental, versioned decision correction**, not a retrained neural network or a proven strength improvement. The original trained encoders and checkpoint are unchanged.

## Move types

`tools/mechanics_v5.cjs` resolves move types using callbacks from the pinned Champions Dex. Covered abilities are Pixilate, Aerilate, Dragonize, Refrigerate, Galvanize, Normalize and Liquid Voice. The callbacks preserve conversion exceptions and the engine's conversion power multiplier. Known Gastro Acid and Neutralizing Gas suppression are considered.

Dynamic moves covered include Weather Ball, Terrain Pulse, Revelation Dance, Judgment, Multi-Attack, Techno Blast, Natural Gift, Aura Wheel, Ivy Cudgel, Raging Bull and the non-Tera behavior of Tera Blast. The resolver uses known weather, terrain, groundedness, form and own item data. An unsupported move-type callback is flagged in the audit rather than treated as verified coverage. This is not a claim that every battle mechanic or interaction is implemented.

`tools/tactics_v5.cjs` is a separate copy of the earlier tactical scorer. It applies resolved types/power to its approximate damage and matchup estimates, recognizes public type-change events, and considers recharge and Special Attack-drop costs. It is not an exact damage calculator or a multi-turn search engine. The frozen neural model still receives its original features. Its action probabilities are adjusted using the bounded difference between corrected and original tactical scores; both distributions are recorded. Team preview still uses the learned Stage 4 policy and is not replaced by a rollout search.

## Hidden information

The user-provided September 2026, 1760-weighted species usage table and its companion Smogon chaos JSON were downloaded to `data/usage/2026-09/`. `sources.json` records URLs, byte counts, hashes and fetch times. `priors.json` retains species usage, item, ability, spread and move aggregates.

`tools/beliefs_v5.cjs` constructs bounded, factorized item/ability/spread hypotheses. These are approximate priors, not calibrated probabilities or a correlated six-Pokemon team model. Revealed items/abilities override guesses. Public move order supplies soft likelihood constraints on effective speed, using Champions stat-point/nature calculations, known boosts, paralysis, Tailwind, Trick Room, Scarf and relevant weather/terrain speed abilities. Ties remain possible. Unmodelled mechanisms retain a small likelihood rather than causing an unrevealed item to be declared certain.

Comparisons are skipped for differing priorities, variable-priority moves, possible priority-altering abilities, relevant activation events and turns with switches or speed-control changes. This deliberately discards ambiguous evidence. Constraints survive the next `turn` protocol event. Current expected effective speeds inform the corrected tactical risk calculation. Publicly unobservable opponent requests, actual private sets and RNG are never read.

Tests verify max-speed Jolly Annihilape at 156, strong Scarf evidence from moving before a known 169-speed reference in a clean same-priority comparison, retained ambiguity under Tailwind, and revealed-item precedence. They do not justify the unconditional statement that any Annihilape moving first must hold Scarf. Damage-based set inference, complete Choice-lock inference and fully calibrated joint hidden-set posteriors remain future work.

## Collection and evaluation

`tools/live_v5.cjs` preserves exact Stage 4 observation/action/class parity while adding a public-information correction sidecar. `vgc_pipeline/ladder_v5.py` performs CPU inference and rotates the three validated teams used in the pokefanx0 session. No optimizer is loaded and weights remain frozen. Gzip trajectory logs now include the complete actor request/observation, legal actions, previous recurrent state, value estimate, chosen action and both base-policy and corrected behavior probabilities. These logs must not be mistaken for ordinary on-policy samples from the unmodified Stage 4 network.

`vgc_pipeline/ladder_schedule5.py` runs two-hour play windows separated by 30-minute breaks, stopping by **30 October 2026, 08:00 HKT**. The first window started at approximately 17:53 on 29 October. The last ten minutes of each window admit no new searches, allowing the final game to finish. Each child has an independent hard cutoff; an exceptionally long game can be forfeited at a boundary and is recorded separately from normal competitive results. The final window is shortened to honor 08:00.

The schedule was launched through a one-time Windows Scheduled Task, `VGC-Bot-Ladder-20261029`, under the current user with limited privileges and **no recurring trigger**. It is independent of the chat app process. It inhibits automatic system sleep while the authorized window runs and allows display sleep. The source/configuration manifest, child supervisor and heartbeat/report timestamps provide auditability. A failed or ambiguous child stops further play pending inspection rather than blindly reconnecting into another game.

Live rules remain one battle at a time, a fresh random 5–15 second wait for preview/move/replacement requests, and timer activation after three seconds unless already on. Each process tree has a 4 GiB memory cap, 25% CPU ceiling, two Torch threads, below-normal priority and at least 4 GiB free system RAM. CPU inference performs no CUDA computation. The existing driver currently reports 360 W; the earlier attempt to restore 320 W was denied by the OS for insufficient administrator permissions. This evaluation does not change that driver setting. Temperature monitoring and reserves remain active.

Ordinary Showdown ladder search has no client option to exclude bots. The upstream matchmaker's bot exceptions concern suspect/tournament eligibility, not a general user-controlled filter; those modes are not impersonated. No automatic opponent-based forfeits are used. Known accounts `mikumiku37` and `ChampLabBot` are marked separately; others remain **unclassified**, not asserted human. The aggregate report separates known-bot and unclassified results.

## Controls and outputs

```powershell
.\ladder.ps1 status
.\ladder.ps1 pause
.\ladder.ps1 resume
.\ladder.ps1 stop
```

Pause finishes the active game and blocks further searches; stop cancels matchmaking and forfeits an active game. Schedule controls do not extend the hard cutoff. There is no automatic restart of an already-created schedule after an interruption.

`artifacts/ladder-20261029-overnight/report.md` aggregates per-block results. Each block contains its own report, battle links, player-visible transcript, timing audit, decisions, compressed trajectories, configuration, checkpoint/source/usage-prior fingerprints and exit integrity check. Dataset/model artifacts and credentials remain local and ignored by Git. No GitHub publication or public replay upload occurs automatically.

Validation passed before connecting: nine Python queue/report/supervision/schedule/correction tests; Node tests for type-changing mechanics and an independent actual-Champions-engine Pixilate interaction; public speed inference tests; and frozen feature parity, serial ladder-only play, delay/timer behavior and the independent deadline. Broader competitive validation is the purpose of this overnight run, not an already-established result.
