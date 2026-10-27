"""Dependency-free checks for the proposed local VGC training environment."""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def validate(config: dict) -> list[str]:
    """Check design invariants, not battle mechanics or installed dependencies."""
    errors: list[str] = []
    expected = {
        "schema_version": 1,
        "battle.format_id": "gen9championsvgc2026regmc",
        "battle.best_of": 1,
        "battle.team_sheets": "closed",
        "battle.accept_open_team_sheets": False,
        "battle.game_type": "doubles",
        "battle.team_size": 6,
        "battle.picked_team_size": 4,
        "battle.level": 50,
        "scope.policy": "generalist",
        "model.privileged_actor_inputs": False,
        "model.privileged_critic_inputs": False,
        "runtime.simulator_bind": "127.0.0.1",
        "league.opponent_fixed_for_entire_battle": True,
    }
    for dotted, wanted in expected.items():
        found = config
        for key in dotted.split("."):
            found = found.get(key) if isinstance(found, dict) else None
        if type(found) is not type(wanted) or found != wanted:
            errors.append(f"{dotted} must equal {wanted!r}")

    def number(section: str, key: str, low: float, high: float | None = None,
               integer: bool = False) -> float | None:
        mapping = config.get(section, {})
        value = mapping.get(key) if isinstance(mapping, dict) else None
        valid = (type(value) in (int, float) and math.isfinite(value)
                 and value >= low and (high is None or value <= high)
                 and (not integer or type(value) is int))
        if not valid:
            errors.append(f"{section}.{key}: invalid numeric value {value!r}")
            return None
        return value

    fractions = [number("league", key, 0, 1) for key in (
        "latest_policy_fraction", "historical_policy_fraction",
        "baseline_or_exploiter_fraction")]
    if all(v is not None for v in fractions) and not math.isclose(sum(fractions), 1):
        errors.append("League sampling fractions must sum to one")
    val = number("scope", "validation_team_fraction", 0, 1)
    test = number("scope", "test_team_fraction", 0, 1)
    if val is not None and test is not None and (val <= 0 or test <= 0 or val + test >= 1):
        errors.append("Train, validation and test team splits must all be nonempty")
    width = number("model", "width", 1, integer=True)
    heads = number("model", "attention_heads", 1, integer=True)
    if width is not None and heads is not None and width % heads:
        errors.append("Model width must be divisible by attention_heads")
    rollout = number("ppo", "rollout_decisions_per_update", 1, integer=True)
    length = number("ppo", "sequence_length", 1, integer=True)
    batch = number("ppo", "sequences_per_minibatch", 1, integer=True)
    if all(v is not None for v in (rollout, length, batch)) and rollout % (length * batch):
        errors.append("Nominal rollout size must divide into sequence minibatches")
    for section, key in (
        ("runtime", "concurrent_battles"), ("runtime", "simulator_processes"),
        ("runtime", "host_memory_budget_gib"), ("runtime", "gpu_memory_budget_gib"),
        ("evaluation", "games_per_opponent"), ("explanation", "decision_budget_seconds"),
    ):
        number(section, key, 1, integer=True)
    return errors


def command_version(executable: str, *args: str) -> dict:
    path = shutil.which(executable)
    if not path:
        return {"ok": False, "detail": "not on PATH"}
    try:
        result = subprocess.run([path, *args], capture_output=True, text=True,
                                timeout=15, check=False)
        output = (result.stdout + result.stderr).strip()
        return {"ok": result.returncode == 0, "path": path, "detail": output[:1500]}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "path": path, "detail": str(exc)}


def doctor(cuda_smoke: bool) -> tuple[dict, bool]:
    checks: dict = {
        "python": {"ok": sys.version_info >= (3, 11), "path": sys.executable,
                   "detail": platform.python_version()},
        "node": command_version("node", "--version"),
        "git": command_version("git", "--version"),
        "nvidia_driver": command_version(
            "nvidia-smi", "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader"),
    }
    if checks["node"]["ok"]:
        try:
            version = checks["node"]["detail"].strip().lstrip("v").split(".")
            compatible = tuple(map(int, version[:2])) >= (22, 18)
            checks["node"]["ok"] = compatible
            checks["node"]["minimum_for_proposed_stack"] = "22.18 (recheck pinned Showdown)"
        except ValueError:
            checks["node"]["ok"] = False

    torch_info: dict = {"ok": False, "detail": "PyTorch is not installed in this interpreter"}
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch

            torch_info = {"ok": False, "version": torch.__version__,
                          "cuda_runtime": torch.version.cuda,
                          "cuda_available": torch.cuda.is_available()}
            if torch.cuda.is_available():
                torch_info.update(device=torch.cuda.get_device_name(0),
                                  capability=list(torch.cuda.get_device_capability(0)),
                                  bf16_supported=torch.cuda.is_bf16_supported())
                if cuda_smoke:
                    layer = torch.nn.Linear(64, 32, device="cuda")
                    values = torch.randn(128, 64, device="cuda")
                    loss = layer(values).float().square().mean()
                    loss.backward()
                    torch.cuda.synchronize()
                    finite = bool(torch.isfinite(loss).item()) and all(
                        p.grad is not None and bool(torch.isfinite(p.grad).all().item())
                        for p in layer.parameters())
                    torch_info.update(ok=finite, smoke_test="passed" if finite else "nonfinite")
                else:
                    torch_info["detail"] = "Run doctor --cuda-smoke to verify GPU kernels"
        except Exception as exc:
            torch_info = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    checks["torch_cuda_execution"] = torch_info
    ready = all(check["ok"] for check in checks.values())
    report = {"checks": checks, "runtime_prerequisites_pass": ready,
              "training_program_implemented": (ROOT / 'vgc_pipeline' / '__main__.py').exists(),
              "note": "Prerequisite checks do not validate the battle adapter or policy update."}
    return report, ready


def positive_finite(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed) or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number")
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "configs" / "local.json")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="Check proposed CTS/generalist config invariants")
    env = commands.add_parser("doctor", help="Inspect local runtime readiness")
    env.add_argument("--cuda-smoke", action="store_true", help="Execute GPU forward/backward")
    budget = commands.add_parser("budget", help="Compute time from measured aggregate decisions/sec")
    budget.add_argument("--decisions-per-second", required=True, type=positive_finite)
    budget.add_argument("--decisions", default=20_000_000, type=int)
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError("Config must be a JSON object")
        errors = validate(config)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 2
    if errors:
        print(json.dumps({"ok": False, "errors": errors}, indent=2))
        return 2
    if args.command == "validate":
        print(json.dumps({"ok": True, "config": str(args.config),
                          "status": "Design invariants pass; battle/training unimplemented"}, indent=2))
        return 0
    if args.command == "doctor":
        report, ready = doctor(args.cuda_smoke)
        print(json.dumps(report, indent=2))
        return 0 if ready else 1
    if args.decisions <= 0:
        parser.error("--decisions must be positive")
    seconds = args.decisions / args.decisions_per_second
    print(json.dumps({"decisions": args.decisions,
                      "supplied_aggregate_decisions_per_second": args.decisions_per_second,
                      "hours": round(seconds / 3600, 2),
                      "days": round(seconds / 86400, 2),
                      "note": "Arithmetic only; include both seats consistently and budget extra overhead."},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
