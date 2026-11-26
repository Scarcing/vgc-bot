# Web BO3 serving

The web Simulator supports fixed-team, first-to-two-win BO3 against humans and
Frozen Stage 5 Final. The same four active match slots and four waiting slots
cover both BO1 and BO3; each BO3 reserves one slot throughout the set.

`live_ots_stage5_features.cjs` applies the existing `ots_v6.cjs` public-sheet
adapter and `features_v6.cjs` preview fallback to the serving encoder. It retains
the original 3241 observation / 532 action shape. The checkpoint remains
`eafc2389dd6d372a0eb80392838ab76153a62518348de94fea73cf3b15dd201e`.
No training resumes or Stage 6 policy is served. Bot and both advice memories
are independently released/reset between games, matching the existing naive
Stage 5 BO3 baseline’s game-local memory.

The engine picks its training-pool team once per set. Humans also retain their
original packed teams and select four/lead order each game. The host controls
BO3 when an invitation is accepted, including targeted username challenges.
Natural game endings automatically advance until two wins. Forfeit, inactivity
and worker failures terminate the set. Ties do not award a win; tied sets have
a five-game bound. The whole set shares a 45-minute and 50,000-log-line budget.

The UI sheet is an explicit allowlist: species, nickname, moves, ability, item
and nature. It never includes EVs, IVs, stat points, exact stats, exact opponent
HP or the selected four. The model adapter uses its existing sheet subset and
never imports hidden spreads. BO1 keeps its historical encoder and privacy.

Completed games are reduced to owned snapshots/logs rather than retaining old
engine streams and feature trackers. `/game?number=N` and `/log?game=N` resolve
only through the caller’s current owned set and normalized seat. Archived
analysis is private; public replay/log downloads omit analysis and private
sheets. A new game has a new battle key; UI choice requests include it to
reject a stale click from the previous game. Finished set retention follows
the existing 15-minute / 24-session limit.

Validation: `node --test tests/test_web_bo3.cjs` covers 2–1, 2–0, fixed teams,
seat swapping, archive ownership, no spread leakage, stale actions, independent
policy reset, cancellation and shared admission. `node tests/test_web_bo3_policy.cjs`
plays a complete real-model BO3 including per-game analysis and log downloads.
The original bot, multiplayer, concurrency and policy-memory suites also pass.
