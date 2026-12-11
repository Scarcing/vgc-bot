# VGC bot — local self-play pipeline

Design for a locally trained, generalist Pokémon Champions Regulation M-C bot: closed team sheets, best of one, bring six / choose four. The eventual targets are approximately 1700 on the matching Showdown ladder and evidence-based turn explanations.

**Current comparison (4 November 2026):** the final stage-five policy, saved best stage-five policy and preserved stage-four baseline are being compared with frozen weights on the 38-team test pool. The process will **pause at 08:30 HKT on Thursday, 5 November**, retain results, and wait for manual resumption using `.\compare.ps1 resume`. Use `.\compare.ps1 status` for progress. See [comparison controls and method](docs/COMPARISON_20261104.md). The previous training run ended on 2 November and has not been restarted.

**Completed training window (30 October–2 November 2026):** a separate corrected-input stage-five learner is supervised through **2 November, 08:00 HKT**, with the final stage-four checkpoint preserved byte-for-byte as its frozen baseline. It adds trainable mechanics/belief inputs, tactical starts and full-battle outcome preview supervision. Setup verification passed 14 Python tests plus mechanics checks and 128 real local integration battles. The NVIDIA 320 W cap was restored and verified after launch. Training completed at its scheduled 2 November deadline. See [stage-five setup, controls and verification](docs/STAGE5_20261030.md). `pipeline.ps1` now defaults to stage five; use `-Profile stage4` for the historical run.

**Status (27 October 2026):** stage-four training finished at its scheduled 26 October, 06:00 GMT+8 deadline: 20,117,901 aggregate decisions, 14,512,211 learner decisions and 1,075,352 completed local battles. Its frozen final checkpoint then recorded 3–4 against mikumiku37 and 4–3 in rated ladder games before the live runner stopped unexpectedly. One additional game has an unverified result. Competitive strength and the 1700 target remain unvalidated. See the [live evaluation and recovery notes](docs/STAGE4_LIVE_20261026.md).

**Training update:** the 100k-decision pilot and 2,400-game frozen evaluation are complete. Two direct challenges against mikumiku37 finished as losses. That initial session's three-attempt batch is complete; it is not a lifetime opponent limit. Stage two adds curated tournament teams with complete spreads, structured features, batched simulations and a baseline-to-self-play curriculum. See [stage-two controls and limits](docs/STAGE2.md) and the [pilot review](docs/PILOT_REVIEW.md).

**Stage-two result:** training finished at 1,000,085 decisions. A 4,000-game frozen evaluation completed without errors: the final policy won 89.5% head-to-head against the original pilot, 70.75% against maximum power and 51.75% against the type-aware baseline. Competitive ladder strength remains unvalidated. See the [stage-two review](docs/STAGE2_REVIEW.md).

Three subsequent serial challenges against mikumiku37 using the curated Riopaser team finished **1–2**, with unchanged weights and no client errors. See the [live evaluation report](artifacts/live-stage2-mikumiku37-20261016-01/report.md).

**Historical run controls:** the [stage-four self-play window](docs/STAGE4_WINDOW_20261024.md) and the 26 October live evaluation window have ended. Their configurations retain expired absolute deadlines; do not treat `start` as authorization for a new window. `pipeline.ps1 -Profile stage4` controls that completed training window, and `live-stage4.ps1 status` reports the interrupted live session. Resource settings remain 320 W / 78°C pause / 72°C resume with RAM/CPU/VRAM reserves. See the [stage-four implementation](docs/STAGE4.md) for the model and separate offline search/preview tools.

## Repository setup

See [GitHub setup and local-only files](docs/GITHUB.md). Source code, configurations, tests, research fixtures and documentation are versioned. Checkpoints, datasets, generated reports, credentials, virtual environments and the upstream simulator checkout stay local; cloning this repository alone does not restore a trained bot. The configuration files describe this workstation and historical runs and need review on a different computer.

