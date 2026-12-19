#!/usr/bin/env python3
"""
shalias — Cross-Platform Script Alias Manager  v3.1

Changelog
─────────
3.1  rename-tool command (change the CLI name post-install) · shell script
     direct execution (chmod +x with add-time prompt) · enable/disable
     aliases · shalias which · env-remove flag on edit · fish shell
     completion support

3.0  Auto-detect alias type · alias chaining (shalias chain) · env var
     injection (--env) · inline shell commands (--inline) · clone command ·
     --cwd working directory per alias · instant list (removed 4s network
     block) · broken-alias check is now opt-in (--check) · cleaner code

2.0  Parallel execution · groups · usage stats · locking · JSON output ·
     dry-run import · background auto-update · shell autocompletion · doctor

1.0  Initial release

Quick start
───────────
  python shalias.py install                       # one-time setup
  shalias add myscript.py                         # type auto-detected
  shalias add myscript.sh                         # prompts if not executable
  shalias add https://github.com --alias gh       # URL alias
  shalias add "git log --oneline -10" --alias gl --inline
  shalias chain morning --run coffee news standup
  shalias rename-tool mysh                        # rename the tool post-install
  shalias which myalias                           # show alias details + launcher path
  shalias disable myalias                         # temporarily disable
  shalias enable myalias                          # re-enable
  shalias edit myalias --env-remove KEY           # remove a baked env var
  shalias list
"""

import os
import sys
import json
import shlex
import shutil
import subprocess
import argparse
import tempfile
import platform
import re
import threading
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

# ── Platform ──────────────────────────────────────────────────────────────────

IS_WINDOWS = platform.system() == "Windows"
IS_MACOS   = platform.system() == "Darwin"
IS_LINUX   = platform.system() == "Linux"
PLATFORM   = platform.system()

# ── Paths ─────────────────────────────────────────────────────────────────────

HOME        = Path.home()
SHALIAS_DIR = HOME / ".shalias"
BIN_DIR     = SHALIAS_DIR / "bin"
CONFIG_FILE = SHALIAS_DIR / "config.json"
BACKUP_DIR  = SHALIAS_DIR / "backups"
VERSION     = "3.1"

UPDATE_URL = "https://raw.githubusercontent.com/Ahmed-Bilal-Qazi/shalias/main/shalias.py"

BANNER_TEMPLATE = r"""
  _____ _           _ _
 / ____| |         | (_)
| (___ | |__   __ _| |_  __ _ ___
 \___ \| '_ \ / _` | | |/ _` / __|
 ____) | | | | (_| | | | (_| \__ \
|_____/|_| |_|\__,_|_|_|\__,_|___/

  Cross-Platform Script Alias Manager  v{version}  (as: {name})
"""

ALIAS_TYPES = ("run", "open", "url", "inline", "chain")

# ── Custom exception ──────────────────────────────────────────────────────────

class ShaliasError(SystemExit):
    """Raised instead of calling sys.exit() directly — allows tests to catch failures
    without killing the process. The exit code is available as .code."""
    pass

# ── Tool-name helpers ─────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _tool_name() -> str:
    """Return the current CLI name (default 'shalias', user-configurable)."""
    try:
        if CONFIG_FILE.exists():
            with open(CONFIG_FILE, "r", encoding="utf-8") as _f:
                _d = json.load(_f)
            name = _d.get("meta", {}).get("tool_name", "").strip()
            if name and re.match(r'^[A-Za-z0-9_-]+$', name):
                return name
    except Exception:
        pass
    return "shalias"


def _banner() -> str:
    return BANNER_TEMPLATE.format(version=VERSION, name=_tool_name())

INTERPRETER_MAP = {
    ".py":  "python3" if not IS_WINDOWS else "python",
    ".js":  "node",
    ".ts":  "ts-node",
    ".rb":  "ruby",
    ".pl":  "perl",
    ".sh":  "bash",
    ".ps1": "powershell",
    ".lua": "lua",
    ".php": "php",
    ".r":   "Rscript",
    ".R":   "Rscript",
    ".go":  "go run",
}

# These extensions open with the system default app rather than a interpreter
OPEN_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt",
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".mp4", ".mp3",
    ".zip", ".tar", ".gz", ".csv",
}

# ── Colors ────────────────────────────────────────────────────────────────────

_USE_COLOR = None

def _use_color():
    global _USE_COLOR
    if _USE_COLOR is None:
        _USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    return _USE_COLOR

COLORS = {
    "green":  "\033[32m",
    "yellow": "\033[33m",
    "red":    "\033[31m",
    "cyan":   "\033[36m",
    "bold":   "\033[1m",
    "dim":    "\033[2m",
    "reset":  "\033[0m",
}

def _col(name, s):
    return f"{COLORS[name]}{s}{COLORS['reset']}" if _use_color() else s

def _g(s):  return _col("green",  s)
def _y(s):  return _col("yellow", s)
def _r(s):  return _col("red",    s)
def _b(s):  return _col("bold",   s)
def _d(s):  return _col("dim",    s)
def _cy(s): return _col("cyan",   s)

# ── Config ────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    if not CONFIG_FILE.exists():
        return {"aliases": {}, "groups": {}, "meta": {"tool_name": "shalias"}}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("aliases", {})
        data.setdefault("groups",  {})
        data.setdefault("meta",    {})
        data["meta"].setdefault("tool_name", "shalias")
        return data
    except (json.JSONDecodeError, IOError):
        print(_y("  config.json looks corrupted — starting fresh."))
        print(_y("  Your backups are in ~/.shalias/backups/ if you need them."))
        return {"aliases": {}, "groups": {}, "meta": {"tool_name": "shalias"}}


def save_config(cfg: dict):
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


def backup_config():
    if not CONFIG_FILE.exists():
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
    dst = BACKUP_DIR / f"config_{ts}.json"
    shutil.copy2(CONFIG_FILE, dst)
    # keep the 10 most recent, quietly drop the rest
    for old in sorted(BACKUP_DIR.glob("config_*.json"), reverse=True)[10:]:
        try:
            old.unlink()
        except OSError:
            pass

# ── PATH management — Windows ─────────────────────────────────────────────────

