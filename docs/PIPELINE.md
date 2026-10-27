# Running the local pipeline

The completed pilot below is preserved for reproducibility. Current controls use [stage four](STAGE4.md); `pipeline.ps1` defaults to that run. Add `-Profile pilot` to the commands below when inspecting/reproducing the original pilot, `-Profile stage2` for the completed second stage, or `-Profile stage3` for the previous run.

The executable pipeline is a **bootstrap self-play experiment**, separate from the eventual competitive system in DESIGN.md. It uses the exact Champions M-C Bo1 simulator, closed player views, bring-six/pick-four, legal joint orders including Mega Evolution, a compact recurrent policy, episodic clipped policy updates, and a small historical-opponent pool. It has no public-server login or ladder client.

Its first purpose is to establish that local training is correct, resumable, and comfortable to leave running. Its hashed request/event features and 128-state GRU are a smaller initial implementation than the planned entity Transformer. No playing-strength or 1700-rating claim is made. Human replay imitation, tournament-quality teams, calibrated explanations, broad exploiters, and strong statistical evaluation remain later milestones.

## Controls

Run these PowerShell commands from this project directory:

```powershell
.\pipeline.ps1 start
.\pipeline.ps1 status
.\pipeline.ps1 pause
.\pipeline.ps1 resume
.\pipeline.ps1 stop
```

`start` launches a hidden local process and restores the latest compatible checkpoint. `pause` writes a request; the process acknowledges it as `paused`, saves a checkpoint at the next safe computation boundary, and releases unused CUDA cache. `resume` wakes an existing paused process. Use `start` after a process has stopped or after restarting Windows. `stop` saves and exits at a safe boundary. Check `status` for acknowledgment and a fresh heartbeat; issuing a command alone does not prove it has been handled. PID visibility may be restricted inside the Codex command sandbox, so a fresh heartbeat is more useful there than a PID lookup.

For a foreground run, use `.venv\Scripts\python.exe -u -m vgc_pipeline run`. Ctrl-C requests a checkpoint and clean stop. Checkpoints preserve model, optimizer, RNG states, league files, corpus identity and completed update counts. Restarting discards an unfinished battle; it does not pretend to recover a live simulator state. A pause within the same process keeps that battle in memory. Checkpoint/schema/config/simulator mismatches refuse resume instead of silently changing the experiment.

Run ` .\pipeline.ps1 validate -Games 1000` only while the pipeline is stopped. A process lock prevents duplicate workers. Validation plays local random games; it does not train the model.

## Resource guardrails

The values in `configs/pipeline.json` are applied as follows:

| Guardrail | Initial setting | Enforcement |
| --- | --- | --- |
| Aggregate CPU ceiling | 60% of the machine | Windows Job Object hard CPU-rate cap inherited by simulator children |
| CPU affinity | 75% of available logical CPUs | Process affinity inherited by children; below-normal priority; two PyTorch CPU threads |
| Pipeline memory ceiling | 20 GiB committed memory | Windows Job Object limit across the process tree |
| System RAM reserve | 6 GiB available | Monitor automatically pauses new work below the threshold |
| PyTorch VRAM budget | 10 GiB | PyTorch caching allocator cap; CUDA context and other libraries are outside that allocator |
| GPU reserve | 3 GiB free on device 0 | Device-wide monitoring automatically pauses work under pressure |
| GPU pacing | 65% work duty | Synchronized work followed by proportional rest; **not a hard utilization/power cap** |
| Disk reserve | 20 GiB free | Automatically pauses under disk pressure |
| Simulator heap | 2 GiB | Node V8 heap cap, inside the aggregate memory limit |
| Retention | Four full checkpoints, six league snapshots | Old files removed after publishing new checkpoints; bounded metrics rotation |

Memory/disk/monitor-pressure pauses recover automatically when the reserve returns. A user pause stays paused until `resume`. Telemetry polls every two seconds; brief spikes between samples are possible. The hard memory ceiling is a last resort: an abrupt allocation failure can end the process, in which case use the most recent saved checkpoint. The process fails closed if Windows cannot apply the hard limits or monitoring cannot initialize. It never changes GPU clocks, power limits or system-wide settings.

