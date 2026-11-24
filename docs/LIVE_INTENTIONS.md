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

`type: advice` evaluates p1's channel-filtered request and public feature history.
The worker uses a separate recurrent state keyed by the same active battle ID;
both memories are released together. Advice returns probabilities without sampling
or advancing the playing policy's memory. Missing advice decisions reset its own
memory on the next enabled request rather than using stale recurrent history.
The model starts advice memory at the first evaluated move request, excluding
team preview. This is a policy recommendation, not search or a win estimator.

The web battle caches one advice result per current request. Only opt-in sessions
enqueue the additional inference. Repeated toggles reuse the result, and late
replies cannot submit a move or populate another request. Advice summaries use
p1-relative target labels and require an exact current request ID. They are never
included in downloads. The same four-battle cap and deployment resource slice
bound this extra work.
