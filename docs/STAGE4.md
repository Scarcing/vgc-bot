# Stage four: implementation and bounded pilot

Implemented on 20 October 2026. The local pilot finished; a [new continuous training window](STAGE4_WINDOW_20261024.md) is now active until 26 October 2026 at 06:00 GMT+8. This document records the original pilot. Existing stage-three policies and source fingerprints are preserved. The new policy is experimental and has not been used on Showdown.

## Working components

- **Typed attention policy:** 2,084,932 parameters; three attention layers, width 192. Inputs include twelve 160-feature Pokémon tokens, the existing public battle representation, revealed/unknown masks and a separate preview flag. Opposing unrevealed moves, items, spreads and selected reserves are not read from the real simulator state. Own sets are known. A dedicated head scores preview selections.
- **Preview matchup representation:** all six opposing species, physical versus special coverage, shared weaknesses and lead matchups. The 180 legal ordered-lead/bring-four actions remain available.
- **Candidate-aware switching:** class allocation compares embeddings of available joint actions/replacements. It no longer depends solely on the observation. Duplicate attack targets do not dilute the switch-class mass. Targets, Mega choices, coordinated switches and forced replacements retain legality masks.
- **Learning:** 5,000 aggregate requests of weak preview/tactical warmup, then terminal-reward GAE/PPO. Preview labels are no longer random. Auxiliary teaching fades out by 15,000 requests. The hand-scored tactical teacher is retained at low weight as a bootstrap, not a source of optimal actions. Environment rewards are win/loss/draw, with potential-shaping scale zero for this pilot; this is not yet an ablation proving terminal-only learning superior.
- **Teams and league:** 472 M-C training teams, shuffled team order, current-policy play and historical snapshots with performance-weighted sampling, plus the frozen stage-three champion and a small tactical-opponent share. Learner requests and aggregate actor requests are reported separately. Historical loading and checkpoint restoration were exercised in a separate 24-game restart check.
- **Finite supervision:** checkpoint compatibility checks, resource monitoring, pause/resume/stop and a local supervisor. The supervisor detects stale heartbeats and limits crash retries to three total child launches under the same absolute session deadline. Native crashes can resume the last completed optimizer checkpoint; stale heartbeat detection attempts a clean stop. It does not restart a completed pilot indefinitely.

## Pilot evidence

The pilot completed **20,118 aggregate requests**, **16,309 learner requests**, **936 training games**, **516 optimizer updates** and **160 development-validation games**, in about four minutes. There were zero simulator failures and four handled unavailable choices. Aggregate requests are not all gradient samples: frozen opponents and discarded interrupted trajectories must not be counted as learned experience.

The latest small validation scored 7/20 against stage three, 4/20 against the tactical teacher, 9/20 against the type-aware baseline and 12/20 against maximum power. These are reused development teams and only twenty games per opponent. The model is a novice, has not established superiority over stage three, and has not been promoted to live play. A higher voluntary-switch frequency alone is not a quality result.

On the public reconstructed Garchomp/Venusaur diagnostic, the latest policy assigns about 7.10% probability to voluntary switching. The old champion assigned about 0.0026% in the equivalent earlier diagnostic. This shows that switching is being considered, not that the new distribution is correct. The diagnostic uses a public training-team approximation, not mikumiku37's hidden sets.

Highest recorded training telemetry samples were 36°C and 72.14 W, with at least 6.63 GiB system RAM available in those samples. These are sampled observations, not guaranteed instantaneous maxima. The existing guardrails remain: 320 W driver cap, software pause at 78°C/resume at 72°C, 26 GiB process-job memory cap, 4 GiB free RAM, 12 GiB Torch allocator budget, 2 GiB free VRAM, 90% aggregate CPU cap, 21 logical CPUs and below-normal priority. The software temperature guard is not a hardware thermal ceiling.

Verification: **43 Python tests and ten Node suites passed**. A targeted search-isolation regression was added and rerun after a branch-sharing fault was found. Real GPU checks verified preview-head weight updates; a separate control check verified that pause freezes optimizer updates, resume advances them, and stop saves a checkpoint and exits cleanly. Supervisor tests cover a fixed restart deadline and bounded repeated-crash recovery.

## Qualitative guide information

Guides can help by becoming scenario requirements, weak labels and evaluation counterexamples. A numerical policy does not learn by being shown prose in this chat. The principle must affect its observations, examples or optimization loss.

