# Stage-four training window: 24–26 October 2026

Authorized continuous local training ends **26 October 2026 at 06:00 GMT+8 (Hong Kong)**, Unix deadline `1792965600`. The model and supervisor both receive this fixed deadline. Pause, restart and crash recovery do not extend it. The controller refuses to start after the deadline, requests a final checkpoint/stop at the deadline, and limits crash recovery to eight restarts with increasing backoff. Automatic system sleep is inhibited while the run is active; the display can sleep. Manual shutdown, reboot or termination of the supervisor still interrupts the run.

## What is being trained

This is prolonged outcome-driven PPO self-play for the stage-four attention model: team preview, coordinated battle actions and state value. It continues the existing pilot's **20,118 aggregate actor requests and 516 optimizer updates**, retaining the full policy, optimizer, RNG and counters. The warmup is not reset. The separate preview-only experimental fit is not promoted into this run.

The opponents are the current policy, retained historical versions, the frozen stage-three champion and a small tactical-policy share. Both sides use the existing 472 validated M-C training teams. No public ladder searches or challenges are enabled. Search remains a separate offline first-turn prototype; this run trains the policy/value foundation that broader search will need.

## Throughput and evaluation

- Up to **16 parallel local battles**, increased from eight; startup adapts to available RAM.
- **32 recurrent sequences per optimizer minibatch**, increased from eight. Model architecture, PPO objective, legal actions and all hardware guardrails are unchanged.
- Development evaluation every **100,000 additional aggregate requests**, with **160 games**, replacing the pilot's 80 games every 10,000 requests. This reduces evaluation overhead while increasing each sample. The seed changes; teams remain reused development validation, not a fresh final test.
- Checkpoints every 5,000 requests, with four retained; historical league retention remains 32. Snapshots are sampled with performance weighting.
- A 100-million-request / 10-million-game ceiling is a secondary safety bound. The authorized wall-clock deadline is expected to stop the run first. The existing decision-based learning-rate schedule uses the expanded ceiling; it does not promise a particular number of decisions or a ladder rating.

The next assessment is independent checkpoint comparison, preview/threat-response review and then appropriately authorized live evaluation. Higher switch frequency alone is not a success metric.

## Hardware controls, unchanged

320 W NVIDIA driver power cap; software pause at 78°C and resume at 72°C; one-second resource polling; 26 GiB job memory cap; at least 4 GiB available system RAM; 12 GiB Torch allocator budget and at least 2 GiB free VRAM; 90% aggregate CPU limit, 21 logical CPUs and below-normal priority. Resource pauses recover automatically when reserves/temperature return. These software temperature checks are not a hardware thermal ceiling.

## Controls and artifacts

`pipeline.ps1` and `stage4.ps1` now default to this window:

```powershell
.\pipeline.ps1 status
.\pipeline.ps1 pause
.\pipeline.ps1 resume
.\pipeline.ps1 stop
```

Stopping checkpoints and exits; resuming wakes a paused active process. To restart a stopped process within the original authorized deadline:

```powershell
.\stage4.ps1 start
```

The run is in `artifacts/stage4-window-20261024`; configuration is `configs/stage4-window-20261024.json`. `status.json` is the trainer heartbeat; `supervisor.json` records the fixed deadline, recovery attempts and state. Status display uses fresh heartbeats and supervisor state because a restricted shell can lack visibility of an otherwise healthy trainer PID. Errors are retained in `error.log` and `supervisor-error.log`.

`preparation.json` records exact equality of every non-configuration checkpoint field at migration and unchanged source/hardware limits. Original pilot and prepared short-continuation artifacts remain intact. The window controller's source SHA is included in the fingerprinted configuration; original training source files are unchanged.

For the previous short pilot explicitly use `-Config configs/stage4.json`; for the prepared 15-minute profile use `-Config configs/stage4-continuation.json`. Neither is the default active run now.