- [Run, monitor, pause and resume the pipeline](docs/PIPELINE.md)
- [Frozen evaluation and bounded external benchmark](docs/EVALUATION.md)
- [Stage-two frozen evaluation on curated teams](docs/STAGE2_EVALUATION.md)

- [Architecture and training design](docs/DESIGN.md)
- [Implementation milestones and acceptance criteria](docs/IMPLEMENTATION.md)
- [Local environment findings](docs/LOCAL_ENVIRONMENT.md)
- [Proposed starting configuration](configs/local.json)
- [Upstream research revisions](research/sources.json)

The design uses Showdown as the mechanics authority, poke-env as the protocol interface, and VGC-Bench as the main training reference. Its open-sheet assumptions need explicit changes for this project. p0 supplies an additional Champions-specific reference. The chosen scope is general play across many teams, including teams withheld from training; automated team building is a separate future feature.

## Run the local checks

Python 3.11+ is enough for these checks; they have no third-party dependencies:

```powershell
python tools/preflight.py validate
python tools/preflight.py doctor
python tools/preflight.py budget --decisions-per-second 100
```

Use a real Python executable if `python` resolves to the Windows Store alias. `doctor` returns exit code 1 when training prerequisites are missing. Add `--cuda-smoke` to execute a small GPU forward/backward pass after installing a compatible PyTorch build. `budget` is arithmetic using a supplied **measured** throughput, not a speed prediction for this PC. Both seats' actionable decision requests count toward that throughput.

`configs/local.json` contains the longer-term design inputs. The implemented bootstrap consumes `configs/pipeline.json`. The preflight checks do not install software, download models, contact Showdown, or read account credentials. Use the project `.venv\Scripts\python.exe` when running them.

## Account configuration for the live adapter

The current live adapter reads its Showdown password from the user-scoped Windows Credential Manager and passes it to the local Node transport only at runtime. Historical adapters also support runtime prompts or environment variables. Credentials are not committed to this repository.

Training and evaluation run against loopback-only local simulators. Live play is a separate, bounded evaluation stage after the offline gates pass.

## Open-sheet BO3 transfer (20 November 2026)

`configs/stage6-20261120.json` initializes a separate model from the immutable
Stage 5 Final checkpoint. The first 2 million aggregate actor decisions train
open-sheet individual games; subsequent batches train complete first-to-two-win
sets. Teams stay fixed within a set, selections may change each game, and the
learner retains recurrent memory and player-filtered history between games.
Opponent moves, abilities and initial items are public; exact stats, spreads and
the current game's selected four remain hidden. Existing public speed-order
inference carries across games. All model parameters can update.

Windows task `VGC-Bot-Stage6-20261120` runs the local supervisor independently of
Codex and retries at Windows logon. The authorized window pauses at **23 November
2026, 09:00 HKT**, retaining policy, optimizer, counters and random state for
manual continuation. Deadline pausing releases simulator and GPU resources;
`paused_deadline` is a resumable state. Recovery never extends that deadline.
The existing 320 W GPU cap, 78/72 C thermal hysteresis, 26 GiB job-memory limit,
90% CPU cap, 12 GiB Torch VRAM budget and system reserves remain enforced.
A reset driver power cap causes a resource pause until 320 W is restored.

```powershell
.\stage6.ps1 status
.\stage6.ps1 pause
.\stage6.ps1 resume
# After the original window expires, supply a newly authorized deadline:
# .\stage6.ps1 resume -Until '2026-11-25T09:00:00+08:00'
```

Progress and checkpoints are under `artifacts/stage6-20261120/`; `status.json`
contains phase, decisions, optimizer updates, BO3 set count and hardware telemetry.
The 472/38/38 training/validation/test team split is preserved. Periodic small
development checks use full BO3 sets against frozen Stage 5 Final through a naive
OTS adapter; they do not establish ladder strength. This run makes no public
Showdown connections. The historical live client remains a separate CTS client.

## M-D v1 feasibility profiles (8 December 2026)

