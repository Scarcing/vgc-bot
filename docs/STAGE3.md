# Stage three: momentum and switching

The live stage-two policy had legal voluntary-switch orders available but made none in its three-game benchmark. The stage-two damage teacher scored switches at zero and rewarded immediate attacks, which biased its curriculum. Stage three changes the learning setup before spending the longer training window.

## Changes

- A 256-unit recurrent policy embeds the old 128-unit weights. The old scorer's behavior within an action class is preserved initially; new units receive small inputs so they can learn. Separate probability allocation for zero, one or two voluntary hard switches prevents attack/target combinations from diluting switch probability. Forced replacements and preview remain ordinary single-class choices.
- Public-history features track stat stages, Encore/Taunt/Disable, revealed moves and abilities, weather, terrain, screens and Tailwind/Trick Room. Switch candidates get approximate incoming-pressure, offensive-matchup, stat-reset, regeneration and Intimidate features. Public-species priors estimate unknown foe stats/moves; the actual unrevealed set is never read. The tactical teacher can choose a switch, pivot, defensive action or attack depending on that approximation.
- PPO uses generalized advantage estimation, 32-step recurrent blocks with up to eight burn-in decisions, value clipping, gradient clipping, an approximate-KL update stop and a learning-rate schedule across the authorized wall-clock window. A small public-health potential supplies transition credit. Its differences telescope, including zero terminal potential, so there is no reward just for switching or cycling.
- The first 100,000 aggregate requests use tactical imitation, then the opponent mix is 40% current self-play, 25% retained stage-three opponents, 10% frozen stage two, 20% tactical teacher and 5% type-aware attacker. The auxiliary teacher loss fades out over two million decisions. Training remains local; rated games are frozen evaluations.

These are approximations and training hypotheses, not proof that every switch label is the best play. Tests include a bad Encore-locked matchup where switching helps and a favorable attacking matchup where it does not. Switching frequency is a diagnostic, not a target or an extrinsic reward.

Pre-launch verification passed 33 Python tests and six Node suites. Teacher and GAE/PPO updates changed model weights with finite gradients in the update tests. An additional 64-game local tactical-policy stress check completed without simulator errors; its longest game used 82 requests, and it selected 75 voluntary hard-switch orders and 21 pivot orders. These are curriculum/engine checks, not a win-rate claim for the untrained stage-three policy.