The initial preview teacher operationalizes a small subset of [Team Preview](https://www.vgcguide.com/team-preview): coverage against the opposing six, lead exposure and whether support pieces contribute. [Switching](https://www.vgcguide.com/switching) motivates survival, future positioning and the cost to the replacement; it also motivates negative examples where attacking is better. [Cores and Modes](https://www.vgcguide.com/cores-and-modes) motivates combinations rather than isolated type advantages. Source attribution and short paraphrased principles are in `data/curriculum/guide-principles.json`; full articles were not copied into a dataset. Older-format mechanics and examples are not imported into M-C rules.

The preview teacher's cross-entropy loss really updated the new preview head in the GPU verification run. Later PPO uses battle outcomes. Guide-inspired labels remain approximate: they do not establish that a Ground move reliably answers every Archaludon set, or that a vulnerable Pokémon must always switch. Specific boards, plausible opposing replies and counterexamples are more useful than unconditional advice. This pilot does not establish that guide labels improve generalization; an independent ablation is still needed.

## Preview experiments and conservative fitting

`vgc_pipeline.preview_lab4` ran 60 frozen full battles: all fifteen four-Pokémon subsets, one policy-selected lead order per subset, four paired engine seeds and both seats, against training fixture MC451. The actor only saw its own request and public channel. The experiment completed without changing the policy. Results and wide Wilson intervals are in `artifacts/stage4-preview-lab/report.json`. Four games per selection and a novice opponent are exploratory labels, not an optimal-preview oracle.

`vgc_pipeline.preview_distill4` fitted only the preview head on the assessed alternatives. It used smoothed soft labels, reduced weight for the small sample, and a 0.01 KL cap against the starting distribution. Unassessed lead orders were not marked wrong. Six conservative steps were accepted; every battle scorer, gate, memory, value and attention parameter was checked unchanged. The candidate is at `artifacts/stage4-preview-fit-02/policy.pt`, with metadata alongside it. It remains **unpromoted** and is not the continuation checkpoint. The first fit's outputs are retained separately; its interpreter teardown failed, while the second invocation completed with a verified zero exit code using the existing explicit-exit runtime workaround.

## Search: working offline scope and limits

`vgc_pipeline.search4` uses `tools/search_v4.cjs` to draw legal opponent sets/reserves from training-corpus priors constrained by the public species and revealed information. It keeps single switches, double switches and Protect candidates available even when their policy mass is tiny. Showdown simulates joint action pairs with multiple RNG seeds; successor player-visible observations are evaluated by the frozen value network, and regret matching produces mixed strategies.

The verified wider run used four sampled worlds, six joint actions per side and eight chance samples per cell: 1,152 one-turn transitions in about 4.2 seconds on CPU. It reports matrix equilibrium gaps. Strategies are averaged across sampled determinizations; that is an approximate imperfect-information method, not a proof of an equilibrium of the complete battle. The value model and opponent beliefs are not yet calibrated.

Search currently supports **fresh turn-one move roots only**. Later roots and unsupported history states fail closed. It is not connected to PPO collection or the live client. A general public-history reconstructor, broader mechanics tests and live latency gates remain before deployment. Preview full-battle experiments are a separate tool.

The widened test exposed shared logs in Showdown's object serialization between counterfactual branches. Search now stores immutable serialized roots, so each branch receives independent state and logs. A regression verifies that intervening branches cannot change a repeated same-seed result. The initial pre-fix small-search report is retained as `research/stage4-search-pre-isolation-fix.json` and must not be used as valid search evidence. Current verified output is `research/stage4-search.json`. Training used independent BattleStreams and was not affected by this search-only issue.

## Controls and continuation

`pipeline.ps1` now defaults to the [active stage-four window](STAGE4_WINDOW_20261024.md). Earlier runs remain accessible with `-Profile stage3`, `-Profile stage2` or `-Profile pilot`. Use `stage4.ps1 -Config configs/stage4.json` to address the completed short pilot explicitly.

```powershell
.\pipeline.ps1 status
.\stage4.ps1 pause
.\stage4.ps1 resume
.\stage4.ps1 stop
.\.venv\Scripts\python.exe tools/verify_stage4.py
```

The initial pilot reached its decision cap. Starting it again is rejected with an explanation rather than silently doing no learning. A separate continuation has been prepared, **not started**, in `artifacts/stage4-training`, using `configs/stage4-continuation.json`. Its policy, optimizer, RNG and counters were verified exactly equal to the final pilot checkpoint; only run directory and run budgets/fingerprints changed. Hardware limits are unchanged. The learning-rate schedule will use the larger decision cap. The continuation keeps a 15-minute cap per invocation and a secondary 500,000 aggregate-request ceiling; it does not authorize an unattended multi-day run.

```powershell
# Prepared continuation, when deliberately started:
.\stage4.ps1 start -Config configs/stage4-continuation.json
.\stage4.ps1 status -Config configs/stage4-continuation.json
.\stage4.ps1 pause -Config configs/stage4-continuation.json
.\stage4.ps1 resume -Config configs/stage4-continuation.json
.\stage4.ps1 stop -Config configs/stage4-continuation.json
```

Source fingerprints reject changed implementations on resume. Do not edit the checkpoint or manifest to bypass that protection. A deliberate new-run migration should preserve the original and check state equality, as recorded in `artifacts/stage4-training/preparation.json`.

Evidence: `research/stage4-review.json`, `research/stage4-checks.json`, `research/stage4-controls.json`, `artifacts/stage4-pilot`, the preview-lab/fit reports and the search report. Remaining work includes longer local training with a new explicit duration, fresh promotion tests, guide/scenario ablations, general search reconstruction and throughput optimization. A custom accelerated simulator has not been implemented; Showdown remains the mechanics reference.