The new simulator is isolated in `vendor/pokemon-showdown-md-v1`, pinned to
Showdown commit `20923d4372e949f82e4ab10fd94eb45238ecf42d`. The historical M-C
simulator and checkpoints are preserved. The updated engine implements the
December balance changes and M-D roster, items and learnsets. Regression checks
cover Rock Slide's 95% accuracy/20% flinch rate, Commander, Stalwart against
Substitute, and Flash Fire's boost across Mega Evolution.

Two profiles are prepared and explicitly paused, with zero training updates:

| Profile | Rules | M-C weight initialization |
|---|---|---|
| `configs/md-v1-cts.json` | Closed sheets, BO1 | Stage 5 Final |
| `configs/md-v1-ots.json` | Open sheets, BO3 | Final Stage 6 checkpoint from 24 November |

The user requested **CTS first**, and no training until a further instruction.
Preparation creates no scheduled task or automatic training window. Explicit
resume requires a new deadline; OTS requires CTS to have trained first. A shared
training lock prevents both versions consuming the workstation simultaneously.
The existing hardware caps and reserves remain in force.

The 7 December public Tinkatool snapshot contains 171 full-spread M-D teams; all
passed M-D validation. Another 24 M-C teams were selected by the Stage 5 Final
pilot's historical win score in saved, balanced offline comparisons (at least
100 games each). These are historical selection scores, not M-D strength claims.
The shared corpus has 155 training teams (131 M-D/24 M-C), 20 validation teams and
20 untouched test teams. Five-of-six species near-clones remain within one
split. Sampling assigns 75% of training probability to M-D teams and 25% to the
selected M-C teams. Hidden-spread priors use training-team publications only.

```powershell
.\md-v1.ps1 status -Mode cts
.\md-v1.ps1 status -Mode ots
# Only after explicit user authorization, including a new deadline:
# .\md-v1.ps1 resume -Mode cts -Until 'YYYY-MM-DDTHH:MM:SS+08:00'
.\md-v1.ps1 pause -Mode cts
```

Both profiles default to a bounded one-million-decision feasibility budget.
When authorized, all matching policy parameters can update with a fresh
optimizer. Tactical teacher losses are disabled for this transition; the
tactical sidecar remains an approximation. The experiment makes no public
Showdown connections or ladder-strength claims. Successful engine and inference
checks establish readiness to test, not playing strength.

## CTS World Cup continuation (9 December 2026)

The active CTS profile is now `configs/md-v1-cts-worldcup-20261209.json`, routed
by `configs/md-v1-active.json`. The original CTS run and pending OTS profile stay
intact. Training resumes the 5,721,111-decision CTS checkpoint and its Adam/RNG
state in a separate artifact directory; local and cumulative progress are both
reported. The authorized deadline is **10 December 2026, 09:00 HKT**, followed by
a resumable checkpointed pause. Hardware guardrails are unchanged.

`data/md-v1-worldcup-20261209` assigns the 411 World Cup teams to **291 training,
40 validation and 80 final-test teams**. Connected groups sharing five species
stay within one split. Both holdouts are independent of the original M-D corpus;
the final-test families also exclude five-species overlap with the known older
M-C training corpora listed in the split report. Prior validation/test pools are
historical checks for this continuation, rather than untouched holdouts.

The combined training pool has **446 teams**: 291 World Cup, 131 prior M-D library,
and 24 selected M-C teams, sampled with **50% / 35% / 15%** probability. Priors are
rebuilt using only that training pool. The supplied generated World Cup spreads
remain fixed audited draws for this stage; they are not player-confirmed values.

Routine evaluation uses the 40 validation teams on a fixed **160-game**, four-leg
team/seat-balanced schedule every 250,000 decisions, against the frozen
pre-continuation M-D CTS checkpoint. The best development checkpoint is retained
separately. The final 80-team test pool is reserved for a later frozen comparison;
it is not used for gradients, priors or checkpoint selection.

```powershell
.\md-v1.ps1 status -Mode cts
.\md-v1.ps1 pause -Mode cts
```

Artifact directory: `artifacts/md-v1-cts-worldcup-20261209/`.
