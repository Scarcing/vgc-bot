# Generalist closed-sheet VGC bot

Design date: 16 October 2026. Scope chosen by the user: general play across many teams.

## Objective and honest success criteria

Build a local program that learns to pilot legal six-Pokémon teams in Champions Regulation M-C best-of-one doubles, chooses its four and leads, and eventually competes near 1700 on the matching Showdown ladder. Once validated, it should explain its preferred joint action, plausible alternatives, and important uncertainty each decision.

1700 is a live evaluation target, not an output guaranteed by self-play or a local Elo score. Generalizing across teams and inferring hidden sets are substantial research challenges. This PC is a reasonable platform for compact-model experiments; required compute and achievable strength remain unmeasured. A generalist needs broader data and evaluation than a single-team specialist.

Generalist here means **piloting supplied teams**, including unseen teams. Team generation, optimization of spreads, and automated metagame team building are outside the first implementation. The program may select among supplied legal teams before queueing; it cannot select a different team after seeing an opponent's preview.

## Reuse decisions

| Project | Use | Required adaptation / limitation |
| --- | --- | --- |
| [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) | Authoritative mechanics, validator, local battle simulation | Pin a tested revision and use the Champions mod; plain Gen 9 is insufficient |
| [poke-env](https://github.com/hsahovic/poke-env) | Player connection and battle-event parsing | Verify Champions data, CTS handling, legal doubles orders and preview; compare its upstream API with VGC-Bench's fork |
| [VGC-Bench](https://github.com/cameronangliss/vgc-bench) | Main methodological and implementation reference for BC, population self-play and cross-play evaluation | Its replay pipeline uses open sheets; observations and dataset reconstruction need CTS changes. Respect its coupled dependency pins |
| [p0](https://github.com/akkshay0107/p0) | Secondary reference for Champions entity encoding, team corpora and sequential doubles decoding | Current README describes Bo3 OTS and POSIX training; no verified generalist 1700 result to inherit |

The [VGC-Bench paper](https://arxiv.org/abs/2506.10326) specifically studies team diversity and generalization. Use it as a benchmark reference, not evidence that this future system will reach a particular human ladder rating. Copying any upstream code requires preserving its license/attribution and tracking the exact revision. `research/sources.json` records observed references, not a tested installation lock.

## Format fidelity comes first

The current [format definition](https://github.com/smogon/pokemon-showdown/blob/master/config/formats.ts) identifies `gen9championsvgc2026regmc`, uses the `champions` mod, and distinguishes its separate Bo3 format. The best-of-one rules include optional Open Team Sheets; the [rule implementation](https://github.com/smogon/pokemon-showdown/blob/master/data/rulesets.ts) requests agreement. The bot must reject sharing; verify that behavior with a real two-client integration test.

For local training, use the same base M-C format, decline OTS on both seats, and enforce one game per episode. If using direct simulator streams, verify that no sheet reveal occurs and reject unexpected reveals before recording a rollout. Only if necessary, use a local derivative removing the optional OTS rule; prove all gameplay rules remain identical. Live ladder uses the public base ID without custom-rule suffixes.

The [Champions rules](https://github.com/smogon/pokemon-showdown/blob/master/data/mods/champions/rulesets.ts) and [scripts](https://github.com/smogon/pokemon-showdown/blob/master/data/mods/champions/scripts.ts) alter mechanics including stat calculation. Preserve exported Champions investment values and let Showdown calculate stats. Do not run ordinary Scarlet/Violet EV logic on Champions teams. M-C has Mega Evolution and no Terastallization in the inspected mod; encode the mechanics actually allowed by each request and pinned format.

Validate every imported team with Showdown. Fingerprint the resolved rule table, mod data and simulator commit in every corpus and checkpoint. A future upstream change to the live Champions mod requires revalidation; a stable format ID does not freeze its implementation.

## System architecture

```mermaid
flowchart LR
  T[Validated team corpus] --> S[Local Showdown workers]
  L[League snapshots] --> S
  S --> P[Player-specific protocol views]
  P --> O[Observation and belief builder]
  O --> I[Batched recurrent policy]
  I --> A[Legal joint orders]
  A --> S
  O --> R[Bounded rollout buffer]
  I --> R
  R --> U[GPU PPO learner]
  U --> L
  U --> E[Held-out evaluation]
  E --> C[Approved checkpoint]
  C --> B[Bounded live adapter]
  C --> X[Counterfactual explanation engine]
  O --> X
```

Separate simulator ground truth from player observations at the process/API boundary. The learner actor and critic receive the same information available to that seat; avoid a privileged critic initially to simplify leakage auditing. A debug recorder may retain full state, but it must never be an input to inference, belief updates, or action ranking.

Start with poke-env clients against a local server because it provides a comparable deployment path. Once correctness is proven, profile a direct BattleStream transport using [Showdown's simulator interface](https://github.com/smogon/pokemon-showdown/blob/master/sim/SIMULATOR.md). Its omniscient/debug output must not be confused with a player's stream. Optimize transport only when measurement identifies it as a bottleneck.

## Closed-sheet observation and beliefs

Maintain separate state for each seat:

- **Known:** its own full team and current request, public opposing preview species/details, revealed moves/items/abilities/forms, public HP information, statuses, boosts, weather, terrain, field/side effects and public turn history.
- **Unknown:** unrevealed opposing moves, held items, abilities, investment/nature, selected backline and the opponent's pending choices. Preserve unknown as an explicit token or distribution, never fill it with simulator truth.
- **Inferred:** weighted hypotheses about legal sets, likely selected four, speed ranges and roles. Keep their evidence and uncertainty separate from confirmed facts.

Use whatever HP precision the Champions player protocol actually reveals; do not assume classic percentage-only observations. Never add hidden exact values from the simulator. Stable Pokémon identities must survive switches, form changes and Transform/Illusion-related events as supported by the format.

An initial belief model combines legal sets and dated M-C usage priors conditioned on the preview team. Update it using only past public events. Speed-order evidence must account for priority, speed boosts, Tailwind, Trick Room, ties and relevant effects. Damage evidence is a likelihood over damage rolls and unknown investments, not a single deterministic spread estimate. Preserve probability for uncommon legal sets and handle contradictory evidence by broadening the hypothesis pool.

CTS privacy regression: with identical own request/public history, changing the opponent's unrevealed item, moves, selected backline, pending order or random seed must leave the observation, recurrent input and legal-action mask identical. With fixed inference RNG, policy output must also match. Revealing an item through a legitimate public event should then change the corresponding knowledge. This applies symmetrically to both self-play seats.

## Policy and action representation

Use a compact team-conditioned entity model as the first candidate: 256-wide, four-layer Transformer over Pokémon/move/field entities followed by a 256-state GRU. Species, move, item and ability embeddings combine with numerical mechanics features such as types, base stats, move category/power/accuracy/priority/targeting, and known current stats. Avoid relying on a fixed team-ID embedding: unseen teams must remain representable. Actual parameter count and memory are measured after implementation.

The GRU summarizes reveals and prior decisions. Reset its state at each new Bo1 game; retain it through ordinary and forced-switch requests within that game. Include explicit decision phase and request identity. Track long-duration evidence in structured state so it does not vanish when training uses truncated sequences. Unknown tokens and public mechanic features give a defined path for rare species/moves.

Preview uses a masked sequential selection of four unique team slots. First two are the ordered leads; remaining two are backline. Six choose four with ordered leads and unordered backline gives 180 distinct choices; a four-slot permutation encoding has 360 entries with backline-order redundancy. Either encoding is valid if the mapping is documented and tested. Train preview choices using the eventual battle return.

For battle orders use an autoregressive joint policy:

`pi(a_left, a_right | history) = pi(a_left | history) * pi(a_right | history, a_left)`

Each slot choice includes move or switch, target, and a legal Mega flag. Decode the second slot conditioned on the first to prevent both switching into the same reserve or both using a single shared mechanic. **Both sides' choices remain simultaneous**: the opponent never sees our first decoded slot or vice versa. This internal decoding order is not battle turn order.

Construct masks from that seat's request and public state. Handle Protect/self moves, spread and ally targeting, Struggle, disabled/locked moves, trapping, empty/fainted slots, single/double forced switches, insufficient reserves, pivot replacements and request wait states. Verify target sign/slot conventions with Showdown. A mask rejects invalid commands, not strategically poor choices; risky legal plays still belong in the policy's action space.

Log the joint probability as the sum of valid conditional log probabilities, including preview. Store phase-specific masks and the sampled first-slot action so PPO recomputes the same conditional distribution. An action repaired by fallback cannot be trained with the old action's likelihood: mark that transition and exclude its policy loss, or regenerate a correct on-policy transition. Emit no action while waiting. Reconnects and stale request IDs must not duplicate orders.

## Training curriculum for broad team play

1. **Prove the environment.** Run random and simple doubles heuristic players against each other. Confirm mechanics, legality, terminal scoring, preview and absence of information leakage before optimizing weights.
2. **Build a diverse legal corpus.** Begin with a debug subset, then target at least 64 distinct training teams and expand toward 256+ as data permits. Cover archetypes, Mega choices, speed control, redirection, setup, weather and uncommon valid sets. These are sampling targets, not a supplied dataset. Validate and deduplicate team exports; retain source/date/provenance.
3. **Warm start where data permits.** Use M-C Bo1 CTS demonstrations with adequate information to reconstruct the acting player's own set and legal choices. Weight all usable players by quality/rating rather than blindly training only winners. Replay scarcity may require recorded local trajectories or partial-label learning before human imitation is feasible.
4. **Train recurrent PPO with a league.** Sample both teams from the training corpus, randomize seats and team-slot order, and collect only seat-specific observations. Start with the config's latest/historical/baseline mixture. Add exploiters when cycling or repeated weaknesses appear. Historical opponents remain frozen for each complete battle. Keep recent and diverse snapshots rather than just the strongest scalar Elo score.
5. **Expand and evaluate.** Increase team diversity before model size. Select on validation-team performance and opponent diversity. Run the frozen test suite only at defined milestones so repeated tuning does not consume the test set.

Split canonical team families before data processing, keeping near-identical variants in the same split. Group replay perspectives and duplicates by battle; reserve a chronological holdout as a separate shift test. Training priors and reconstruction statistics must use only training data. Test both an unseen controlled team against known opponents and held-out teams on both sides; report archetype and rare-set performance.

Public CTS logs often omit the acting player's full set, selected backline or requested action when a Pokémon faints before acting. An observed executed move is not always the originally chosen action. Do not invent missing labels. Only apply policy loss where the action, target and legality are identifiable; skip ambiguous transitions or use an explicitly marginalized objective. Never use future reveals to populate earlier observations. An OTS battle with sheet fields hidden is still behavior from an informed player; if used for pretraining, label it as a separate source with that distribution mismatch. Do not present it as CTS expert data.

Use terminal +1/-1/0 rewards first. VGC values positioning and preservation; a raw damage reward can teach poor trades. If sparse rewards are inadequate, evaluate potential-based shaping in an ablation and still judge by battle outcomes. Recurrent PPO needs sequence-aligned minibatches, burn-in, episode masks, correct bootstrap at truncation, and detached recurrent state between rollout/update graphs. Simulator crashes and transport timeouts are infrastructure failures, not game losses in training.

The proposed 8,192 decisions per update, sequence length 32, eight sequences per minibatch, and four epochs are starting points. Burn-in consumes context without loss. Confirm the PPO implementation handles recurrence and autoregressive log probabilities before reusing upstream code. Standard feed-forward PPO wrappers do not automatically implement this design. Initially one shared policy can generate both self-play sides; each decision gets its own seat-relative return. Keep policy versions and rollout staleness explicit.

Do a 100k-decision pilot, then checkpoints at 1M, 5M and 20M decisions as budgeting/review points. These counts do not imply competence. Benchmark sustained throughput before choosing a multi-day run. Keep the compact GPU learner, batched inference, bounded CPU actors and replay streaming local to this PC.

## Evaluation and reliable-level gate

Self-play win rate near 50% says little about strength. Evaluate against random, a tested doubles heuristic, frozen checkpoints, diverse specialist policies and targeted exploiters. Cross-play and seat-balanced paired matchups expose non-transitive weaknesses. Use at least 400 games per important opponent comparison and report score with a 95% interval; at 50%, 400 independent games give roughly ±5 percentage points. Cluster by matchup/team when aggregating correlated games. Run multiple independent training seeds sequentially when feasible.

Before calling a checkpoint reliable, require:

- No known CTS leaks; no illegal submissions or stale orders in a 10,000-game stress run; explicit reporting of any timeouts/fallbacks. Zero observed failures is not proof of impossibility.
- Validation improvement over frozen incumbents across teams and opponents, with interval estimates and no hidden regressions on important archetypes. Choose promotion thresholds before evaluating a candidate.
- Held-out generalization and a separate live evaluation with exact format, date, account Elo, record, opponent-rating distribution, timeout rate and selected team(s). Internal league ratings are not Showdown Elo.
- A sustained live record around the target rather than a single lucky peak. An initial protocol is at least 200 rated games across multiple sessions and reporting the final-100 rating trajectory; this is an operational reporting rule, not a statistical proof of true 1700 strength.

The human ladder stage uses frozen checkpoints, bounded sessions and no training self-play on the public service. Record results locally and respect service limits. Account access comes from runtime secrets, with the account name supplied by the user. Live play is eventual; it has not begun.

## Explanations that reflect the actual decision

During development, expose diagnostic action rankings, explicitly marked unvalidated. Enable user-facing best-play advice only after the reliability gate. A policy softmax probability is a sampling preference, not a win probability or confidence measure.

First expose the chosen two-slot order, alternatives, observed facts and inferred risks. Later add a belief-aware search layer that compares top joint actions against a mixture of plausible simultaneous opponent responses. Sample complete legal hidden states consistent with the player's history and common priors; use only public information to seed them. The live simulator's actual hidden state must never become the explanation's input.

For a small candidate set (initially eight), compare the same sampled hidden states and paired random seeds where possible. Start with 32 hidden-state samples and four continuations per state/action, adapting to latency and uncertainty. Average rollout results or calibrated leaf values over the belief and opponent policy. Report between-belief sensitivity separately from Monte Carlo error. These are model-conditioned estimates, not objective guarantees. Watch for strategy fusion when evaluating perfect-information determinizations: rollout agents must also operate on their own observations, and sampled-world knowledge must not leak into their decisions.

An explanation can include:

- The recommended joint order and the strategic objective it advances.
- The strongest plausible alternative and estimated difference when supported by adequate samples.
- Confirmed board facts: speed control, protection threats, positional and knockout consequences.
- Explicit assumptions about unrevealed moves/items/sets and likely opposing responses.
- A failure case: the response or hidden set that most changes the recommendation.
- An uncertainty label and runtime/search budget. If estimates overlap materially, describe several competitive plays instead of declaring a unique best move.

Use deterministic templates over structured evidence initially. A local language model may later rephrase that evidence, but is optional and should not invent numerical confidence or mechanics. This leaves VRAM available to the actual battle policy. Explanation quality is checked by counterfactual replay consistency, sensitivity to changed public facts, calibration of outcome estimates and human VGC review.

If search changes which action is selected, deploy and evaluate that combined system as a new agent version; do not explain a search-selected action while submitting a different policy action. Cache recommendations before submission with their request ID and checkpoint hash. Stop search before the timer budget expires and submit a valid policy fallback.

## Reproducibility and artifacts

Each run records resolved configuration, source commits, dependency lock, rules/dex/vocabulary/action-schema fingerprints, corpus and split hashes, seeds, policy version, throughput and hardware/software versions. A resume checkpoint includes weights, optimizer/scaler, RNG states, update count, league membership and preprocessing version. Save atomically. Exact replay of asynchronous training may require more scheduling state than seeds alone; document that limit.

Distinguish full resume checkpoints from policy-only league snapshots. Retain raw logs separately from tensors so reconstruction fixes can rebuild datasets. Keep credentials out of checkpoints, telemetry, logs and committed configuration. Supply passwords through a secure runtime prompt or credential store; rotate the password disclosed in chat before live use.
