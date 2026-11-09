# Frozen comparison, 4–5 November 2026

The requested process compares three frozen policies: the final stage-five checkpoint (16,406,612 aggregate requests), the development-selected stage-five champion (11,318,420 requests), and the preserved stage-four baseline. It performs no optimizer updates and uses only local Showdown simulations.

It is scheduled to **pause at 08:30 HKT on Thursday, 5 November 2026**. This is a persistent, one-time pause requiring a later manual resume. The supervisor and Python process remain alive while paused; Node simulator processes are released. Completed results are committed individually to SQLite. Any interrupted games are replayed deterministically after resumption, without duplicating completed results.

## Controls

From the project directory:

```powershell
.\compare.ps1 status
.\compare.ps1 pause
.\compare.ps1 resume
.\compare.ps1 stop
```

Use **`.\compare.ps1 resume`** to resume tomorrow. The old scheduled time will not immediately pause it again. `stop` exits the worker and supervisor while retaining all results. If the PC or process has been restarted, `start` restores the comparison from its ledger and preserves a saved pause; `resume` explicitly releases that pause.

The comparison uses its own controls. `pipeline.ps1` continues to address training, whose previous authorization ended on 2 November; no training run has been restarted by this comparison request.

## Design

The unchanged test split contains 38 teams kept out of stage-five training and checkpoint selection. This comparison consumes that holdout for evaluating the three already chosen checkpoints. Every cycle of 19 fixtures includes each of the 38 teams once.

For each fixture, every one of the three model pairings plays four games: both team assignments, each in both player seats. All pairings and legs share the fixture's simulator seed. Policy sampling uses deterministic per-game random generators, so a resumed job is reproducible independently of worker scheduling. Twelve games per fixture produce balanced comparisons across the three pairings. Stage four receives its exact original encoder; stage five receives its corrected encoder. Both use their original checkpoint weights without fitting or calibration.

Pairwise scores include only completed four-leg groups. Wins score 1, ties 0.5 and losses 0. Incomplete groups stay in the ledger and are completed later. The approximate 95% interval clusters the four legs within a fixture. Teams are reused, so these intervals concern the fixed test pool rather than all possible teams or live ladder Elo. Interim reports are descriptive; there is no automatic promotion or sequential significance claim.

When a legal-looking order reveals previously hidden trapping or a similar mechanic, the simulator supplies a corrected player request. The evaluator restores recurrent memory to before the rejected order and selects again from that public request. These retries are counted. Request-limit truncations and repeated technical failures remain explicitly unscored; they are not counted as wins or draws.

## Progress and hardware

The run lives in `artifacts/compare5-20261104/`:

- `status.json` and `supervisor.json`: live state and hardware readings.
- `report.md` and `report.json`: current balanced pairwise results, refreshed every 30 seconds and on pause/stop.
- `results.sqlite3`: durable individual game results and continuation cursor.
- `manifest.json`: exact checkpoint, corpus and source fingerprints.
- `scheduled-pause.json`: persistent latch preventing an overdue schedule from overriding manual resumption.
- `models/`: read-only, byte-identical copies of the three checkpoints.

The one-shot Windows task is `VGC-Bot-Comparison-20261104`. It owns a hidden waiting wrapper and supervisor independently of the desktop app. There is no repeating or reboot trigger. It keeps the system awake while permitting display sleep and recovers from up to 12 process failures without clearing a pause.

Hardware settings retain the existing 320 W NVIDIA cap, GPU pause at 78°C / resume at 72°C, 12 GiB Torch VRAM budget, 2 GiB free VRAM reserve, 4 GiB free RAM reserve, 26 GiB Windows job memory cap, 90% aggregate CPU cap, 90% CPU affinity, below-normal priority, 90% GPU work/rest duty and 20 GiB disk reserve. Up to 12 simultaneous local games are used, with fewer workers when RAM headroom is limited. Pauses release simulator processes and unused GPU buffers.

Verification includes deterministic and balanced fixtures, durable result recovery without duplication, one-time scheduled pause behavior, preservation of explicit stops, and unscored bounded failures. A separate short GPU integration run tests a real scheduled pause with the process alive, manual resumption after the deadline, unchanged checkpoint files and zero optimizer updates. Its evidence is retained separately under `artifacts/compare5-runtime-verification/`.
