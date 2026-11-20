# Stage 5 Final challenge player

`python -m vgc_pipeline.serve_stage5` runs the frozen Stage 5 Final policy on CPU.
`tools/export_serving5.py` verifies the final checkpoint SHA-256 and training
source fingerprints, then exports only policy weights and the 472 distinct
training teams. Held-out validation/test teams and ladder-adapted weights are
excluded. The exported manifest verifies the weights, teams and feature sources
before connecting. Generated bundles stay in ignored `artifacts/serving-stage5/`.

The player logs in as `tinkatool` and accepts incoming
`gen9championsvgc2026regmc` challenges. It chooses a fresh random training team
for each accepted challenge. One battle runs at a time; other pending challenges
wait until it finishes. Cancelling a pending challenge removes it from the queue.
Other formats and custom rule variants are unsupported by these weights.
The policy uses closed team sheets and samples its trained action distribution.
It performs no online learning and sends no ladder searches or outbound challenges.

The transport supports both legacy challenge updates and current `/challenge`
PM events. It rebuilds player-view features when rejoining active battles after a
restart. Recurrent policy memory resets after a reconnect. Connection, login or
inference failures exit the service; systemd restarts it after 30 seconds.

On Lighthouse, install separately beneath `/opt/tinkatool-player/releases/` with
`current` and `previous` symlinks. CPU-only PyTorch lives in
`/opt/tinkatool-player/venv`. `deploy/tinkatool-player.service` runs as `tinkatool`
with a 1.2 GB memory limit and one CPU of compute capacity. The website and
Discord announcement service have independent processes.

Configure `SHOWDOWN_USERNAME` and `SHOWDOWN_PASSWORD` in
`/etc/tinkatool-player.env` (root:tinkatool, mode 640). Never commit that file,
credentials, checkpoints, or private battle state. The transport deletes its
password environment entry after login; systemd supplies it on each restart.
Only login, queue, team IDs and battle lifecycle messages go to the journal.

Operational commands:

```sh
sudo systemctl status tinkatool-player
sudo journalctl -u tinkatool-player -n 20 --no-pager
sudo systemctl restart tinkatool-player
```

First deployment provides direct Showdown challenges. The Discord `/challenge`
handoff to this account is a subsequent integration.

Deployment verification on 20 November 2026: the exported policy completed full
local battles on Windows and Lighthouse, and the production account authenticated.
Showdown reports Lighthouse's IP as proxy-locked (`group: ‽`). A hidden guest
verification challenge did not reach the player, so live acceptance remains
unverified. Ask Showdown staff to review the hosting IP/account restriction before
relying on public access. Do not route around the restriction automatically.
