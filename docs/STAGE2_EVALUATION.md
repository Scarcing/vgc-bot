# Frozen evaluation after one million decisions

The stage-two run ended at 1,000,085 aggregate training requests over 63,856 games and 31,694 optimizer updates. Its final checkpoint is `artifacts/stage2/checkpoint-00063856-00031694.pt`, SHA-256 `a7177879d443508a400f19c28567f1b12c83868f09b12d51f7f1bf6b32e448d1`. The count slightly exceeds the budget because the last rollout batch completes before stopping. Training recorded zero simulator failures and 47 handled unavailable-choice events.

This independent evaluation constructs no optimizer, disables gradients for all models and verifies model-file, in-memory-parameter and corpus hashes again at completion. The simulator revision and original training encoder fingerprints must match. It takes an exclusive lock on the training directory so training cannot run at the same time.

The final policy plays 400 games against each of seven opponents: random, maximum-power, public-type-aware heuristic, the original 100k pilot, stage-two game 256, the retained snapshot nearest the middle of training and the most recent retained snapshot. The original pilot also plays 400 games against each of the first three baselines on identical curated matchups. Total: 4,000 games.

Each opponent's 400 games contain 100 seat-swapped matchup pairs from the 26-team validation pool and 100 pairs from the previously held-out 13-team test pool. Both games retain the learner's selected team and opponent's team while reversing seats. The matchup schedule and simulator seeds are shared across opponents and candidates. Independent per-seat/game seeds control policy sampling and baseline tie breaks; policies sample categorically as trained. The pilot receives the exact original 512-observation / 128-action feature prefix, while stage-two models receive the full structured encoding.

The report includes each split separately, 95% confidence intervals by bootstrap over complete seat-swapped matchup pairs, and paired stage-two-minus-pilot score differences on the three baselines. These intervals condition on the curated pool and repeated-team schedule; they are not a population-level guarantee across all VGC team families. Errors are recorded separately and excluded from scored games and complete bootstrap pairs. Three consecutive failed batches stop evaluation. Direct ally-targeted attacks are counted for audit; they are not all necessarily mistakes, and the metric excludes spread-move collateral damage.

The final held-out pool is consumed by this evaluation. Future model selection based on its results requires a fresh final holdout. Historical policies and attack baselines were also training opponents, so these results alone do not establish ladder rating or explanation reliability. This evaluator has no public-server login, challenges or ladder search.

## Controls and results

```powershell
.\evaluate.ps1 start
.\evaluate.ps1 status
.\evaluate.ps1 pause
.\evaluate.ps1 resume
.\evaluate.ps1 stop
```

The default is stage two; `-Profile pilot` accesses the preserved initial evaluation. A partially completed frozen evaluation resumes by result ID if its manifest matches exactly. The process lock prevents duplicate evaluation workers.

Artifacts are in `artifacts/stage2-evaluation`: `report.md`, `summary.json`, per-game `games.jsonl`, `manifest.json`, fixed `schedule.json`, progress `status.json`, logs and final `integrity.json`. `configs/stage2-evaluation.json` records the complete experiment. A separate 80-game smoke run first exercised every opponent role and same-pool pilot reference with unchanged weights.

The evaluation uses the same 85% aggregate CPU cap, 24 GiB committed RAM limit, 4 GiB available RAM reserve, 12 GiB Torch allocator budget and 2 GiB free VRAM reserve. NVIDIA's 320 W driver cap must remain applied. Temperature monitoring pauses at 78 C and resumes at 72 C; this is a software guard because the card does not expose a driver temperature target. All models and local simulator workers close before the installed CUDA runtime's explicit-exit workaround runs.
