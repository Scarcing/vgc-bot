# Curated-team training, stage two

Stage two uses eight local Showdown simulations with batched GPU inference and recurrent PPO updates. It adds explicit HP, own stats, visible typing, status, move properties and target relations to the original hash features. Unknown opponent stats, items, abilities and choices are not read from the simulator. The pilot's weights initialize matching parameters; newly added input weights start at zero. A fresh optimizer and independent run directory preserve the completed pilot.

The first 20,000 aggregate decision requests imitate the public-type-aware damage baseline on move turns. Preview and forced-switch requests receive no invented teacher labels. This is a simple mechanical curriculum, not expert human imitation. Training then samples 40% current self-play, 30% type-aware baseline, 10% maximum-power baseline and 20% historical-policy opponents. A small teacher auxiliary loss fades out by 200,000 decisions. Saved opponents are spaced across the run, retaining the oldest and newest anchors. The stage stops at one million aggregate requests, including fixed-opponent and teacher turns; evaluation requests are excluded.

## Coherent teams and spreads

The read-only import from the user's `vgc-lab` project collected 110 unique complete published M-C teams from its cached Poképastes. Each team has six explicit spreads, abilities, natures and four moves per Pokemon. M-C validation rejected incompatible exports; missing spreads were never filled with defaults. Level 50 is made explicit. Champions stores stat points in the export's `EVs` field: values are preserved as published, not multiplied into traditional 252-EV spreads.

The split contains 71 training, 26 validation and 13 held-out teams. Connected components of teams sharing at least five base species stay in one split. The test pool is not played during training. These family rules reduce near-team overlap but do not establish generalization across wholly new archetypes.

Sources, original export hashes, cached retrieval dates, titles and splits are recorded in `data/curated/corpus.json`. `data/curated/import-report.json` records exclusions. The import used the other project's existing cache; 444 spread-flagged library entries without a cache were not fetched. Species-usage sums from September's 1760 usage data help identify common compositions; the library does not provide measured whole-team usage frequency.

The selected future external benchmark team is MC463, Riopaser's Frankfurt champion team: [source Poképaste](https://pokepast.es/0e35fd9cd52d7552). Its full export and spreads are in `data/curated/benchmark-team.txt`; source metadata is in the adjacent JSON. The public Poképaste was checked again on 16 October. It belongs to validation, so using it as a familiar benchmark does not consume the test holdout. Training does not send live challenges. The old live adapter remains the preserved first-session pilot client and must be updated to the stage-two encoding and curated team before another external evaluation.

## Controls

```powershell
.\stage2.ps1 start
.\stage2.ps1 status
.\stage2.ps1 pause
.\stage2.ps1 resume
.\stage2.ps1 stop
```

The `pipeline.ps1` entry point now defaults to the newer stage four. Use `pipeline.ps1 status -Profile stage2` to inspect this completed stage, or `-Profile pilot` for the original pilot. `stage2.ps1` still controls this stage directly.

`start` resumes the latest compatible stage-two checkpoint. `resume` wakes a running paused process. Controls acknowledge through the heartbeat; progress publication tolerates transient Windows file locks. Each completed rollout batch is checkpointed. A stopped/restarted process discards in-progress simulator trajectories; pause within the same process retains them. Full checkpoints retain four versions, league snapshots retain 24, and metrics rotate at 100 MiB.

Files live under `artifacts/stage2`: `status.json` (or newer `status-fallback.json`), `console.log`, `error.log`, `metrics.jsonl`, `latest.json`, checkpoints and per-worker simulator logs. The decision rate is an aggregate request rate, not learner-only samples or a rating estimate. Initial small validation games are diagnostic only. Every 20,000 training requests, a frozen monitoring batch plays 32 games each against random, maximum-power and type-aware baselines on curated validation teams. A larger seat-paired final evaluation is still required before judging progress or deploying explanations.

## Higher resource profile

| Control | Stage two | Enforcement |
| --- | --- | --- |
| CPU | 85% ceiling, 21 of 24 logical CPUs | Verified aggregate Windows Job Object cap, affinity, below-normal priority; four Torch CPU threads |
| Process-tree committed RAM | 24 GiB | Windows Job Object hard cap |
| Available system RAM | At least 4 GiB | Pause on pressure, automatically recover |
| Torch allocator VRAM | 12 GiB | Allocator limit; contexts and other libraries are outside this budget |
| Free device VRAM | At least 2 GiB | Pause on pressure |
| GPU work duty | 90% | Work/rest pacing; does not imply 90% utilization |
| GPU power | 320 W | NVIDIA driver cap, applied and queried back on GPU 0; stock was 360 W |
| GPU temperature | Pause at 78 C, resume at 72 C | One-second telemetry plus checks at inference/update boundaries |
| Free disk | At least 20 GiB | Pause on pressure |

The RTX 5080 driver reports no supported GPU temperature target, so the temperature threshold is a **software cooling pause**, not an instantaneous hardware temperature ceiling. Brief overshoot is possible between samples or within a computation block. Monitoring failure pauses training. A missing/raised power cap also pauses training. Actual draw may be far below 320 W because this small model does not saturate the GPU.

Setting the power cap requires Windows administrator privileges. `tools/gpu-limits.ps1 -Watts 320` applies and verifies it without altering clocks or voltage. The setting is device-wide and remains after training stops; it may reset after a reboot or driver reset. To restore the observed stock limit, run `tools/gpu-limits.ps1 -Watts 360` as administrator. Stopping training does not silently restore the hotter power profile. [NVIDIA documents these controls](https://docs.nvidia.com/deploy/nvidia-smi/index.html).

## Verification and remaining limits

The original tests and additional batching, masking, privacy, spread/family separation, automatic-target Mega encoding, thermal hysteresis and driver-cap checks are run before launch. A separate `configs/stage2-verification.json` / `artifacts/stage2-verification` run exercises teacher updates, PPO updates, checkpoint restoration, historical opponents and evaluation without touching production weights. For local simulation stress checks, use `python -m vgc_pipeline.stage2 validate --config <separate-config> --batches 10`; always give it a separate run directory.

On this installed Python 3.15.0 / PyTorch 2.14.1+cu130 runtime, a standalone CUDA smoke program reproduced a native access violation during interpreter shutdown, after successful computation. The stage-two command explicitly checkpoints and closes workers, monitor and Windows Job Object, flushes output, then exits through the OS to avoid that faulty interpreter-finalization path. Failed runs retain nonzero exit status and their error heartbeat. This is a localized runtime workaround; no package installation was changed.

The model is still a compact experimental recurrent scorer, with terminal rewards, 32-step recurrence blocks initialized from rollout hidden states and no burn-in. The teacher does not understand full VGC plans, protective combinations or every damage mechanic. Structured typing/estimated effectiveness does not imply unrevealed abilities are known. Policy quality, calibration and explanations require further evaluation; increasing hardware ceilings and decision counts cannot establish a ladder rating.
