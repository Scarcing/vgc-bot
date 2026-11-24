# Serving policy probabilities

`vgc_pipeline.web_policy5.BattlePolicies.handle` returns the normalized action
distribution alongside its existing sampled index. Both come from one frozen
model forward pass; recurrent state still belongs to the server-only battle ID.
No training, value calibration, search or extra sampling is introduced.

`tools/web_battle5.cjs` maps these probabilities to the original legal choices.
`policyIntentions` builds per-slot marginals, target/Mega variants, and the top
eight joint plans with their coverage. Preview is excluded. Only the latest
decision is retained and its turn must match the current battle turn. The public
view requires a per-owner boolean opt-in; the sampled index stays private.
Logs and downloads contain no policy summaries. Four concurrent battles remain
the limit. This is a policy-inspection feature, not a move-quality evaluator.

Checks:

```powershell
.venv/Scripts/python.exe -m unittest tests.test_web_policy5
node tests/test_policy_intentions5.cjs
$env:PYTHON=(Resolve-Path .venv/Scripts/python.exe).Path
node tests/test_web_battle5.cjs
```

Re-export the inference bundle with `tools/export_serving5.py` after serving code
changes. Keep the frozen source checkpoint and training implementation unchanged.
Deploy only the existing serving manifest's files; unrelated later training tools
must not be introduced through the exporter's broad local tools glob.

## Player advice

`type: advice` evaluates each human's channel-filtered request and public history.
The second player's view is remapped to p1 coordinates before encoding; a `seat`
field selects their separate worker memory. All memories use the active battle
ID and are released together. Advice does not sample actions or advance the
playing policy's memory. It starts at the first evaluated move request, excluding
team preview. This is a policy recommendation, not search or a win estimator.

Every human move request is evaluated once for its private post-game review.
Live advice reuses that evaluation when enabled. Repeated toggles reuse the
result, and late replies cannot submit a move or populate another live request.
A late reply can still complete its submitted decision's post-game comparison.
Advice summaries require an exact current request ID. Public replay downloads
omit them; the private analysis panel offers its own comparison JSON download.
Bot and player matches share the four-match cap and deployment resource slice.

`node tests/test_multiplayer5.cjs` covers complete real-model player matches,
independent advice, player-view isolation, private comparisons with advice off,
invitation lifecycle and mixed bot/player queue admission. See the website's
`docs/SIMULATOR.md` for the user flow and retention limits.
