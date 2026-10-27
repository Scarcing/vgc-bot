# Local environment — 16 October 2026

**Update after runtime installation:** Python 3.15.0, PyTorch 2.14.1+cu130 and Node 22.18.0 passed execution checks. The local training pipeline is now implemented; see `PIPELINE.md` and `research/runtime-verified.json`. The inventory below records the earlier initial inspection and is preserved as history.

Read-only checks were run in the Windows project directory. No training libraries, system runtimes, Linux distributions, or upstream repositories were installed.

| Component | Finding | Consequence |
| --- | --- | --- |
| GPU | NVIDIA GeForce RTX 5080, 16,303 MiB reported, driver 610.60 | GPU is visible to `nvidia-smi`; PyTorch kernels still need verification |
| CPU / system RAM | User reports Core Ultra 9 285K and 32 GB | Budget against these; CIM inspection was unavailable in the current sandbox |
| Python on PATH | Windows Store alias | Use a dedicated project Python / virtual environment |
| Bundled Python | CPython 3.12.14; no torch installed | Used to validate the configuration and preflight tool; not a configured training environment |
| Node on PATH | nvm shim reports no active version | Install/select a compatible Node version before building Showdown |
| Git | 2.53.0.windows.3 | Upstream HEAD references were read successfully |
| WSL | Reports not installed | Linux-based training would require OS setup |
| Workspace | Initially empty | No prior bot or trained weights to preserve |

## Runtime choice

Prefer a project-owned native Windows Python environment for the custom implementation, using portable subprocesses and process spawning. Keep actor workers lightweight and use one GPU learner/inference service. If the compatibility milestone finds hard Linux dependencies, select WSL2 Ubuntu instead. WSL2 still trains on this computer and can use its GPU; it is not cloud training.

Do not assume an upstream research stack works on Windows. In particular, p0 currently documents POSIX locks and Linux/macOS training. VGC-Bench pins its own poke-env fork and Showdown submodule; its dependency graph needs a compatibility test before adoption. We will reference its algorithms and adapt selected components rather than combine arbitrary latest versions.

Choose a currently supported stable CUDA-enabled PyTorch build for the selected Python/OS combination using the [official installation selector](https://pytorch.org/get-started/locally/). Blackwell support appeared in the [PyTorch 2.7 CUDA 12.8 release](https://pytorch.org/blog/pytorch-2-7/); this is historical compatibility context, not a recommendation to freeze on that release. Accept a build only after an actual CUDA forward/backward pass and a representative policy update complete. The CUDA version reported by a driver alone does not establish wheel compatibility.

## Starting resource limits

- One GPU learner; batch inference across active battles.
- Four simulator processes and sixteen concurrent battles initially. Benchmark 4, 8, 16, and 32 battles; more concurrency may reduce throughput.
- Application budget: 22 GiB host RAM and 12 GiB VRAM, leaving room for Windows and the display. These are targets, not enforced reservations.
- BF16 autocast only when supported and numerically checked. Keep reductions, masked log probabilities, and PPO ratios in FP32.
- Stream replay shards; bound queues; retain eight full resumable checkpoints plus a curated league of policy-only snapshots. Apply a separate disk quota once free disk capacity is measured.
- Measure end-to-end decisions/sec, games/hour, p95 decision latency, GPU allocated/reserved memory, peak host memory, and simulator/inference/update time separately.

At 100 **measured** decisions/sec, 20 million decisions require about 55.6 hours for those decisions. At 25/sec they require about 222.2 hours. Evaluation, parsing, checkpointing, and downtime add to that total. These examples are arithmetic, not measurements or promises for this machine.
