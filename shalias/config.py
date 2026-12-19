"""
Config load / save / backup.
The config file is a single JSON object:
  {
    "aliases": { "<name>": { ... } },
    "groups":  {},
    "meta":    { ... }
  }

Saves are atomic (write to temp, rename) so a crash mid-write
never leaves a partial file.
"""
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from .constants import BACKUP_DIR, CONFIG_FILE, SHALIAS_DIR
from .colors import _r, _y


# ── Load ──────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    """Return the config dict, always with the three top-level keys present."""
    if not CONFIG_FILE.exists():
        return _blank()
    try:
        data = _read(CONFIG_FILE)
    except (ValueError, OSError):
        data = _recover()
    data.setdefault("aliases", {})
    data.setdefault("groups",  {})
    data.setdefault("meta",    {})
    for entry in data["aliases"].values():
        # 3.x counted runs; 4.0 dropped that (it cost a Python start per run).
        entry.pop("use_count", None)
        entry.pop("last_used", None)
    return data


def _read(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("aliases", {}), dict):
        raise ValueError("not a shalias config")
    return data


def _recover() -> dict:
    """
    config.json is unreadable. Returning an empty config here would let the
    next save overwrite every alias, so restore the newest good backup or stop.
    """
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    kept = CONFIG_FILE.with_name(f"config.broken_{ts}.json")
    for backup in sorted(BACKUP_DIR.glob("config_*.json"), reverse=True):
        try:
            data = _read(backup)
        except (ValueError, OSError):
            continue
        shutil.copy2(CONFIG_FILE, kept)
        shutil.copy2(backup, CONFIG_FILE)
        print(_y(f"  config.json was damaged - restored {backup.name}."))
        print(_y(f"  The damaged file is kept as {kept.name}."))
        return data
    print(_r(f"  {CONFIG_FILE} is damaged and there's no backup to restore."))
    print("  Fix or delete that file, then run shalias again.")
    sys.exit(1)


def _blank() -> dict:
    return {"aliases": {}, "groups": {}, "meta": {}}


# ── Save ──────────────────────────────────────────────────────────────────────

def save_config(cfg: dict) -> None:
    """Atomically write cfg to disk."""
    SHALIAS_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(SHALIAS_DIR), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        shutil.move(tmp, CONFIG_FILE)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── Backup ────────────────────────────────────────────────────────────────────

def backup_config() -> None:
    """Copy the current config into the backup directory (keep last 10)."""
    if not CONFIG_FILE.exists():
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = BACKUP_DIR / f"config_{ts}.json"
    shutil.copy2(CONFIG_FILE, dst)
    # Quietly prune backups older than the 10 most recent
    for old in sorted(BACKUP_DIR.glob("config_*.json"), reverse=True)[10:]:
        try:
            old.unlink()
        except OSError:
            pass


# ── Meta helpers ──────────────────────────────────────────────────────────────
