# Pilot review — 16 October 2026

The 100,002-decision pilot completed 5,098 training games. Its frozen final checkpoint was evaluated in 2,400 additional local games. No model weights changed during evaluation; the checkpoint SHA-256 still matches the evaluation manifest.

| Opponent | Wins / 400 | Score | 95% paired interval |
| --- | --- | --- | --- |
| Random legal orders | 316 | 79.00% | 74.75%–83.00% |
| Maximum base power | 106 | 26.50% | 22.00%–31.25% |
| Public-type-aware heuristic | 59 | 14.75% | 11.25%–18.50% |
| Untrained recurrent network | 322 | 80.50% | 76.50%–84.50% |
| Oldest retained snapshot (game 4800) | 153 | 38.25% | 33.25%–43.50% |
| Latest retained snapshot (game 5050) | 193 | 48.25% | 42.75%–53.75% |

There were zero simulator errors in this evaluation. Each comparison used 200 validation-team games and 200 previously withheld test-team games, arranged into 200 seat-swapped matchup pairs. The intervals resample those pairs. Repeated team use and the generated starter corpus limit broader metagame claims.

## Findings

The pilot beats random play and the untrained network, but loses heavily to two simple attack heuristics. It also loses to the oldest retained snapshot, so self-play can regress or cycle. The latest retained snapshot is statistically competitive with the final checkpoint. These are comparisons on this fixed corpus; they do not establish a ladder rating.

The starter corpus uses legal Champions random-doubles sets rather than expert VGC teams. The actor hashes literal state/action tokens instead of receiving a rich numerical mechanics representation. Its current behavior is a bootstrap baseline, not a high-level VGC player.

## External benchmark attempt

The user authorized up to three sequential direct challenges to mikumiku37. Login succeeded, but Showdown then reported that the connection IP was proxy-locked and disconnected it. One challenge attempt was reserved/sent; zero battles began, and the remaining attempts were not sent. This is an external service block, not a loss or an estimate of the opponent's strength.

After the user reported disabling the proxy route, the same local client reconnected and verified that Showdown reported an unrestricted user group. The two remaining authorized challenges were accepted and completed as normal losses, with no unavailable-choice errors or timeouts. The live record is 0–2; the earlier blocked attempt is not counted as a loss. The three-attempt budget is exhausted and the client stopped. See [the external evaluation report](../artifacts/live-mikumiku37/report.md) for transcripts, room links and latency measurements.

The live client records blocks explicitly and requires an affirmative server check before resuming after a user-reported network fix. It does not change network routes, accounts or proxies. Local per-session artifacts remain in artifacts/live-mikumiku37.

## Next development priorities

1. Preserve this checkpoint and evaluation as a baseline. Do not simply extend this training run and assume a higher decision count produces competitive strength.
2. Add explicit mechanics features: numerical HP/stats, known typing, own moves, targeting relations, speed-control state, and explicit unknown fields. Audit partner-targeted attacks; some are valid strategies, so distinguish intended combinations from accidental friendly fire.
3. Train against both heuristics and a wider historical/exploiter pool. Retain snapshots across the whole run, not just its final few hundred games.
4. Build a diverse, legally validated competitive-team corpus and version fresh holdouts. The current test teams have now been inspected; using their scores to tune future models makes them validation data, not a fresh final test.
5. Re-run a frozen comparison after those changes, then use small external challenge batches as an additional check. The mikumiku37 matchup should not become the sole selection or training target.

Full split-by-split results: [offline evaluation report](../artifacts/evaluation/report.md). Controls and methodology: [evaluation guide](EVALUATION.md).
