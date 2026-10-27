# Stage-two review — 16 October 2026

The run completed 1,000,085 aggregate training requests, 63,856 games and 31,694 optimizer updates. The final checkpoint and all recorded implementation fingerprints were verified. Training recorded zero simulator failures and 47 handled unavailable-choice events. The final rollout batch accounts for the 85-request budget overshoot.

The frozen evaluation completed 4,000 local games: 2,800 with the final policy and 1,200 with the original pilot as a matched reference. Every comparison used 400 games, split equally between curated validation and held-out teams, with seat-swapped pairs. There were zero evaluation errors. Model files, in-memory parameters and corpus fingerprints remained unchanged.

| Opponent | Final policy wins / 400 | Win rate | 95% paired interval |
| --- | --- | --- | --- |
| Random legal orders | 387 | 96.75% | 95.00–98.25% |
| Maximum-power baseline | 283 | 70.75% | 66.00–75.25% |
| Public-type-aware baseline | 207 | 51.75% | 46.50–57.25% |
| Original 100k pilot | 358 | 89.50% | 86.25–92.50% |
| Early stage-two snapshot, game 256 | 269 | 67.25% | 62.00–72.00% |
| Middle retained snapshot, game 33536 | 217 | 54.25% | 48.75–60.00% |
| Recent retained snapshot, game 63744 | 190 | 47.50% | 42.00–53.00% |

All scored games ended with a winner. On held-out teams alone, the final model won 97% against random, 73% against maximum power, 53% against the type-aware baseline and 92.5% against the original pilot.

## What improved

The original pilot was re-evaluated on exactly the same curated matchups to isolate model improvement from the change in team corpus. Its scores were 87.25% against random, 27.75% against maximum power and 14.50% against the type-aware baseline. The final model improved by 9.50, 43.00 and 37.25 percentage points respectively. The paired improvement intervals were all above zero: +6.25 to +13.00, +37.00 to +49.00 and +31.25 to +43.25 points.

The direct head-to-head win rate against the pilot also supports substantial progress. These are measured results on the curated pool; the earlier pilot evaluation used generated random-doubles teams and should not be treated as an identical benchmark.

## What remains unproven

The final policy is approximately even with the simple type-aware attack baseline. Its 95% interval includes 50%, and the held-out-only interval is 45.5–60.5%. It is also statistically close to the middle and recent snapshots. This suggests limited demonstrated progress in the later portion of training, although one fixed set of matchups cannot by itself prove a plateau or regression.

The evaluation supports a stronger experimental policy, but does not establish approximately 1700 ladder ability, tournament-level decisions or reliable best-play explanations. The baselines and historical snapshots were available during training. Repeated use of 26 validation and 13 test teams limits broad population claims; confidence intervals resample matchup pairs rather than independent team families. The test pool is now consumed and must not be presented as fresh after further tuning.

The next development work should diagnose tactical errors and strengthen the opponent/tactical-model setup. More decisions under an unchanged setup would need evidence of continued improvement. A live benchmark requires the stage-two encoding and curated team in the live adapter; this offline evaluation sent no challenges.

Full split results and paired comparisons: [evaluation report](../artifacts/stage2-evaluation/report.md). Reproducible method and controls: [evaluation guide](STAGE2_EVALUATION.md). Source hashes and final freeze checks are in the evaluation manifest and `integrity.json`.

## Three-game external check

At the user's request, the same final checkpoint then played three sequential closed-sheet M-C challenges against mikumiku37 using the curated MC463 Riopaser team and its complete published spreads. The record was **one win, two losses**: loss in six turns, win in four turns, loss in three turns. All three requests were accepted; the opponent queued two of them while its five slots were full. There were no unavailable-choice events, client errors or infrastructure aborts. File and in-memory policy fingerprints remained unchanged. The client stopped after exactly three completed games.

This is one small external matchup sample, not a ladder-rating measurement. Local transcripts, decisions, room links and integrity checks are retained in the [live evaluation report](../artifacts/live-stage2-mikumiku37-20261016-01/report.md).
