# Deployment Guide — shalias v4.0

A step-by-step reference for pushing to GitHub and publishing to PyPI.

---

## 1. GitHub — push the v4 refactor

```bash
# From your local shalias repo root, pull any remote changes first
git fetch origin
git pull origin main

# Stage everything (new modules, tests, README, pyproject.toml)
git add .

# Commit with a clear message
git commit -m "refactor: modular v4 rewrite

- Split cli.py (~1380 lines) into focused modules:
  commands/, config.py, launcher.py, path_manager.py, utils.py
- Add rename-cmd command: give shalias a custom short name (e.g. sa)
- Add --format table|json|plain to list, search, stats
- Add --type filter to shalias list
- Add fish and PowerShell shell completion
- Add 48 unit tests (test_config, test_launcher, test_utils, test_commands)
- Bump version to 4.0.0"

# Push to main
git push origin main

# Tag the release
git tag -a v4.0.0 -m "v4.0.0 - modular rewrite, rename-cmd, --format, tests"
git push origin v4.0.0
```

---

## 2. PyPI — build and publish

### One-time setup (if not done already)

```bash
pip install build twine
```

You also need a PyPI account and an API token.
Create one at https://pypi.org/manage/account/token/ (scope: "shalias" project).

Store it so twine can find it:

```bash
# Option A: ~/.pypirc
[pypi]
  username = __token__
  password = pypi-YOURTOKEN

# Option B: environment variable (useful for CI)
export TWINE_PASSWORD=pypi-YOURTOKEN
export TWINE_USERNAME=__token__
```

### Build

```bash
# From the repo root (where pyproject.toml lives)
python -m build
```

This creates two files in `dist/`:
- `shalias-4.0.0-py3-none-any.whl`
- `shalias-4.0.0.tar.gz`

### Test on TestPyPI first (recommended)

```bash
twine upload --repository testpypi dist/*

# Install from TestPyPI to verify
pip install --index-url https://test.pypi.org/simple/ shalias==4.0.0
shalias --version   # should print: shalias 4.0.0
```

### Publish to PyPI

```bash
twine upload dist/*
```

### Verify

```bash
pip install --upgrade shalias
shalias --version
```

---

## 3. GitHub Release (optional but recommended)

Go to https://github.com/Ahmed-Bilal-Qazi/shalias/releases/new

- Tag: `v4.0.0`
- Title: `v4.0.0 — Modular rewrite, rename-cmd, --format`
- Body: copy the "What's new in v4.0" section from README.md
- Attach: the two files from `dist/`

---

## 4. Quick sanity check after publishing

```bash
pip install --upgrade shalias
shalias --version                        # 4.0.0
shalias list --format json               # JSON output works
shalias stats --format plain             # plain output works
shalias completion fish                  # fish completion works
shalias rename-cmd sa                    # custom command name works
sa list                                  # confirm sa works
```

---

## Checklist before publishing

- [ ] `python -m unittest discover tests/ -v` — all tests pass
- [ ] `shalias --version` prints `4.0.0`
- [ ] `pyproject.toml` version matches `constants.py` VERSION and `__init__.py`
- [ ] README reflects all new features
- [ ] Git tag pushed
- [ ] TestPyPI install verified
