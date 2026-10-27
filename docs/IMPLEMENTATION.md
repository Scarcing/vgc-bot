# Implementation sequence and completion gates

This is the competitive-system build plan. A smaller operational bootstrap is implemented; see PIPELINE.md for its delivered behavior, tests and limitations. The table below describes the full acceptance gates, not a claim that the bootstrap has met them all.

| Milestone | Deliverable | Acceptance gate |
| --- | --- | --- |
| 0. Reproducible runtime | Project Python environment, compatible CUDA PyTorch, Node, locked source/dependencies | GPU policy forward/backward, loopback Showdown start/stop, resolved M-C rule dump, legal team validation |
| 1. Correct CTS battle adapter | Two local clients, player observations, legal joint orders, preview and replay recorder | OTS rejected; private-state invariance tests; no pending-choice leakage; seeded reference cases for targeting, Mega, priority, switches, Protect, spread damage and Trick Room |
| 2. Generalist data foundation | Legal diverse team corpus, deduplication, family splits, dated priors, replay parser | No cross-split families or battle duplication; no future reveal leakage; missing labels excluded; corpus/data hashes and a documented usable-transition count |
| 3. Learning pipeline | Entity encoder + GRU + joint decoder, optional BC, recurrent PPO, resumable checkpoints | Tiny task learns; masked log-probs and sequence resets verified; resume verified; 100k pilot fits memory; profiler report |
| 4. League and generalization | Historical policy pool, cross-play, withheld teams, exploiters | Improvements across multiple opponents/seeds; reports include uncertainty, failures and matchup breakdowns; 10k-game reliability run |
| 5. Live ladder evaluation | Frozen inference adapter, runtime secrets, bounded sessions, local records | Exact base M-C Bo1 format; CTS refusal; timing/reconnect tests; rating/record report with no claimed equivalence to local Elo |
| 6. Turn explanation | Structured facts, candidate comparisons, legal sampled worlds, calibrated outcomes and concise rendering | Every claim traces to evidence; no hidden-state truth access; alternative actions evaluated consistently; advice gate and latency fallback work |

## First implementation decision

Prototype the interface against a pinned recent Showdown revision, compare upstream poke-env with the VGC-Bench fork, then lock the combination that passes Champions CTS tests. Do not install VGC-Bench, p0, and upstream poke-env indiscriminately into one environment. Their encodings, versions and format assumptions differ.

Prefer native Windows for the custom stack if this spike succeeds. WSL2 is a local fallback when an essential dependency requires Linux. No OS installation is part of the completed design work.

## Proposed package boundaries

```text
src/vgc_bot/
  simulator/     # process lifecycle, requests, format and team validation
  observation/   # seat-specific state, event history, leak boundary
  actions/       # preview and joint order encoding, masks, serialization
  beliefs/       # legal set priors and public-evidence updates
  data/          # team families, manifests, replays, shard streaming
  policy/        # entity features, recurrent actor/critic, action decoder
  training/      # BC, recurrent PPO, actors, league, checkpoints
  evaluation/    # baselines, cross-play, holdouts, rating/latency reports
  explanation/   # evidence, belief rollouts, alternatives, rendering
  live/          # authentication, CTS refusal, bounded sessions
```

These modules are planned, not placeholder implementations. Keep the simulator replaceable at the transport boundary, but use Showdown for mechanics throughout.

## Required tests that protect learning validity

1. Observation invariance under hidden opponent state, RNG seed and pending-order changes.
2. Legal order round trips against the simulator for each decision phase; mask consistency and no duplicate reserve selections.
3. Episode/seat terminal rewards and PPO bootstrapping: a real loss, a time-limit truncation, and a simulator crash have distinct meanings.
4. Joint log-probability recomputation, entropy and recurrent burn-in/reset behavior; no gradients on masked actions or burn-in.
5. Data splits stable under duplicate team exports, slot reordering and near-variant team families; no later-event leakage.
6. Checkpoint/schema compatibility, atomic saving and meaningful resume behavior.
7. Explanation uses only belief states derived from the player's view; reproducible candidate scoring under fixed sampled worlds.

Do not spend a multi-day compute budget before milestones 0–3 pass. Any throughput estimate must name the policy, number of simulators, concurrent battles, precision and whether evaluation/update overhead is included.
