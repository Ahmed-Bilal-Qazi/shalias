"""
Creates and removes the tiny shell-script (or .bat) launchers that
live in ~/.shalias/bin/ and make aliases work from anywhere.

Each launcher does two things in order:
  1. Set any baked-in env vars
  2. cd to the requested working directory, then exec the target
"""
from pathlib import Path

from .constants import BIN_DIR, IS_WINDOWS, IS_LINUX


# ── Public API ────────────────────────────────────────────────────────────────

def write_launcher(alias: str, entry: dict) -> Path:
    """Generate a launcher for *alias* and return its path."""
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    if IS_WINDOWS:
        _write_bash_shim(alias)
        return _write_bat(alias, entry)
    return _write_sh(alias, entry)


def launcher_paths(alias: str):
    """Where *alias*'s launcher lives: (live, parked-when-disabled)."""
    live = BIN_DIR / (f"{alias}.bat" if IS_WINDOWS else alias)
    return live, live.with_name(live.name + ".disabled")


def set_enabled(alias: str, enabled: bool) -> None:
    """Turn an alias on or off by moving its launcher aside, not deleting it."""
    live, parked = launcher_paths(alias)
    files = [(live, parked)]
    if IS_WINDOWS:
        shim = BIN_DIR / alias
        files.append((shim, shim.with_name(shim.name + ".disabled")))
    for on, off in files:
        if enabled and off.exists():
            off.replace(on)
        elif not enabled and on.exists():
            on.replace(off)


def remove_launcher(alias: str) -> None:
    """Delete the launcher file(s) for *alias* (both .bat and bare)."""
    for name in [alias, f"{alias}.bat",
                 f"{alias}.disabled", f"{alias}.bat.disabled"]:
        p = BIN_DIR / name
        if p.exists():
            p.unlink()


# ── Windows (.bat) ────────────────────────────────────────────────────────────

def _write_bat(alias: str, entry: dict) -> Path:
    path       = BIN_DIR / f"{alias}.bat"
    atype      = entry.get("type", "run")
    target     = entry.get("target") or entry.get("script", "")
    interp     = entry.get("interpreter", "")
    env        = entry.get("env", {})
    cwd        = entry.get("cwd", "")
    chain_list = entry.get("chain", [])

    env_b = _env_win(env)

    if atype == "run":
        cwd_b = _cwd_win(cwd, target)
        body  = f'"{_bat(interp)}" "{_bat(target)}" %*\n'
    elif atype == "inline":
        cwd_b = _cwd_win(cwd, "") if cwd not in ("", "current", "script") else ""
        body  = f"{target} %*\n"
    elif atype in ("open", "url"):
        cwd_b = ""
        body  = f'start "" "{_bat(target)}"\n'
    elif atype == "chain":
        cwd_b = ""
        body  = "\n".join(
            f'call "{BIN_DIR / (a + ".bat")}"' for a in chain_list
        ) + "\n"
    else:
        raise ValueError(f"Unknown alias type: {atype}")

    path.write_text(f"@echo off\n{env_b}{cwd_b}{body}", encoding="utf-8")
    return path


def _write_bash_shim(alias: str) -> None:
    """
    Git Bash and MSYS2 won't run `name.bat` when you type `name`, so drop an
    extension-less script beside the .bat that hands off to it. cmd and
    PowerShell ignore files without a PATHEXT extension, so they're unaffected.
    """
    # Git Bash/MSYS2 have cygpath and need //c (a bare /c gets rewritten as a
    # path); WSL has wslpath and takes /c as-is.
    path = BIN_DIR / alias
    # Bytes, not text: on Windows text mode would write CRLF, which bash rejects.
    path.write_bytes(
        b"#!/bin/sh\n"
        b"if command -v cygpath >/dev/null 2>&1; then\n"
        b'    exec cmd.exe //c "$(cygpath -w "$0").bat" "$@"\n'
        b"fi\n"
        b'exec cmd.exe /c "$(wslpath -w "$0").bat" "$@"\n'
    )


# ── Unix (bash) ───────────────────────────────────────────────────────────────

def _write_sh(alias: str, entry: dict) -> Path:
    path       = BIN_DIR / alias
    atype      = entry.get("type", "run")
    target     = entry.get("target") or entry.get("script", "")
    interp     = entry.get("interpreter", "")
    env        = entry.get("env", {})
    cwd        = entry.get("cwd", "")
    chain_list = entry.get("chain", [])

    opener = "xdg-open" if IS_LINUX else "open"
    env_b  = _env_unix(env)

    if atype == "run":
        cwd_b = _cwd_unix(cwd, target)
        body  = f'{_sh(interp)} {_sh(target)} "$@"\n'
    elif atype == "inline":
        cwd_b = _cwd_unix(cwd, "") if cwd not in ("", "current", "script") else ""
        body  = f'{target} "$@"\n'
    elif atype == "open":
        cwd_b = ""
        body  = f'{opener} {_sh(target)}\n'
    elif atype == "url":
        cwd_b = ""
        body  = f'{opener} {_sh(target)}\n'
    elif atype == "chain":
        cwd_b = ""
        body  = "\n".join(_sh(str(BIN_DIR / a)) for a in chain_list) + "\n"
    else:
        raise ValueError(f"Unknown alias type: {atype}")

    path.write_text(f"#!/usr/bin/env bash\n{env_b}{cwd_b}{body}", encoding="utf-8")
    path.chmod(0o755)
    return path


# ── Helpers ───────────────────────────────────────────────────────────────────

def _sh(value: str) -> str:
    """Single-quote for bash: nothing inside expands, a ' becomes '\\''."""
    return "'" + str(value).replace("'", "'\\''") + "'"


def _bat(value: str) -> str:
    """
    Make a value literal inside a double-quoted .bat argument. Quotes already
    protect & | < > ^; % is the one cmd still expands, so double it.
    """
    return str(value).replace("%", "%%")


def _env_unix(env: dict) -> str:
    return "".join(f"export {k}={_sh(v)}\n" for k, v in env.items())


def _env_win(env: dict) -> str:
    # set "K=V" keeps & and | in the value from ending the line.
    return "".join(f'set "{k}={_bat(v)}"\n' for k, v in env.items())


def _cwd_unix(cwd: str, script_path: str) -> str:
    if not cwd or cwd == "current":
        return ""
    if cwd == "script":
        return f'cd {_sh(Path(script_path).parent)}\n' if script_path else ""
    return f'cd {_sh(cwd)}\n'


def _cwd_win(cwd: str, script_path: str) -> str:
    if not cwd or cwd == "current":
        return ""
    if cwd == "script":
        return f'cd /d "{_bat(Path(script_path).parent)}"\n' if script_path else ""
    return f'cd /d "{_bat(cwd)}"\n'
