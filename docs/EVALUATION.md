# Frozen checkpoint evaluation

Run `.\evaluate.ps1 status` to inspect the offline evaluation. The other commands are `start`, `pause`, `resume` and `stop`. Evaluation has its own controls and output directory, and takes the training run lock so it cannot run alongside training. It inherits the pipeline's hard CPU/RAM limits, allocator cap, GPU pacing and system-memory reserve checks.

The first schedule contains 2,400 games: 400 each against random play, maximum base power, a public-type-aware attack heuristic, a randomly initialized network, the oldest retained league snapshot, and the newest retained league snapshot. Each comparison contains 200 validation-pool games and 200 test-pool games. Team pairs and battle seeds are fixed before games begin; each matchup is played with the learner on both sides and its team follows it when sides swap. Sampling remains categorical, as during training.

There is no optimizer, weight update or imitation of the opponent during evaluation. The training checkpoint and corpus hashes are recorded in `artifacts/evaluation/manifest.json`; game outcomes are appended to `games.jsonl`, allowing interruption/restart without repeating completed jobs. Infrastructure errors are recorded without assigning a loss. The report includes bootstrap intervals over complete seat-swapped pairs; repeated use of the same small team pool limits claims about the whole metagame.

Read `artifacts/evaluation/report.md` for results. Random and untrained opponents are sanity checks. The heuristics are stronger diagnostics, but neither is an expert VGC agent. Their previews and forced replacements are random; the type-aware heuristic uses only the current player's request and the opponent's publicly revealed species/types. It does not inspect hidden items, sets, exact stats or selected backline.

The retained historical checkpoints cover the last few hundred games of the pilot, so they test recent cross-play rather than improvement over the full training run. The untrained network supplies an initial-policy control. The test teams are generated starter teams, not a tournament-quality team corpus. They are now used for evaluation and must not be folded into future training without replacing the held-out benchmark.

## mikumiku37 external benchmark

The user authorized up to **three direct challenge requests**, sequentially, with no ladder searches. `configs/evaluation.json` fixes the target and format. The transport enforces one active challenge/battle and a maximum of three outgoing requests per process; a persistent session ledger reserves each attempt before sending, so restarting cannot issue an additional three.

The public [M-C ladder](https://pokemonshowdown.com/ladder/gen9championsvgc2026regmc) lists `mikumiku37`. Its author announcement is linked at [Smogon](https://www.smogon.com/forums/threads/mikumiku37-a-self-play-vgc-bot-reached-1-on-the-vgc-reg-m-c-ladder.3789199/), but the research tool received HTTP 403 for that page. The claimed historical #1/1800–1900 peak and operational limits are user-provided context, not independently verified measurements from our tests.

The live adapter uses the official Showdown login/challenge protocol and the same request/event encoder and candidate-order logic as local training. It strips transport-only request fields and normalizes the acting account's display name to the learner name seen during training. Actual seat IDs, Pokémon, events and available choices are preserved. It rejects open sheets and refuses unexpected formats, other opponent accounts and concurrent games. Recurrent memory resets at each Bo1 battle.

The session waits up to 120 seconds for acceptance, cancels an unanswered challenge, and waits at least 60 seconds between requests. Busy/unaccepted challenges do not count as losses. No unsolicited chat is sent. Credentials are passed only in process memory via environment/stdin and never saved in code, manifests or logs. There is no registration, ladder search, or automatic public replay upload.

The test uses three preselected, legally validated teams from the starter test pool; they are not expert tournament teams. Therefore results mix policy skill, team quality and matchup effects. The checkpoint remains frozen. A handful of wins or losses against one bot cannot be translated into a Showdown Elo estimate.

Artifacts live in `artifacts/live-mikumiku37/`: `session.json` records attempts/results, per-room `.log` files contain the player's visible battle transcript, and `*-decisions.jsonl` files record the submitted choices and inference latency. No assertion or password is logged. Public battle-room URLs can identify played games; local logs are retained even when the server room expires.

The command ` .venv\Scripts\python.exe -m vgc_pipeline.live status` is read-only. Starting a live session requires runtime credentials and acquires the same run lock. Pause between battles by stopping the session; pausing an active timed game is not supported. Infrastructure/resource failures during an active battle forfeit and are explicitly recorded as aborted tests, rather than treated as evidence of playing strength.

If Showdown reports a proxy/IP connection restriction, the session is marked `blocked_external` and retries stop. A known block is checked before prompting for a password or connecting again. It requires resolving the connection restriction through the normal service/network process; the adapter never changes proxies, rotates addresses, switches accounts or tries to evade the block.

After a user-reported network fix, `--recheck-connection` permits a single normal connection check with the same endpoint and account. Before sending any challenge, the client queries its own server-reported user group and requires an unrestricted result. A successful check archives the prior block without resetting the challenge budget. A restricted or unconfirmed result stops the session without sending another challenge.