References: [generalized advantage estimation](https://arxiv.org/abs/1506.02438) and [potential-based shaping](https://people.eecs.berkeley.edu/~russell/papers/icml99-shaping.pdf). The shaping implementation is tested for its discounted telescoping property; this does not establish convergence of nonstationary self-play.

## Expanded teams

The importer downloaded 444 additional public Poképastes from the user's team library, at two rate-limited concurrent requests. The complete source cache contains 558 unique exports, with no download failures. After deduplication and M-C validation, 548 complete teams remain: 472 train, 38 validation, 38 test, covering 225 connected species-family components. Six incompatible/incomplete exports were rejected; source metadata, original spreads, hashes and exclusions are retained in `data/stage3-sources` and `data/curated-stage3`.

Families sharing at least five base species remain together. The new validation/test components contain no team sharing five base species with any stage-two team. The consumed old validation/test teams can now be development/training examples; they are not advertised as fresh holdouts. The new test pool stays unused during training and checkpoint selection. Original Champions stat points are preserved as exported.

## Window, load and controls

The authorized window runs from **16 October 2026 16:55 HKT to 20 October 2026 06:00 HKT (GMT+8)**, extended at the user's request. Setup time is included, and the trainer stops and checkpoints at the fixed deadline, including if it is paused. The large decision/game ceilings are secondary safety bounds. It requests automatic-system-sleep inhibition only while running and permits the display to sleep; it restores that thread request on exit. Manual sleep, shutdown or reboot still interrupts it. `start` resumes compatible checkpoints within the same deadline.

The deadline extension used a stopped-run configuration migration, with originals and an audit in `artifacts/stage3/migrations/deadline-20261020-0600-gmt8`. Only `window_end_unix` and its configuration fingerprints changed; every other saved field, including model, optimizer and random states, was checked for exact equality. Training source hashes, hardware limits and the twelve-game rated evaluation allowance remain unchanged. The learning-rate schedule uses the extended wall-clock window.

```powershell
.\pipeline.ps1 start
.\pipeline.ps1 status
.\pipeline.ps1 pause
.\pipeline.ps1 resume
.\pipeline.ps1 stop
```

The default entry point is now stage four. To use the historical commands above for this run, add `-Profile stage3`, or use `stage3.ps1` directly. The stage-three training window has expired. Use `-Profile stage2` or `-Profile pilot` for preserved earlier runs.

The configured maximum is 16 parallel local battles, with adaptive startup/scale-up based on available RAM. `active_parallel_battles` reports the effective count. NumPy float32 rollout arrays reduce host memory without changing the tensors used by the actor. The process uses a verified 90% aggregate CPU ceiling, 21 of 24 logical CPUs, four Torch CPU threads, below-normal priority and a 26 GiB process-tree committed-memory cap. It preserves at least 4 GiB available system RAM and 2 GiB free VRAM; Torch's allocator cap is 12 GiB. Resource pressure pauses computation and recovers automatically. It does not close other applications.

The **320 W driver power cap**, **78 C software pause**, **72 C resume**, one-second monitoring and 90% work/rest pacing are unchanged. The card does not expose a driver temperature target, so short overshoot is possible. Removing/raising the power cap or losing monitoring pauses training. The driver power cap remains applied when the program exits.

Every 5,000 aggregate requests a checkpoint is published, with four full versions retained. Up to 32 historical opponents are spaced across training. Metrics rotate at 100 MiB. Every 100,000 requests a 160-game validation diagnostic checks stage two, the tactical teacher, type-aware and maximum-power baselines, reporting hard switches, pivot moves and heuristic switch-opportunity handling. The best validation-scoring candidate is retained as `champion.pt`; it is selected on development data, not the test holdout. Final high-confidence evaluation is still needed after training.

Artifacts are in `artifacts/stage3`: heartbeat/fallback status, checkpoints, `metrics.jsonl`, `best-validation.json`, `champion.pt`, `validation-latest.json`, league files, per-worker simulator logs and console/error logs. Source, encoding, simulator and corpus fingerprints protect resume compatibility. Interrupted batches are discarded; pause within the same process retains their state.

## Small rated evaluation batches

The user explicitly authorized small rated ladder evaluation batches on `babayagarte`. Three serial M-C rated games are scheduled after validation at window hours 4, 24, 48 and 68: at most twelve searches/games over the window. A durable ledger reserves each batch before launching it. Search failures and infrastructure aborts do not expand that allowance. Local rollout workers close and optimizer work pauses during the external batch. It uses a frozen copy of the best validation checkpoint and the complete curated Riopaser team for continuity with the previous benchmark.

Only the local Node executable makes the direct Showdown connection. It searches the requested rated format, rejects open sheets, enables the normal battle timer and verifies an unrestricted account group before searching. It does not send challenges or chat. Ladder opponents may be human or automated; no assumption about that is made. Service restrictions disable subsequent external batches while local training continues. There is no proxy/account switching or automatic evasion. A batch is limited to three searches and twenty minutes, and cannot start near/after the training deadline.

For unattended login, the password is stored encrypted by Windows Credential Manager under the user-scoped target `vgc-bot/Showdown/babayagarte`. Project files and logs contain no password or login assertion. To remove it, run `.venv\Scripts\python.exe -m vgc_pipeline.credential_store delete`. Check availability without displaying it with `... credential_store check`. Removing it prevents later automatic logins but does not stop local training.

The search transport is tested using a fake server for serial search limits, unfamiliar opponent verification, request IDs, preview/move/replacement feature parity and clock-message invariance. A live read-only login check confirmed an unrestricted connection without sending a search or challenge. Per-batch reports, transcripts, rating updates, decisions and freeze checks are stored in `artifacts/stage3/ladder-hour-*`; `ladder-schedule.json` records outcomes. Small batches cannot by themselves establish a stable ladder rating or reliable best-play explanations.

## Remaining constraints

At setup, an Aniimo game was using about 5.5 GiB RAM plus GPU resources. The verification trainer correctly paused below the 4 GiB RAM reserve. Other applications must free enough memory for progress; the trainer will wait rather than violate that guard. The same Python 3.15/PyTorch CUDA interpreter-shutdown workaround used in stage two is retained after orderly checkpoint/worker cleanup.

The teacher approximates damage, pressure and public-state effects. It does not solve the hidden-information game, model every ability/move interaction or prove a momentum gain. The new policy and curriculum need empirical validation, including actual voluntary-switch decisions and win-rate comparisons, before being called a stronger player.