These limits leave room for a browser but cannot reserve RAM/VRAM against unrelated applications. Currently allocated policy tensors remain resident while paused; the small model consumes little memory. A stop exits and frees the CUDA context completely.

## Progress and files

- `artifacts/pipeline/status.json`: atomic heartbeat, stage, games, decisions, optimizer updates, loss, latest order, evaluation, resource measurements and limits.
- `artifacts/pipeline/status-fallback.json`: alternate heartbeat when a Windows file viewer temporarily prevents replacing the main status file. The status command chooses the newer copy. Progress publication retries file locks and cannot abort training; checkpoint publication remains required for safe recovery.
- `artifacts/pipeline/metrics.jsonl`: per-game outcomes and update statistics; rotated when the configured size is reached.
- `artifacts/pipeline/console.log` and `error.log`: background process output.
- `artifacts/pipeline/latest.json` and `checkpoint-*.pt`: atomic resume checkpoint selection and full state.
- `artifacts/pipeline/league-*.pt`: frozen historical opponents.
- `artifacts/pipeline/corpus.json`: 64 training teams, 16 validation teams, and 16 untouched test teams.

The initial corpus is generated from Showdown's Champions random-doubles sets, adjusted to level 50 and repaired for duplicate held items, then validated under M-C. Whole six-species combinations are unique across splits. This is a starter corpus, not an expert VGC dataset or a guarantee against all near-team-family overlap. Validation uses a small 12-game random-opponent diagnostic every 100 training games; it cannot establish competitive skill. Test teams are reserved for later evaluation.

The initial run stops automatically after **100,000 aggregate training decision requests** (including frozen-opponent turns), or 10,000 training games, whichever comes first. The final battle may slightly exceed the decision budget. It reports `pilot_complete` and awaits inspection before any larger budget is configured. Evaluation decisions are counted separately from the training decision budget.

## Learning validity and limits

The policy receives only its own request and its channel-filtered events. Timestamp/UI messages are excluded from features. Candidate orders are generated from that request; the code never asks the omniscient simulator which strategic choice is correct. Observations and choices are checked against changes to unrevealed opponent items/RNG at preview. A larger privacy audit over midgame states, pending orders, all hidden fields and every special mechanic is still required before calling the system reliable.

Some hidden effects can make a seemingly allowed choice unavailable, for example a previously unknown trapping ability. The bridge consumes Showdown's corrected request and completes the battle, while discarding that entire battle's policy trajectory. It counts these separately from invalid-command failures. Unexpected errors discard trajectories; three consecutive simulation failures stop the run. There is no fallback action trained under an unrelated action probability.

Updates use terminal rewards and a value baseline, clipped policy ratios, gradient clipping, and 32-decision recurrent blocks. Stored rollout hidden states initialize each block; there is no burn-in yet. Trajectories are bounded to 600 requests per game. Exceeding that limit is a discarded trajectory, not a fabricated win/loss. This intentionally small implementation must be benchmarked and extended before long competitive training runs.

## Verified runtime

Python 3.15.0, PyTorch 2.14.1+cu130, NumPy 2.5.4, psutil 7.2.2 and Node 22.18.0. The project `.venv` uses its own NumPy/psutil and inherits the already-installed PyTorch from the base Python. This avoids a second multi-GB installation; it also means changing the base torch installation affects this environment. Record and revalidate changes before resuming. Executable paths are explicit because the current shell's Windows Store/nvm aliases were not usable.

The Showdown source is pinned at `3a766f2cfb5e51c1e428cfe87d0dba91a8f01640`. Its own MIT license remains in `vendor/pokemon-showdown/LICENSE`; dependencies retain their licenses in `node_modules`. The current transport directly uses Showdown's `BattleStream` and `getPlayerStreams`; poke-env is a reference for later live integration and is not a runtime dependency of this bootstrap.
