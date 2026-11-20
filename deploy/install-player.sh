#!/bin/sh
set -eu
base=/opt/tinkatool-player
stamp=$(date -u +%Y%m%dT%H%M%SZ)
release="$base/releases/$stamp"
case "$release" in /opt/tinkatool-player/releases/*) ;; *) exit 1;; esac
install -d -o root -g tinkatool -m 755 "$base" "$base/releases"
mkdir "$release"
tar -xzf /tmp/tinkatool-player.tar.gz -C "$release"
chown -R root:tinkatool "$release"
chmod -R g+rX,o-rwx "$release"
if [ ! -x "$base/venv/bin/pip" ]; then
  python3 -m venv "$base/venv"
fi
"$base/venv/bin/pip" install --disable-pip-version-check torch==2.9.0 --index-url https://download.pytorch.org/whl/cpu
cd "$release"
sudo -u tinkatool /usr/local/bin/node tests/test_serve_stage5.cjs
sudo -u tinkatool "$base/venv/bin/python" -c 'import torch; from vgc_pipeline.model5 import Policy5; s=torch.load("artifacts/serving-stage5/weights.pt",map_location="cpu",weights_only=True); m=Policy5(s["model_config"]); m.load_state_dict(s["policy"]); print("Stage 5 weights loaded on CPU")'
if [ -L "$base/current" ]; then
  old=$(readlink -f "$base/current")
  case "$old" in "$base"/releases/*) ln -sfn "$old" "$base/previous";; *) exit 1;; esac
fi
ln -sfn "$release" "$base/current"
install -o root -g tinkatool -m 640 /tmp/tinkatool-player.env /etc/tinkatool-player.env
rm /tmp/tinkatool-player.env
install -o root -g root -m 644 deploy/tinkatool-player.service /etc/systemd/system/tinkatool-player.service
systemctl daemon-reload
systemctl enable --now tinkatool-player
systemctl restart tinkatool-player
systemctl is-active tinkatool-player
