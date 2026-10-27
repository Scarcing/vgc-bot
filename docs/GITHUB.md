# GitHub repository and local setup

The repository tracks the project's source, tests, configuration, research fixtures and documentation. The default branch is `main`.

## Local-only files

The ignore rules exclude `.venv/`, `artifacts/`, `data/`, `vendor/`, `runs/`, private team files, model weights, environment files, credentials, logs and caches. These files remain on this computer. GitHub is a source backup, not a backup of the trained checkpoints or curated team database. Research fixtures under `research/` are retained because the local/live parity tests use them.

Configuration files include historical workstation paths, seeds, checkpoint hashes and expired deadlines. These are experiment provenance, not portable defaults. Editing fingerprinted source or configuration can invalidate checkpoint resume checks. `.gitattributes` preserves source bytes and line endings to avoid unintended fingerprint changes during checkout.

## Restore dependencies in another checkout

1. Create a Python environment and install a compatible CUDA-enabled PyTorch build, then `pip install -r requirements-runtime.txt`. This workstation used Python 3.15 and PyTorch 2.14.1+cu130; they are environment records, not a guarantee for another machine. Use the preflight CUDA smoke check before training.
2. Install/select Node 22.18.0 or a compatible version. Update a new run configuration's `node` path for the destination computer.
3. Restore the pinned simulator separately:

```powershell
git clone https://github.com/smogon/pokemon-showdown.git vendor/pokemon-showdown
git -C vendor/pokemon-showdown checkout 3a766f2cfb5e51c1e428cfe87d0dba91a8f01640
Push-Location vendor/pokemon-showdown
npm ci --omit=optional
npm run build
Pop-Location
```

4. Restore the local team corpora and checkpoints from a separate trusted backup to reproduce existing runs. The import tools and source references document how the original corpora were obtained. Do not assume that a later website import has the same fingerprint.
5. Configure live credentials with the existing user-scoped credential-store tool when live evaluation is authorized. Do not put passwords or GitHub tokens in code or configuration.

For a lightweight check of the reporting/queue code after installing the Python runtime requirements:

```powershell
python -m unittest tests.test_live_reporting4 tests.test_live_stage4
```

The broader simulator/model suites require the ignored simulator checkout, datasets or model artifacts described in their documentation. Creating or cloning this repository does not start training, queue games, extend a deadline or modify hardware limits.

## Git workflow

```powershell
git status
git add <specific-files>
git commit -m "Describe the change"
git push
```

Review the staged files before committing. Keep large model artifacts and local account data out of Git, including in private repositories.

Third-party simulator attribution is retained in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md). This setup does not assign an open-source license to the project's original code.