def _win_get_user_path() -> list:
    r = subprocess.run(
        ["reg", "query", "HKCU\\Environment", "/v", "PATH"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        return []
    for line in r.stdout.splitlines():
        line = line.strip()
        if "PATH" in line and "REG_" in line:
            parts = line.split(None, 2)
            if len(parts) == 3:
                return [p for p in parts[2].split(";") if p.strip()]
    return []


def _win_set_user_path(entries: list):
    seen, clean = set(), []
    for e in entries:
        e = e.strip()
        if e and e.lower() not in seen:
            seen.add(e.lower())
            clean.append(e)
    r = subprocess.run(
        ["reg", "add", "HKCU\\Environment", "/v", "PATH",
         "/t", "REG_EXPAND_SZ", "/d", ";".join(clean), "/f"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(_r(f"  Couldn't write PATH to registry: {r.stderr.strip()}"))
        raise ShaliasError(1)
    # Broadcast WM_SETTINGCHANGE so Explorer + new terminals pick up the change
    # without needing a full logoff. The setx trick also notifies the system.
    subprocess.run(["setx", "_SHALIAS_REFRESH", "1"], capture_output=True)
    subprocess.run(
        ["reg", "delete", "HKCU\\Environment", "/v", "_SHALIAS_REFRESH", "/f"],
        capture_output=True,
    )
    # Also try SendMessage via PowerShell for immediate propagation
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[System.Environment]::SetEnvironmentVariable('_SA','','User');"
         "Add-Type -TypeDefinition '"
         "using System;using System.Runtime.InteropServices;"
         "public class WinEnv{"
         "[DllImport(\"user32.dll\",SetLastError=true)]"
         "public static extern IntPtr SendMessageTimeout(IntPtr hWnd,uint Msg,"
         "UIntPtr wParam,string lParam,uint fuFlags,uint uTimeout,out UIntPtr lpdwResult);"
         "}';"
         "$r=[UIntPtr]::Zero;"
         "[WinEnv]::SendMessageTimeout([IntPtr]0xffff,0x1a,[UIntPtr]::Zero,'Environment',2,5000,[ref]$r)|Out-Null"],
        capture_output=True,
    )


def _win_add_to_path(entry: str):
    entries = _win_get_user_path()
    if entry.lower() not in [e.lower() for e in entries]:
        entries.append(entry)
        _win_set_user_path(entries)
        print(_g(f"  Added to PATH: {entry}"))
    else:
        print(_g(f"  Already in PATH: {entry}"))


def _win_remove_from_path(entry: str):
    entries = _win_get_user_path()
    cleaned = [e for e in entries if e.lower() != entry.lower()]
    if len(cleaned) < len(entries):
        _win_set_user_path(cleaned)
        print(_g(f"  Removed from PATH: {entry}"))

# ── PATH management — Unix ────────────────────────────────────────────────────

def _unix_shell_configs() -> list:
    candidates = [
        ".bashrc", ".zshrc", ".profile", ".bash_profile",
        ".config/fish/config.fish",
    ]
    return [HOME / f for f in candidates if (HOME / f).exists()]


def _unix_add_to_path():
    tn     = _tool_name()
    marker = str(BIN_DIR)
    configs = _unix_shell_configs() or [HOME / ".bashrc"]
    for rc in configs:
        try:
            content = rc.read_text(encoding="utf-8") if rc.exists() else ""
            if marker in content:
                print(_g(f"  Already in PATH ({rc})"))
                continue
            # fish uses its own path management syntax
            if rc.name == "config.fish":
                line = f'fish_add_path "{BIN_DIR}"  # {tn}'
            else:
                line = f'export PATH="{BIN_DIR}:$PATH"  # {tn}'
            with open(rc, "a", encoding="utf-8") as f:
                f.write(f"\n{line}\n")
            print(_g(f"  PATH entry added to {rc}"))
        except IOError as e:
            print(_y(f"  Couldn't write to {rc}: {e}"))


def _unix_remove_from_path():
    marker = str(BIN_DIR)
    for rc in _unix_shell_configs():
        try:
            content = rc.read_text(encoding="utf-8")
            if marker in content:
                cleaned = "\n".join(
                    ln for ln in content.splitlines() if marker not in ln
                ).strip() + "\n"
                rc.write_text(cleaned, encoding="utf-8")
                print(_g(f"  Removed PATH entry from {rc}"))
        except IOError as e:
            print(_y(f"  Couldn't update {rc}: {e}"))

# ── Unified PATH API ──────────────────────────────────────────────────────────

def add_to_path():
    if IS_WINDOWS:
        _win_add_to_path(str(BIN_DIR))
    else:
        _unix_add_to_path()


def remove_from_path():
    if IS_WINDOWS:
        _win_remove_from_path(str(BIN_DIR))
    else:
        _unix_remove_from_path()

# ── Launcher generation ───────────────────────────────────────────────────────

def _env_lines_unix(env: dict) -> str:
    if not env:
        return ""
    # shlex.quote ensures values with spaces, $, quotes etc. can't break out of the assignment
    return "".join(f'export {k}={shlex.quote(str(v))}\n' for k, v in env.items())


def _env_lines_win(env: dict) -> str:
    if not env:
        return ""
    # On Windows, escape % characters to prevent variable expansion in batch files
    return "".join(f'set {k}={str(v).replace("%", "%%")}\n' for k, v in env.items())


def _cwd_line_unix(cwd: str, script_path: str) -> str:
    if not cwd or cwd == "current":
        return ""
    if cwd == "script":
        return f'cd {shlex.quote(str(Path(script_path).parent))}\n' if script_path else ""
    return f'cd {shlex.quote(cwd)}\n'


def _cwd_line_win(cwd: str, script_path: str) -> str:
    if not cwd or cwd == "current":
        return ""
    if cwd == "script":
        d = str(Path(script_path).parent).replace('"', '')
        return f'cd /d "{d}"\n' if script_path else ""
    return f'cd /d "{cwd.replace(chr(34), "")}"\n'


def write_launcher(alias: str, entry: dict) -> Path:
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    atype      = entry.get("type", "run")
    target     = entry.get("target") or entry.get("script", "")
    interp     = entry.get("interpreter", "")
    env        = entry.get("env", {})
    cwd        = entry.get("cwd", "")
    chain_list = entry.get("chain", [])

    self_path = Path(sys.argv[0]).resolve()
    py        = sys.executable

    if IS_WINDOWS:
        launcher_path = BIN_DIR / f"{alias}.bat"
        track = f'"{py}" "{self_path}" _track {alias} 2>nul\n'
        env_b = _env_lines_win(env)

        if atype == "run":
            cwd_b = _cwd_line_win(cwd, target)
            safe_target = target.replace('"', '')
            if entry.get("direct") or not interp:
                # Direct execution — just call the file (works for .bat, .exe, .cmd)
                body = f'"{safe_target}" %*\n'
            else:
                safe_interp = interp.replace('"', '')
                body = f'"{safe_interp}" "{safe_target}" %*\n'
        elif atype == "inline":
            cwd_b = _cwd_line_win(cwd, "") if cwd not in ("", "current", "script") else ""
            body  = f"{target} %*\n"
        elif atype in ("open", "url"):
            cwd_b = ""
            safe_target = target.replace('"', '')
            body  = f'start "" "{safe_target}"\n'
        elif atype == "chain":
            cwd_b = ""
            body  = "\n".join(
                f'call "{BIN_DIR / (a + ".bat")}"' for a in chain_list
            ) + "\n"
        else:
            raise ValueError(f"Unknown alias type: {atype}")

        content = f"@echo off\n{track}{env_b}{cwd_b}{body}"
        launcher_path.write_text(content, encoding="utf-8")

    else:
        launcher_path = BIN_DIR / alias
        track  = f'"{py}" "{self_path}" _track {alias} 2>/dev/null &\n'
        env_b  = _env_lines_unix(env)
        opener = "xdg-open" if IS_LINUX else "open"

        if atype == "run":
            cwd_b = _cwd_line_unix(cwd, target)
            if entry.get("direct") or not interp:
                body = f'{shlex.quote(target)} "$@"\n'
            else:
                body = f'{shlex.quote(interp)} {shlex.quote(target)} "$@"\n'
        elif atype == "inline":
            cwd_b = _cwd_line_unix(cwd, "") if cwd not in ("", "current", "script") else ""
            body  = f'{target} "$@"\n'
        elif atype == "open":
            cwd_b = ""
            body  = f'{opener} {shlex.quote(target)}\n'
        elif atype == "url":
            cwd_b = ""
            body  = f'{opener} {shlex.quote(target)}\n'
        elif atype == "chain":
            cwd_b = ""
            body  = "\n".join(shlex.quote(str(BIN_DIR / a)) for a in chain_list) + "\n"
        else:
            raise ValueError(f"Unknown alias type: {atype}")

        content = f"#!/usr/bin/env bash\n{track}{env_b}{cwd_b}{body}"
        launcher_path.write_text(content, encoding="utf-8")
        launcher_path.chmod(0o755)

    return launcher_path


def remove_launcher(alias: str):
    for name in [alias, f"{alias}.bat", f"{alias}.disabled", f"{alias}.bat.disabled"]:
        p = BIN_DIR / name
        if p.exists():
            p.unlink()

# ── Type / interpreter detection ──────────────────────────────────────────────

def detect_type(target: str) -> str:
    if target.startswith("http://") or target.startswith("https://"):
        return "url"
    suffix = Path(target).suffix.lower()
    if suffix in INTERPRETER_MAP:
        return "run"
    if suffix in OPEN_EXTENSIONS:
        return "open"
    # Unknown extension — attempt to run it, but warn the user
    if suffix:
        print(_y(f"  Unknown file extension '{suffix}' — will attempt to run directly."))
        print("  Use --interpreter to specify one, or --inline for shell commands.")
    return "run"


def detect_interpreter(script_path: Path) -> str:
    return INTERPRETER_MAP.get(
        script_path.suffix.lower(),
        "python3" if not IS_WINDOWS else "python",
    )


def _prompt_sh_direct(script: Path) -> bool:
    """Ask user whether to run a non-executable .sh file directly or via bash.
    Returns True if user wants direct execution (we chmod +x), False for bash."""
    print()
    print(_y(f"  '{script.name}' is not marked executable."))
    print("  How should it be run?")
    print("    [1] chmod +x and run directly  (respects shebang)")
    print("    [2] Run via bash               (current behavior)")
    while True:
        choice = input("  Choice [1/2]: ").strip()
        if choice in ("1", ""):
            script.chmod(script.stat().st_mode | 0o755)
            print(_g(f"  ✓ chmod +x applied to {script}"))
            return True
        if choice == "2":
            return False
        print("  Please enter 1 or 2.")

# ── Validators ────────────────────────────────────────────────────────────────

_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_SAFE_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def validate_alias(name: str) -> bool:
    return bool(name) and bool(_SAFE_NAME.match(name))


# validate_group is identical to validate_alias — kept as an alias for clarity
validate_group = validate_alias


def validate_url(target: str) -> bool:
    return target.startswith("http://") or target.startswith("https://")


def parse_env(env_list: list) -> dict:
    result = {}
    for item in (env_list or []):
        if "=" not in item:
            print(_y(f"  Skipping malformed --env value '{item}' — expected KEY=VALUE"))
            continue
        k, _, v = item.partition("=")
        k = k.strip()
        if not _SAFE_ENV_KEY.match(k):
            print(_y(f"  Skipping invalid env key '{k}' — use letters, digits, underscores only"))
            continue
        result[k] = v.strip()
    return result


def _arg(args, name, default=None):
    """Safe getattr with fallback — avoids repeated getattr(args, x, None) patterns."""
    val = getattr(args, name, default)
    return val if val is not None else default


def _check_alias_free(alias: str, cfg: dict):
    if not validate_alias(alias):
        print(_r(f"  '{alias}' isn't a valid name."))
        print("  Use only letters, numbers, hyphens (-), and underscores (_).")
        raise ShaliasError(1)
    if alias in cfg["aliases"]:
        print(_r(f"  '{alias}' already exists."))
        print(f"  To change it: {_tool_name()} edit {alias}")
        raise ShaliasError(1)

# ── Background update check ───────────────────────────────────────────────────

def _check_update_async(cfg: dict):
    meta = cfg.setdefault("meta", {})
    if time.time() - meta.get("last_update_check", 0) < 86400:
        return

    # Stamp the check time on the *main* thread before spawning the daemon,
    # so concurrent CLI invocations don't all fire network requests at once.
    meta["last_update_check"] = time.time()
    try:
        save_config(cfg)
    except Exception:
        pass

    def _do():
        try:
            req = urllib.request.Request(UPDATE_URL, method="GET")
            req.add_header("User-Agent", f"{_tool_name()}/{VERSION}")
            with urllib.request.urlopen(req, timeout=4) as resp:
                src = resp.read(4096).decode("utf-8", errors="ignore")
            m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', src, re.MULTILINE)
            if m and m.group(1) != VERSION:
                print(_y(
                    f"\n  {_tool_name()} {m.group(1)} is available"
                    f" (you have {VERSION}). Run: {_tool_name()} update\n"
                ))
        except Exception:
            pass

    # Fully async — never blocks the CLI
    threading.Thread(target=_do, daemon=True).start()

# ── Usage tracking (called from generated launchers) ─────────────────────────

def cmd_track(args):
    try:
        cfg = load_config()
        e = cfg["aliases"].get(args.alias)
        if e:
            e["use_count"] = e.get("use_count", 0) + 1
            e["last_used"] = datetime.now(timezone.utc).isoformat()
            save_config(cfg)
    except Exception:
        pass  # tracking failures must never surface to the user

# ── Alias summary printer ─────────────────────────────────────────────────────

def _print_alias_summary(alias: str, entry: dict, launcher: Path):
    atype = entry.get("type", "run")
    print()
    print(_g(f"  ✓ {alias}"))
    print(f"    type        : {atype}")
    if atype == "chain":
        print(f"    runs        : {' → '.join(entry.get('chain', []))}")
    elif atype in ("url", "inline"):
        print(f"    target      : {entry.get('target', '')}")
    else:
        print(f"    script      : {entry.get('script', '')}")
        if atype == "run":
            print(f"    interpreter : {entry.get('interpreter', '')}")
    if entry.get("env"):
        print(f"    env         : {' '.join(f'{k}={v}' for k, v in entry['env'].items())}")
    if entry.get("cwd"):
        print(f"    cwd         : {entry['cwd']}")
    if entry.get("group"):
        print(f"    group       : {entry['group']}")
    if entry.get("description"):
        print(f"    description : {entry['description']}")
    print(f"    launcher    : {launcher}")
    suffix = " [args...]" if atype in ("run", "inline") else ""
    print(f"\n  Run it from anywhere: {_b(alias)}{suffix}\n")

# ══════════════════════════════════════════════════════════════════════════════
# Commands
# ══════════════════════════════════════════════════════════════════════════════

def cmd_install(args):
    print(_banner())
    print(f"  Platform : {PLATFORM} ({platform.release()})")
    print(f"  Home     : {HOME}")
    print(f"  Install  : {SHALIAS_DIR}")
    print()

    SHALIAS_DIR.mkdir(parents=True, exist_ok=True)
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    self_path = Path(sys.argv[0]).resolve()
    if not self_path.exists() or self_path.suffix.lower() != ".py":
        print(_r(f"  Can't find the script at {self_path}"))
        print(f"  Run it as: python {self_path.name} install")
        raise ShaliasError(1)

    tool = _tool_name()
    interp = "python" if IS_WINDOWS else "python3"
    shalias_entry = {
        "type": "run", "script": str(self_path), "interpreter": interp,
        "description": f"{tool} itself", "use_count": 0, "env": {}, "cwd": "",
    }
    launcher = write_launcher(tool, shalias_entry)
    print(_g(f"  Launcher : {launcher}"))
    print(_g(f"  Points to: {self_path}"))

    add_to_path()

    if not CONFIG_FILE.exists():
        cfg = {"aliases": {}, "groups": {}, "meta": {"tool_name": tool}}
    else:
        cfg = load_config()
    # Store the self-script path in meta (not aliases) so it doesn't pollute
    # 'list', 'stats', 'doctor' etc., but uninstall can still find and clean it up.
    cfg.setdefault("meta", {})["tool_name"] = tool
    cfg["meta"]["self_script"] = str(self_path)
    # Clean up any legacy self-alias that older versions stored in aliases
    cfg["aliases"].pop(tool, None)
    save_config(cfg)
    print(_g(f"  Config   : {CONFIG_FILE}"))
    print()

    if IS_WINDOWS:
        print(f"  All set! Open a new cmd window and try: {tool} list")
    else:
        print(f"  All set! Reload your shell, then try: {tool} list")
        for rc in _unix_shell_configs():
            if rc.name == "config.fish":
                print("    (fish) open a new terminal or run: exec fish")
            else:
                print(f"    source {rc}")
    print()


def cmd_add(args):
    cfg = load_config()
    _check_update_async(cfg)

    # ── inline command ────────────────────────────────────────────────────────
    if _arg(args, "inline", False):
        alias = args.alias
        if not alias:
            print(_r("  --alias is required for inline commands."))
            raise ShaliasError(1)
        _check_alias_free(alias, cfg)
        entry = {
            "type":        "inline",
            "target":      args.script,
            "description": args.description or "",
            "env":         parse_env(_arg(args, "env") or []),
            "cwd":         _arg(args, "cwd") or "",
            "use_count":   0,
        }
        if _arg(args, "group"):
            entry["group"] = args.group
        backup_config()
        cfg["aliases"][alias] = entry
        save_config(cfg)
        launcher = write_launcher(alias, entry)
        _print_alias_summary(alias, entry, launcher)
        return

    # ── auto-detect type ──────────────────────────────────────────────────────
    raw   = args.script
    atype = (_arg(args, "type") or detect_type(raw)).lower()

    if atype not in ALIAS_TYPES:
        print(_r(f"  Unknown type '{atype}'. Options: {', '.join(ALIAS_TYPES)}"))
        raise ShaliasError(1)

    group = (_arg(args, "group") or "").strip()
    if group and not validate_group(group):
        print(_r(f"  Invalid group name '{group}'."))
        print("  Letters, numbers, hyphens, and underscores only.")
        raise ShaliasError(1)

    # ── URL ───────────────────────────────────────────────────────────────────
    if atype == "url":
        if not validate_url(raw):
            print(_r(f"  Doesn't look like a URL: {raw}"))
            print("  URLs need to start with http:// or https://")
            raise ShaliasError(1)
        alias = args.alias
        if not alias:
            print(_r("  --alias is required for URL aliases."))
            raise ShaliasError(1)
        _check_alias_free(alias, cfg)
        entry = {
            "type": "url", "target": raw,
            "description": args.description or "",
            "use_count": 0, "env": {}, "cwd": "",
        }
        if group:
            entry["group"] = group
        backup_config()
        cfg["aliases"][alias] = entry
        save_config(cfg)
        launcher = write_launcher(alias, entry)
        _print_alias_summary(alias, entry, launcher)
        return

    # ── file-based (run / open) ───────────────────────────────────────────────
    script = Path(raw).resolve()
    if not script.exists():
        print(_r(f"  File not found: {script}"))
        if " " in raw:
            print(f'  Tip: quote paths with spaces: {_tool_name()} add "{raw}" ...')
        elif not Path(raw).suffix:
            print("  If this is a shell command, use --inline instead.")
        raise ShaliasError(1)

    alias = args.alias or script.stem
    _check_alias_free(alias, cfg)

    base = {
        "description": args.description or "",
        "use_count":   0,
        "env":         parse_env(_arg(args, "env") or []),
        "cwd":         _arg(args, "cwd") or "",
    }
    if group:
        base["group"] = group

    if atype == "open":
        entry = {**base, "type": "open", "script": str(script)}
    else:
        interp = _arg(args, "interpreter") or detect_interpreter(script)
        direct = False
        # Shell script direct-execution handling (Unix only)
        if not IS_WINDOWS and script.suffix.lower() == ".sh" and not _arg(args, "interpreter"):
            if os.access(script, os.X_OK):
                direct = True
                interp = ""
            else:
                direct = _prompt_sh_direct(script)
                if direct:
                    interp = ""
        entry = {**base, "type": "run", "script": str(script), "interpreter": interp}
        if direct:
            entry["direct"] = True

    backup_config()
    cfg["aliases"][alias] = entry
    save_config(cfg)
    launcher = write_launcher(alias, entry)
    _print_alias_summary(alias, entry, launcher)


def cmd_chain(args):
    cfg   = load_config()
    name  = args.name
    steps = args.run

    _check_alias_free(name, cfg)

    missing = [s for s in steps if s not in cfg["aliases"]]
    if missing:
        print(_r(f"  These aliases don't exist yet: {', '.join(missing)}"))
        print("  Add them first, then chain them.")
        raise ShaliasError(1)

    disabled = [s for s in steps if not cfg["aliases"][s].get("enabled", True)]
    if disabled:
        print(_y(f"  Warning: these chain members are currently disabled: {', '.join(disabled)}"))
        print("  The chain will still be created — re-enable them before running it.")
    entry = {
        "type":        "chain",
        "chain":       steps,
        "description": args.description or "",
        "use_count":   0,
        "env":         {},
        "cwd":         "",
    }
    if _arg(args, "group"):
        entry["group"] = args.group
    backup_config()
    cfg["aliases"][name] = entry
    save_config(cfg)
    launcher = write_launcher(name, entry)
    _print_alias_summary(name, entry, launcher)


def cmd_clone(args):
    cfg = load_config()
    src = args.source
    dst = args.dest

    if src not in cfg["aliases"]:
        print(_r(f"  '{src}' doesn't exist. Nothing to clone."))
        raise ShaliasError(1)
    _check_alias_free(dst, cfg)

    entry = dict(cfg["aliases"][src])
    entry["use_count"] = 0
    entry.pop("last_used", None)
    # A clone starts unlocked regardless of the source's lock state
    entry.pop("locked", None)

    backup_config()
    cfg["aliases"][dst] = entry
    save_config(cfg)
    write_launcher(dst, entry)
    print(_g(f"\n  ✓ Cloned '{src}' → '{dst}'"))
    print(f"    Tweak it with: {_tool_name()} edit {dst}\n")


def cmd_remove(args):
    cfg   = load_config()
    alias = args.alias

    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found. Try: {_tool_name()} list"))
        raise ShaliasError(1)
    if cfg["aliases"][alias].get("locked"):
        print(_r(f"  '{alias}' is locked. Unlock it first: {_tool_name()} unfreeze {alias}"))
        raise ShaliasError(1)

    backup_config()
    remove_launcher(alias)
    del cfg["aliases"][alias]
    save_config(cfg)
    print(_g(f"  ✓ Removed '{alias}'"))


def cmd_list(args):
    cfg = load_config()
    _check_update_async(cfg)

    aliases      = cfg.get("aliases", {})
    group_filter = _arg(args, "group")
    sort_by      = _arg(args, "sort")
    json_out     = _arg(args, "json", False)
    check        = _arg(args, "check", False)

    if group_filter:
        aliases = {k: v for k, v in aliases.items()
                   if v.get("group", "") == group_filter}

    if sort_by == "recent":
        aliases = dict(sorted(aliases.items(),
                              key=lambda x: x[1].get("last_used", ""), reverse=True))
    elif sort_by == "uses":
        aliases = dict(sorted(aliases.items(),
                              key=lambda x: x[1].get("use_count", 0), reverse=True))
    else:
        aliases = dict(sorted(aliases.items()))

    # Broken-alias check is opt-in — keeps list instant
    if check:
        broken = [
            (a, i.get("script", ""))
            for a, i in aliases.items()
            if i.get("type") == "run"
            and i.get("enabled", True)          # skip disabled — their launcher is intentionally gone
            and not Path(i.get("script", "x")).exists()
        ]
        if broken:
            tn = _tool_name()
            print()
            print(_y("  Some aliases point to missing files:"))
            for a, t in broken:
                print(f"    {a:<20} → {t}")
            print(f"  Run '{tn} doctor' for the full breakdown.\n")

    if not aliases:
        print()
        tn = _tool_name()
        if group_filter:
            print(f"  No aliases in group '{group_filter}'.")
        else:
            print("  Nothing registered yet.")
            print(f"  Add a script  : {tn} add myscript.py")
            print(f"  Add a URL     : {tn} add https://example.com --alias ex")
            print(f"  Inline command: {tn} add 'git log --oneline -5' --alias gl --inline")
        print()
        return

    if json_out:
        print(json.dumps(aliases, indent=2))
        return

    grouped   = {}
    ungrouped = {}
    for alias, info in aliases.items():
        g = info.get("group", "")
        if g:
            grouped.setdefault(g, {})[alias] = info
        else:
            ungrouped[alias] = info

    header  = f"  {'ALIAS':<20} {'TYPE':<8} {'STATUS':<8} {'USES':<6} {'GROUP':<14} DESCRIPTION / TARGET"
    divider = "  " + "─" * 95

    def _row(alias, info):
        atype = info.get("type", "run")
        desc  = info.get("description", "") or ""
        grp   = info.get("group", "")
        uses  = str(info.get("use_count", 0))
        lock  = " 🔒" if info.get("locked") else ""
        dis   = " ○" if not info.get("enabled", True) else ""

        if atype in ("url", "inline"):
            target = info.get("target", "")
        elif atype == "chain":
            target = " → ".join(info.get("chain", []))
        else:
            target = info.get("script", "")

        ok     = atype in ("url", "inline", "chain") or Path(target).exists()
        if not info.get("enabled", True):
            status = _d("disabled")
            raw_status = "disabled"
        else:
            status = _g("ok") if ok else _r("missing")
            raw_status = "ok" if ok else "missing"
        label  = desc[:30] if desc else _d(target[:40])

        # pad status accounting for invisible color codes
        pad = " " * max(0, 8 - len(raw_status))
        print(f"  {alias + lock + dis:<20} {atype:<8} {status}{pad} {uses:<6} {grp:<14} {label}")

    print()
    print(_b(header))
    print(divider)
    for alias, info in ungrouped.items():
        _row(alias, info)
    for grp_name, members in sorted(grouped.items()):
        if ungrouped:
            print()
        print(_cy(f"  [{grp_name}]"))
        for alias, info in sorted(members.items()):
            _row(alias, info)

    total = len(aliases)
    tn = _tool_name()
    print()
    print(_d(
        f"  {total} alias{'es' if total != 1 else ''}"
        f"  ·  {tn} search <term>"
        f"  ·  {tn} list --check"
        f"  ·  {tn} doctor"
    ))
    print()


def cmd_search(args):
    cfg   = load_config()
    query = args.query.lower().strip()

    if not query:
        print(_r("  Search query can't be empty."))
        raise ShaliasError(1)

    found = {}
    for alias, info in cfg.get("aliases", {}).items():
        chain_str = " ".join(info.get("chain", []))
        haystack = " ".join([
            alias,
            info.get("description", "") or "",
            info.get("target", "") or "",
            info.get("script", "") or "",
            info.get("group", "") or "",
            info.get("interpreter", "") or "",
            chain_str,
        ]).lower()
        if query in haystack:
            found[alias] = info

    if not found:
        print(f"\n  No results for '{args.query}'.\n")
        return

    print(f"\n  {len(found)} result(s) for '{_b(args.query)}':\n")
    print(f"  {'ALIAS':<20} {'TYPE':<8} {'USES':<6} {'GROUP':<14} TARGET / DESCRIPTION")
    print("  " + "─" * 85)
    for alias, info in sorted(found.items()):
        atype  = info.get("type", "run")
        desc   = info.get("description", "") or ""
        grp    = info.get("group", "")
        uses   = str(info.get("use_count", 0))
        target = info.get("target", "") if atype in ("url", "inline") else info.get("script", "")
        label  = desc[:30] if desc else _d(target[:40])
        print(f"  {alias:<20} {atype:<8} {uses:<6} {grp:<14} {label}")
    print()


def cmd_doctor(args):
    cfg     = load_config()
    aliases = cfg.get("aliases", {})
    do_fix  = _arg(args, "fix", False)

    if not aliases:
        print("\n  No aliases registered — nothing to check.\n")
        return

    ok_count = missing_count = warning_count = fixed_count = disabled_count = 0
    to_remove = []
    total = len(aliases)  # snapshot before --fix removes anything

    print("\n  Running diagnostics...\n")
    print(f"  {'ALIAS':<20} {'STATUS':<14} DETAIL")
    print("  " + "─" * 80)

    for alias, info in sorted(aliases.items()):
        atype   = info.get("type", "run")
        target  = info.get("target", "") if atype in ("url", "inline") else info.get("script", "")
        enabled = info.get("enabled", True)

        if IS_WINDOWS:
            launcher          = BIN_DIR / f"{alias}.bat"
            disabled_launcher = BIN_DIR / f"{alias}.bat.disabled"
        else:
            launcher          = BIN_DIR / alias
            disabled_launcher = BIN_DIR / f"{alias}.disabled"

        # Disabled aliases: launcher was intentionally renamed — not a warning
        if not enabled:
            if disabled_launcher.exists():
                print(f"  {alias:<20} {_d('disabled'):<22}  {_d(target[:50])}")
            else:
                print(f"  {alias:<20} {_y('disabled/no file'):<22}  {_d(target[:50])}")
                warning_count += 1
            disabled_count += 1
            continue

        # Active alias but launcher file missing
        if not launcher.exists():
            tn = _tool_name()
            print(f"  {alias:<20} {_y('no launcher'):<22}  re-add, or run: {tn} doctor --fix")
            warning_count += 1
            continue

        # Chain: verify every member alias still exists and is enabled
        if atype == "chain":
            steps   = info.get("chain", [])
            broken  = [s for s in steps if s not in aliases]
            disabld = [s for s in steps if s in aliases and not aliases[s].get("enabled", True)]
            detail  = " → ".join(steps)
            if broken:
                print(f"  {alias:<20} {_y('broken chain'):<22}  missing members: {', '.join(broken)}")
                warning_count += 1
            elif disabld:
                print(f"  {alias:<20} {_y('chain/disabled'):<22}  disabled members: {', '.join(disabld)}")
                warning_count += 1
            else:
                print(f"  {alias:<20} {_g('ok'):<22}  {_d(detail)}")
                ok_count += 1
            continue

        # URL / inline: nothing more to check
        if atype in ("url", "inline"):
            print(f"  {alias:<20} {_g('ok'):<22}  {_d(target[:50])}")
            ok_count += 1
            continue

        # run alias: check script file exists
        if not target:
            print(f"  {alias:<20} {_r('no target'):<22}  no script path in config")
            warning_count += 1
            continue

        if not Path(target).exists():
            missing_count += 1
            if do_fix:
                to_remove.append(alias)
                print(f"  {alias:<20} {_r('removed'):<22}  {_d(target)}")
                fixed_count += 1
            else:
                print(f"  {alias:<20} {_r('missing'):<22}  {_d(target)}")
            continue

        # run alias: check interpreter is on PATH (skip for direct-exec scripts)
        if not info.get("direct"):
            interp_raw = (info.get("interpreter") or "").strip()
            interp_bin = interp_raw.split()[0] if interp_raw else ""
            if interp_bin and not shutil.which(interp_bin):
                print(f"  {alias:<20} {_y('no interpreter'):<22}  '{interp_bin}' not found in PATH")
                warning_count += 1
                continue

        print(f"  {alias:<20} {_g('ok'):<22}  {_d(target)}")
        ok_count += 1

    # Apply --fix: show what will be removed and confirm, then save config first
    # (so a save failure doesn't leave launchers deleted with config intact)
    if do_fix and to_remove:
        print()
        print(_y(f"  The following {len(to_remove)} alias(es) will be permanently removed:"))
        for a in to_remove:
            print(f"    {_r(a)}")
        try:
            confirm = input("\n  Proceed? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n  Aborted.")
            return
        if confirm != "y":
            print("  Aborted — nothing changed.")
            return
        backup_config()
        for alias in to_remove:
            del cfg["aliases"][alias]
        save_config(cfg)
        for alias in to_remove:
            remove_launcher(alias)

    # Post-fix: adjust missing_count to reflect what was actually fixed
    remaining_missing = missing_count - fixed_count

    print()
    print("  ── Summary " + "─" * 40)
    print(f"  Checked      : {total}")
    print(f"  {_g('OK')}          : {ok_count}")
    if disabled_count:
        print(f"  Disabled     : {disabled_count}")
    print(f"  Missing      : {remaining_missing}")
    print(f"  Warnings     : {warning_count}")
    if do_fix:
        print(f"  Fixed        : {fixed_count}")
    if (remaining_missing > 0 or warning_count) and not do_fix:
        tn = _tool_name()
        print()
        print(f"  Fix script path  : {tn} edit <alias> --script <new-path>")
        print(f"  Fix interpreter  : {tn} edit <alias> --interpreter <cmd>")
        print(f"  Remove broken    : {tn} doctor --fix")
    print()


def cmd_edit(args):
    cfg   = load_config()
    alias = args.alias

    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found. Try: {_tool_name()} list"))
        raise ShaliasError(1)
    if cfg["aliases"][alias].get("locked"):
        print(_r(f"  '{alias}' is locked. Unlock with: {_tool_name()} unfreeze {alias}"))
        raise ShaliasError(1)

    info  = dict(cfg["aliases"][alias])
    atype = info.get("type", "run")

    # Interactive mode when no field flags are given
    field_flags = [
        _arg(args, "new_alias"),
        _arg(args, "script"),
        _arg(args, "interpreter"),
        _arg(args, "description"),
        _arg(args, "group"),
        _arg(args, "type"),
        _arg(args, "env_remove"),
    ]
    interactive = not any(f is not None for f in field_flags)

    if interactive:
        print(f"\n  Editing: {_b(alias)}")
        print(_d("  Hit Enter to keep the current value. Space + Enter to clear a field.\n"))

        def _prompt(label, current):
            val = input(f"  {label:<16} [{current}]: ").strip()
            if val == " ":
                return ""
            return val if val else current

        new_alias_i = _prompt("alias name", alias)

        new_type_i = atype
        while True:
            nt = _prompt("type", atype)
            if nt in ALIAS_TYPES:
                new_type_i = nt
                break
            elif nt == atype:
                break
            print(_y(f"  Options: {', '.join(ALIAS_TYPES)}"))

        if new_type_i in ("url", "inline"):
            new_script_i = _prompt("target", info.get("target", ""))
        else:
            new_script_i = _prompt("script path", info.get("script", ""))

        new_interp_i = ""
        if new_type_i == "run":
            new_interp_i = _prompt("interpreter", info.get("interpreter", ""))

        new_desc_raw = input(f"  {'description':<16} [{info.get('description', '')}]: ").strip()
        new_desc     = new_desc_raw if new_desc_raw else info.get("description", "")
        if new_desc_raw == " ":
            new_desc = ""

        new_group_raw = input(f"  {'group':<16} [{info.get('group', '') or 'none'}]: ").strip()
        new_group     = new_group_raw if new_group_raw else info.get("group", "")
        if new_group_raw == " ":
            new_group = ""

        new_cwd_raw = input(f"  {'cwd':<16} [{info.get('cwd', '') or 'none'}]: ").strip()
        new_cwd     = new_cwd_raw if new_cwd_raw else info.get("cwd", "")
        if new_cwd_raw == " ":
            new_cwd = ""

        print()
        src_target = info.get("script", info.get("target", ""))
        args.new_alias   = new_alias_i  if new_alias_i  != alias        else None
        args.type        = new_type_i   if new_type_i   != atype         else None
        args.script      = new_script_i if new_script_i != src_target    else None
        args.interpreter = new_interp_i if new_interp_i != info.get("interpreter", "") else None
        args.description = new_desc
        args.group       = new_group
        args.cwd         = new_cwd

    # Apply changes
    if _arg(args, "type") and args.type in ALIAS_TYPES:
        atype = args.type
        info["type"] = atype

    if _arg(args, "script"):
        if atype in ("url", "inline"):
            if atype == "url" and not validate_url(args.script):
                print(_r(f"  Not a valid URL: {args.script}"))
                raise ShaliasError(1)
            info["target"] = args.script
            info.pop("script", None)
        else:
            new_script = Path(args.script).resolve()
            if not new_script.exists():
                print(_r(f"  File not found: {new_script}"))
                raise ShaliasError(1)
            info["script"] = str(new_script)
            info.pop("target", None)

    if _arg(args, "interpreter") is not None:
        if atype != "run":
            print(_y(f"  --interpreter is ignored for type '{atype}'"))
        else:
            info["interpreter"] = args.interpreter

    if _arg(args, "description") is not None:
        info["description"] = args.description

    if _arg(args, "group") is not None:
        g = args.group.strip()
        if g and not validate_group(g):
            print(_r(f"  Invalid group name '{g}'"))
            raise ShaliasError(1)
        if g:
            info["group"] = g
        else:
            info.pop("group", None)

    if _arg(args, "cwd") is not None:
        info["cwd"] = args.cwd or ""

    if _arg(args, "env"):
        info["env"] = {**info.get("env", {}), **parse_env(args.env)}

    if _arg(args, "env_remove"):
        env_dict = info.get("env", {})
        for key in args.env_remove:
            key = key.strip()
            if key in env_dict:
                del env_dict[key]
                print(_g(f"  ✓ Removed env var '{key}'"))
            else:
                print(_y(f"  '{key}' not found in env vars for '{alias}' — skipping"))
        info["env"] = env_dict

    # Handle rename — validate everything BEFORE touching the filesystem
    new_alias = _arg(args, "new_alias") or alias
    if new_alias != alias:
        if not validate_alias(new_alias):
            print(_r(f"  Invalid alias name '{new_alias}'"))
            raise ShaliasError(1)
        if new_alias in cfg["aliases"]:
            print(_r(f"  '{new_alias}' already exists."))
            raise ShaliasError(1)

    backup_config()
    remove_launcher(alias)
    if new_alias != alias:
        del cfg["aliases"][alias]
    cfg["aliases"][new_alias] = info
    save_config(cfg)
    write_launcher(new_alias, info)

    label = f"'{alias}'" + (f" → '{new_alias}'" if new_alias != alias else "")
    print(_g(f"  ✓ Updated {label}"))

    # Show updated list after edit completes
    cmd_list(SimpleNamespace(group=None, json=False, sort=None, check=False))


def cmd_rename(args):
    cfg = load_config()
    old = args.old_alias
    new = args.new_alias

    if old not in cfg["aliases"]:
        print(_r(f"  '{old}' not found."))
        raise ShaliasError(1)
    if cfg["aliases"][old].get("locked"):
        print(_r(f"  '{old}' is locked 🔒. Unlock it first: {_tool_name()} unfreeze {old}"))
        raise ShaliasError(1)
    if new in cfg["aliases"]:
        print(_r(f"  '{new}' already exists."))
        raise ShaliasError(1)
    if not validate_alias(new):
        print(_r(f"  '{new}' isn't a valid name."))
        raise ShaliasError(1)

    backup_config()
    entry = cfg["aliases"].pop(old)
    cfg["aliases"][new] = entry
    remove_launcher(old)
    write_launcher(new, entry)
    save_config(cfg)
    print(_g(f"  ✓ Renamed '{old}' → '{new}'"))


def cmd_freeze(args):
    cfg   = load_config()
    alias = args.alias
    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found."))
        raise ShaliasError(1)
    if cfg["aliases"][alias].get("locked"):
        print(_y(f"  '{alias}' is already locked 🔒"))
        return
    backup_config()
    cfg["aliases"][alias]["locked"] = True
    save_config(cfg)
    print(_g(f"  ✓ '{alias}' is now locked 🔒"))


def cmd_unfreeze(args):
    cfg   = load_config()
    alias = args.alias
    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found."))
        raise ShaliasError(1)
    if not cfg["aliases"][alias].get("locked"):
        print(_y(f"  '{alias}' is not locked — nothing to do."))
        return
    backup_config()
    cfg["aliases"][alias].pop("locked", None)
    save_config(cfg)
    print(_g(f"  ✓ '{alias}' is unlocked"))


def cmd_run(args):
    cfg      = load_config()
    aliases  = args.aliases
    parallel = _arg(args, "parallel", False)

    for alias in aliases:
        if alias not in cfg["aliases"]:
            print(_r(f"  '{alias}' not found."))
            raise ShaliasError(1)
        if not cfg["aliases"][alias].get("enabled", True):
            print(_r(f"  '{alias}' is disabled. Enable it first: {_tool_name()} enable {alias}"))
            raise ShaliasError(1)

    def _run_one(alias):
        launcher = BIN_DIR / (f"{alias}.bat" if IS_WINDOWS else alias)
        if not launcher.exists():
            print(_r(f"  Launcher missing for '{alias}'. Try: {_tool_name()} doctor --fix"))
            return
        subprocess.run([str(launcher)], check=False)

    if parallel and len(aliases) > 1:
        with ThreadPoolExecutor() as ex:
            list(ex.map(_run_one, aliases))
    else:
        for alias in aliases:
            _run_one(alias)


def cmd_run_group(args):
    cfg     = load_config()
    group   = args.group
    all_aliases = cfg.get("aliases", {})
    members = [a for a, i in all_aliases.items() if i.get("group") == group]
    if not members:
        print(_r(f"  No aliases in group '{group}'."))
        raise ShaliasError(1)
    for alias in sorted(members):
        info = all_aliases[alias]
        if not info.get("enabled", True):
            print(_y(f"  Skipping '{alias}' (disabled)"))
            continue
        launcher = BIN_DIR / (f"{alias}.bat" if IS_WINDOWS else alias)
        if not launcher.exists():
            print(_y(f"  Skipping '{alias}' — launcher missing (run: {_tool_name()} doctor --fix)"))
            continue
        subprocess.run([str(launcher)], check=False)


def cmd_stats(args):
    cfg     = load_config()
    aliases = cfg.get("aliases", {})

    if not aliases:
        print("\n  No aliases yet.\n")
        return

    tracked = [(a, i) for a, i in aliases.items() if i.get("use_count", 0) > 0]
    tracked.sort(key=lambda x: x[1].get("use_count", 0), reverse=True)

    print()
    print(_b("  Usage Stats"))
    print("  " + "─" * 55)

    if not tracked:
        print("  Nothing run yet — go use some aliases!")
    else:
        for alias, info in tracked:
            bar  = "█" * min(info["use_count"], 30)
            last = info.get("last_used", "never")[:10]
            print(f"  {alias:<20} {bar:<32} {info['use_count']} runs  (last: {last})")

    print()
    total = sum(i.get("use_count", 0) for i in aliases.values())
    print(f"  Total: {total} runs across {len(aliases)} aliases")
    print()


def cmd_export(args):
    cfg  = load_config()
    path = Path(args.output)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent or "."), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        shutil.move(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print(_g(f"  ✓ Exported to {path}"))


def cmd_import(args):
    path    = Path(args.input)
    dry_run = _arg(args, "dry_run", False)

    if not path.exists():
        print(_r(f"  File not found: {path}"))
        raise ShaliasError(1)

    try:
        with open(path, "r", encoding="utf-8") as f:
            imported = json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        print(_r(f"  Couldn't read {path}: {e}"))
        raise ShaliasError(1)

    aliases = imported.get("aliases", {})
    if not aliases:
        print(_y("  No aliases found in the file."))
        return

    # Validate each alias before committing anything
    invalid = []
    for alias, info in aliases.items():
        if not validate_alias(alias):
            invalid.append(f"'{alias}' — invalid name")
        elif info.get("type") not in ALIAS_TYPES:
            invalid.append(f"'{alias}' — unknown type '{info.get('type')}'")
    if invalid:
        print(_r("  Import aborted — invalid entries found:"))
        for msg in invalid:
            print(f"    {msg}")
        raise ShaliasError(1)

    print(f"\n  {'DRY RUN — ' if dry_run else ''}Importing {len(aliases)} alias(es):\n")
    for alias, info in aliases.items():
        print(f"    {alias:<20} {info.get('type', 'run'):<8} "
              f"{info.get('script', info.get('target', ''))}")

    if dry_run:
        print("\n  (dry run — nothing was changed)\n")
        return

    cfg = load_config()
    backup_config()
    skipped = 0
    for alias, info in aliases.items():
        if alias in cfg["aliases"]:
            print(_y(f"  Skipping '{alias}' — already exists (use 'edit' to update)"))
            skipped += 1
            continue
        cfg["aliases"][alias] = info
        write_launcher(alias, info)
    save_config(cfg)
    imported_count = len(aliases) - skipped
    print(_g(f"\n  ✓ Imported {imported_count} alias(es)"))
    if skipped:
        print(_y(f"  Skipped {skipped} (already existed)"))
    print()


def cmd_update(args):
    print("  Checking for updates...")
    try:
        req = urllib.request.Request(UPDATE_URL, method="GET")
        req.add_header("User-Agent", f"{_tool_name()}/{VERSION}")
        with urllib.request.urlopen(req, timeout=8) as resp:
            remote_src = resp.read().decode("utf-8")

        m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', remote_src, re.MULTILINE)
        if not m:
            print(_y("  Couldn't parse the remote version — try again later."))
            return

        remote_ver = m.group(1)
        if remote_ver == VERSION:
            print(_g(f"  You're already on the latest version ({VERSION})."))
            return

        # Basic sanity check: must look like a Python script
        if "def main(" not in remote_src or "import" not in remote_src:
            print(_r("  Downloaded file doesn't look like a valid shalias script — aborting."))
            return

        print(_y(f"  New version: {remote_ver}  (you have {VERSION})"))
        self_path = Path(sys.argv[0]).resolve()

        # Write atomically via a temp file so a mid-write failure doesn't corrupt the script
        fd, tmp = tempfile.mkstemp(dir=str(self_path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(remote_src)
            shutil.move(tmp, self_path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        print(_g(f"  ✓ Updated to {remote_ver}"))

    except Exception as e:
        print(_r(f"  Update failed: {e}"))


def cmd_completion(args):
    shell   = args.shell.lower()
    cfg     = load_config()
    aliases = list(cfg.get("aliases", {}).keys())
    # Only include alias names that are safe for shell embedding (they should all pass
    # validate_alias, but double-check to be defensive)
    aliases = [a for a in aliases if validate_alias(a)]
    names   = " ".join(aliases)
    tn      = _tool_name()
    cmds    = ("add chain clone remove list search run run-group stats doctor edit rename "
               "freeze unfreeze export import update completion config rename-tool which "
               "enable disable version uninstall")

    if shell == "bash":
        fn = f"_{tn}_complete"
        print(f"""# {tn} bash completion
# Add to ~/.bashrc:  source <({tn} completion bash)
{fn}() {{
  local cur="${{COMP_WORDS[COMP_CWORD]}}"
  local cmds="{cmds}"
  local aliases="{names}"
  if [ "${{COMP_CWORD}}" -eq 1 ]; then
    COMPREPLY=( $(compgen -W "$cmds" -- "$cur") )
  else
    COMPREPLY=( $(compgen -W "$aliases" -- "$cur") )
  fi
}}
complete -F {fn} {tn}""")

    elif shell == "zsh":
        print(f"""# {tn} zsh completion
# Add to ~/.zshrc:  source <({tn} completion zsh)
_{tn}() {{
  local -a cmds aliases
  cmds=({cmds})
  aliases=({names})
  _arguments '1:command:($cmds)' '2:alias:($aliases)'
}}
compdef _{tn} {tn}""")

    elif shell == "fish":
        fish_cmds = "\n".join(
            f"complete -c {tn} -f -n '__fish_use_subcommand' -a '{cmd}'"
            for cmd in cmds.split()
        )
        fish_aliases = "\n".join(
            f"complete -c {tn} -f -n '__fish_seen_subcommand_from run remove edit rename freeze unfreeze clone disable enable which' -a '{a}'"
            for a in aliases
        ) if aliases else "# no aliases registered yet"
        fish_path = Path.home() / ".config" / "fish" / "completions" / f"{tn}.fish"
        print(f"""# {tn} fish completion
# Save to: {fish_path}
# Or run:  {tn} completion fish > {fish_path}

{fish_cmds}

{fish_aliases}""")

    else:
        print(_r(f"  Unknown shell '{shell}'. Options: bash, zsh, fish"))


def cmd_config(args):
    if not CONFIG_FILE.exists():
        print(_y(f"  No config file yet. Run: {_tool_name()} install"))
        return
    if IS_WINDOWS:
        subprocess.run(["notepad", str(CONFIG_FILE)])
    elif IS_MACOS:
        subprocess.run(["open", str(CONFIG_FILE)])
    else:
        editor = os.environ.get("EDITOR", "nano")
        # Split editor in case it has flags (e.g. EDITOR="vim -u NONE")
        editor_parts = shlex.split(editor)
        subprocess.run([*editor_parts, str(CONFIG_FILE)])


def cmd_uninstall(args):
    tn = _tool_name()
    print(f"\n  Removing {tn} from PATH...")
    remove_from_path()

    # Remove all launchers in bin dir
    if BIN_DIR.exists():
        shutil.rmtree(BIN_DIR)
        print(_g("  ✓ Launchers removed"))

    # Remove the tool's own launcher — path stored in meta.self_script
    if CONFIG_FILE.exists():
        try:
            cfg = load_config()
            # Clean up any legacy self-alias stored in aliases by older versions
            removed_self = False
            self_script = cfg.get("meta", {}).get("self_script", "")
            for name in list(cfg["aliases"].keys()):
                entry = cfg["aliases"][name]
                if entry.get("script", "") == self_script or name == tn:
                    del cfg["aliases"][name]
                    removed_self = True
            cfg.get("meta", {}).pop("self_script", None)
            if removed_self or self_script:
                save_config(cfg)
        except Exception:
            pass  # best-effort — don't fail uninstall over this

    print()
    print(f"  Your aliases are still saved at {CONFIG_FILE}")
    print("  Delete it manually if you want a completely clean slate.")
    print()
    if IS_WINDOWS:
        print(_y("  ⚠  Open a NEW terminal window for the PATH change to take effect."))
        print(f"  In your current window, '{tn}' may still appear to work")
        print("  because cmd.exe caches PATH at startup.")
    print()
    print("  Bye! o/")
    print()

def cmd_rename_tool(args):
    new_name = args.new_name.strip()
    if not validate_alias(new_name):
        print(_r(f"  '{new_name}' isn't a valid name."))
        print("  Use only letters, numbers, hyphens (-), and underscores (_).")
        raise ShaliasError(1)

    cfg      = load_config()
    old_name = cfg["meta"].get("tool_name", "shalias")

    if new_name == old_name:
        print(_y(f"  The tool is already called '{old_name}'. Nothing to do."))
        return

    self_path = Path(sys.argv[0]).resolve()
    if not self_path.exists():
        print(_r(f"  Can't locate the script at {self_path}"))
        raise ShaliasError(1)

    # Create new launcher
    interp = "python" if IS_WINDOWS else "python3"
    entry = {
        "type": "run", "script": str(self_path), "interpreter": interp,
        "description": f"{new_name} itself", "use_count": 0, "env": {}, "cwd": "",
    }
    write_launcher(new_name, entry)
    print(_g(f"  ✓ New launcher created: {BIN_DIR / new_name}"))

    # Remove old launcher (but only if it pointed to this script)
    old_launcher = BIN_DIR / (f"{old_name}.bat" if IS_WINDOWS else old_name)
    if old_launcher.exists():
        old_launcher.unlink()
        print(_g(f"  ✓ Old launcher removed: {old_launcher}"))

    # Update PATH marker in shell rc files on Unix
    if not IS_WINDOWS:
        for rc in _unix_shell_configs():
            try:
                content = rc.read_text(encoding="utf-8")
                # PATH line doesn't need changing — BIN_DIR is the same
                # but update any shalias-named references in comments if present
                # (we only touch lines with the old tool name as a word boundary)
                updated = re.sub(
                    rf'\b{re.escape(old_name)}\b(?!\s*itself)',
                    new_name,
                    content
                )
                if updated != content:
                    rc.write_text(updated, encoding="utf-8")
                    print(_g(f"  ✓ Updated references in {rc}"))
            except IOError:
                pass

    # Save new name to config, keep self_script current, remove any legacy self-alias
    cfg["meta"]["tool_name"] = new_name
    cfg["meta"]["self_script"] = str(self_path)
    cfg["aliases"].pop(old_name, None)  # remove legacy self-alias if it exists
    save_config(cfg)

    # Bust the lru_cache so subsequent calls in this process return the new name
    _tool_name.cache_clear()

    print()
    print(_g(f"  ✓ Tool renamed: '{old_name}' → '{new_name}'"))
    print()
    print(f"  Reload your shell (or open a new terminal), then use: {_b(new_name)}")
    if not IS_WINDOWS:
        for rc in _unix_shell_configs():
            if rc.name == "config.fish":
                print("    (fish) open a new terminal or run: exec fish")
            else:
                print(f"    source {rc}")
    print()


def cmd_which(args):
    cfg   = load_config()
    alias = args.alias

    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found. Try: {_tool_name()} list"))
        raise ShaliasError(1)

    info     = cfg["aliases"][alias]
    atype    = info.get("type", "run")
    launcher = BIN_DIR / (f"{alias}.bat" if IS_WINDOWS else alias)
    disabled_launcher = BIN_DIR / (f"{alias}.bat.disabled" if IS_WINDOWS else f"{alias}.disabled")

    print()
    print(_b(f"  {alias}"))
    print(f"    type        : {atype}")
    if atype == "chain":
        print(f"    runs        : {' → '.join(info.get('chain', []))}")
    elif atype in ("url", "inline"):
        print(f"    target      : {info.get('target', '')}")
    else:
        print(f"    script      : {info.get('script', '')}")
        if atype == "run":
            if info.get("direct"):
                print("    execution   : direct (chmod +x)")
            else:
                print(f"    interpreter : {info.get('interpreter', '')}")
    if info.get("env"):
        print(f"    env         : {' '.join(f'{k}={v}' for k, v in info['env'].items())}")
    if info.get("cwd"):
        print(f"    cwd         : {info['cwd']}")
    if info.get("group"):
        print(f"    group       : {info['group']}")
    if info.get("description"):
        print(f"    description : {info['description']}")
    if info.get("locked"):
        print("    locked      : yes 🔒")

    enabled = info.get("enabled", True)
    if not enabled:
        print(f"    status      : {_y('disabled ○')}")
        if disabled_launcher.exists():
            print(f"    launcher    : {disabled_launcher}  {_d('(disabled)')}")
        else:
            print(f"    launcher    : {_r('missing')}")
    else:
        print(f"    status      : {_g('enabled')}")
        if launcher.exists():
            print(f"    launcher    : {_g(str(launcher))}")
        else:
            print(f"    launcher    : {_r('missing — run: ' + _tool_name() + ' doctor --fix')}")

    uses     = info.get("use_count", 0)
    last     = info.get("last_used", "never")
    if isinstance(last, str) and len(last) > 10:
        last = last[:10]
    print(f"    uses        : {uses}  (last: {last})")
    print()


def cmd_disable(args):
    cfg   = load_config()
    alias = args.alias

    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found. Try: {_tool_name()} list"))
        raise ShaliasError(1)

    info = cfg["aliases"][alias]

    if info.get("locked"):
        print(_r(f"  '{alias}' is locked 🔒. Unlock it first: {_tool_name()} unfreeze {alias}"))
        raise ShaliasError(1)

    if not info.get("enabled", True):
        print(_y(f"  '{alias}' is already disabled."))
        return

    if IS_WINDOWS:
        src = BIN_DIR / f"{alias}.bat"
        dst = BIN_DIR / f"{alias}.bat.disabled"
    else:
        src = BIN_DIR / alias
        dst = BIN_DIR / f"{alias}.disabled"

    # Update config first — if the rename succeeds but config save failed,
    # doctor can detect and recover. The reverse (rename fails, config says disabled)
    # would be confusing and harder to recover from.
    info["enabled"] = False
    backup_config()
    save_config(cfg)

    if src.exists():
        src.rename(dst)
        print(_g(f"  ✓ '{alias}' disabled  ○  (launcher renamed, alias preserved)"))
    else:
        print(_y(f"  Launcher not found for '{alias}' — marked disabled in config."))


def cmd_enable(args):
    cfg   = load_config()
    alias = args.alias

    if alias not in cfg["aliases"]:
        print(_r(f"  '{alias}' not found. Try: {_tool_name()} list"))
        raise ShaliasError(1)

    info = cfg["aliases"][alias]

    if info.get("enabled", True):
        print(_y(f"  '{alias}' is already enabled."))
        return

    if IS_WINDOWS:
        src = BIN_DIR / f"{alias}.bat.disabled"
        dst = BIN_DIR / f"{alias}.bat"
    else:
        src = BIN_DIR / f"{alias}.disabled"
        dst = BIN_DIR / alias

    # Update config first — consistent with cmd_disable ordering
    info["enabled"] = True
    backup_config()
    save_config(cfg)

    if src.exists():
        src.rename(dst)
        print(_g(f"  ✓ '{alias}' enabled  ●"))
    else:
        # Launcher file missing — recreate it from config
        write_launcher(alias, info)
        print(_g(f"  ✓ '{alias}' enabled  ●  (launcher recreated)"))


def cmd_version(args):
    tn = _tool_name()
    print(f"  {tn}  v{VERSION}")


# ══════════════════════════════════════════════════════════════════════════════
# Argument parser
# ══════════════════════════════════════════════════════════════════════════════

def build_parser():
    tn = _tool_name()
    p = argparse.ArgumentParser(
        prog=tn,
        description=f"{tn} — run your scripts from anywhere",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--version", "-V",
        action="version",
        version=f"%(prog)s v{VERSION}",
    )
    sub = p.add_subparsers(dest="command")

    # install
    sub.add_parser("install", help="One-time setup on this machine")

    # add
    a = sub.add_parser("add", help="Register a script, file, URL, or command as an alias")
    a.add_argument("script",                       help="Script/file path, URL, or shell command (with --inline)")
    a.add_argument("--alias",    "-a",             help="Name for the command (default: filename stem)")
    a.add_argument("--type",     "-t",             help="Override auto-detected type: run | open | url")
    a.add_argument("--interpreter", "-i",          help="Override interpreter (e.g. python3, node)")
    a.add_argument("--inline",   action="store_true", help="Treat the first arg as a raw shell command")
    a.add_argument("--cwd",                        help="Working dir: 'script' | 'current' | /absolute/path")
    a.add_argument("--env",      action="append",  metavar="KEY=VAL",
                                                   help="Bake an env var into the launcher (repeatable)")
    a.add_argument("--group",    "-g",             help="Assign to a group")
    a.add_argument("--description", "-d",          help="Short description")

    # chain
    ch = sub.add_parser("chain", help="Create an alias that runs other aliases in sequence")
    ch.add_argument("name",                        help="Name for the chain alias")
    ch.add_argument("--run",     nargs="+", required=True, metavar="ALIAS",
                                                   help="Aliases to run in order")
    ch.add_argument("--group",   "-g",             help="Assign to a group")
    ch.add_argument("--description", "-d",         help="Short description")

    # clone
    cl = sub.add_parser("clone", help="Duplicate an alias under a new name")
    cl.add_argument("source",                      help="Alias to copy")
    cl.add_argument("dest",                        help="New alias name")

    # remove
    rm = sub.add_parser("remove", help="Delete an alias")
    rm.add_argument("alias")

    # list
    ls = sub.add_parser("list", help="Show all aliases")
    ls.add_argument("--group",  "-g",              help="Filter by group")
    ls.add_argument("--sort",   choices=["recent", "uses"],
                                                   help="Sort by most recent or most used")
    ls.add_argument("--check",  action="store_true",
                                                   help="Also verify that file targets still exist")
    ls.add_argument("--json",   action="store_true", help="Output as JSON")

    # search
    sr = sub.add_parser("search", help="Search aliases by keyword")
    sr.add_argument("query")

    # run
    ru = sub.add_parser("run", help="Run one or more aliases by name")
    ru.add_argument("aliases", nargs="+",          help="Alias name(s)")
    ru.add_argument("--parallel", action="store_true", help="Run them all at the same time")

    # run-group
    rg = sub.add_parser("run-group", help="Run every alias in a group")
    rg.add_argument("group")

    # stats
    sub.add_parser("stats", help="Show usage statistics")

    # doctor
    doc = sub.add_parser("doctor", help="Check for broken aliases")
    doc.add_argument("--fix", action="store_true", help="Auto-remove aliases pointing to missing files")

    # edit
    ed = sub.add_parser("edit", help="Modify an alias (interactive if no flags given)")
    ed.add_argument("alias")
    ed.add_argument("--new-alias",   dest="new_alias",    help="Rename the alias")
    ed.add_argument("--script",      "-s",                help="New script or file path")
    ed.add_argument("--type",        "-t",                help="New type: run | open | url | inline")
    ed.add_argument("--interpreter", "-i",                help="New interpreter")
    ed.add_argument("--cwd",                              help="New working directory")
    ed.add_argument("--env",         action="append", metavar="KEY=VAL",
                                                         help="Add or update env vars")
    ed.add_argument("--env-remove",  action="append", metavar="KEY", dest="env_remove",
                                                         help="Remove a baked env var by name (repeatable)")
    ed.add_argument("--description", "-d",                help="New description")
    ed.add_argument("--group",       "-g",                help="New group")

    # rename
    rn = sub.add_parser("rename", help="Rename an alias")
    rn.add_argument("old_alias")
    rn.add_argument("new_alias")

    # freeze / unfreeze
    fr = sub.add_parser("freeze",   help="Lock an alias so it can't be edited or removed")
    fr.add_argument("alias")
    uf = sub.add_parser("unfreeze", help="Unlock a frozen alias")
    uf.add_argument("alias")

    # export / import
    ex = sub.add_parser("export", help="Save all aliases to a JSON file")
    ex.add_argument("output", nargs="?", default=f"{_tool_name()}_backup.json")
    im = sub.add_parser("import", help="Load aliases from a JSON file")
    im.add_argument("input")
    im.add_argument("--dry-run", action="store_true", dest="dry_run",
                    help="Preview what would be imported, without applying it")

    # update
    sub.add_parser("update", help="Pull the latest version from GitHub")

    # completion
    co = sub.add_parser("completion", help="Print a shell completion script")
    co.add_argument("shell", choices=["bash", "zsh", "fish"])

    # config
    sub.add_parser("config", help="Open config.json in your default editor")

    # uninstall
    sub.add_parser("uninstall", help=f"Remove {_tool_name()} from PATH and delete all launchers")

    # version
    sub.add_parser("version", help="Show version and exit")

    # rename-tool
    rt = sub.add_parser("rename-tool", help="Rename the CLI tool itself (e.g. shalias → mysh)")
    rt.add_argument("new_name",        help="New name for the tool")

    # which
    wh = sub.add_parser("which", help="Show full details and launcher path for an alias")
    wh.add_argument("alias")

    # disable / enable
    dis = sub.add_parser("disable", help="Temporarily disable an alias (keeps it in config)")
    dis.add_argument("alias")
    en = sub.add_parser("enable",  help="Re-enable a disabled alias")
    en.add_argument("alias")

    # internal — hidden from help
    tr = sub.add_parser("_track", help=argparse.SUPPRESS)
    tr.add_argument("alias")

    return p


COMMANDS = {
    "install":      cmd_install,
    "add":          cmd_add,
    "chain":        cmd_chain,
    "clone":        cmd_clone,
    "remove":       cmd_remove,
    "list":         cmd_list,
    "search":       cmd_search,
    "run":          cmd_run,
    "run-group":    cmd_run_group,
    "stats":        cmd_stats,
    "doctor":       cmd_doctor,
    "edit":         cmd_edit,
    "rename":       cmd_rename,
    "freeze":       cmd_freeze,
    "unfreeze":     cmd_unfreeze,
    "export":       cmd_export,
    "import":       cmd_import,
    "update":       cmd_update,
    "completion":   cmd_completion,
    "config":       cmd_config,
    "rename-tool":  cmd_rename_tool,
    "which":        cmd_which,
    "disable":      cmd_disable,
    "enable":       cmd_enable,
    "version":      cmd_version,
    "uninstall":    cmd_uninstall,
    "_track":       cmd_track,
}


def main():
    parser = build_parser()
    args   = parser.parse_args()

    if not args.command:
        parser.print_help()
        raise ShaliasError(0)

    fn = COMMANDS.get(args.command)
    if not fn:
        print(_r(f"  Unknown command: {args.command}"))
        parser.print_help()
        raise ShaliasError(1)

    fn(args)


if __name__ == "__main__":
    main()