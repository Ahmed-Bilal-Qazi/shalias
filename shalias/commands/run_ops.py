"""
shalias run, doctor
"""
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..colors import _g, _r, _y
from ..config import backup_config, load_config, save_config
from ..launcher import launcher_paths, remove_launcher, write_launcher
from ..path_manager import check_path


def cmd_run(args):
    cfg      = load_config()
    parallel = getattr(args, "parallel", False)
    group    = getattr(args, "group", None)

    if group:
        aliases = sorted(a for a, i in cfg.get("aliases", {}).items()
                         if i.get("group") == group)
        if not aliases:
            print(_r(f"  No aliases in group '{group}'."))
            sys.exit(1)
    else:
        aliases = args.aliases
        if not aliases:
            print(_r("  Nothing to run."))
            print("  Give an alias name, or --group to run a whole group.")
            sys.exit(1)
        for alias in aliases:
            if alias not in cfg["aliases"]:
                print(_r(f"  '{alias}' not found."))
                sys.exit(1)

    def _run_one(alias: str) -> None:
        if not cfg["aliases"].get(alias, {}).get("enabled", True):
            print(_y(f"  Skipping '{alias}' - it's disabled."))
            print(f"  Turn it back on with: shalias edit {alias} --enable")
            return
        launcher, _ = launcher_paths(alias)
        if not launcher.exists():
            print(_r(f"  Launcher missing for '{alias}'. Try: shalias doctor --fix"))
            return
        subprocess.run([str(launcher)], check=False)

    if parallel and len(aliases) > 1:
        with ThreadPoolExecutor() as ex:
            list(ex.map(_run_one, aliases))
    else:
        for alias in aliases:
            _run_one(alias)


def _confirm_removal(aliases: list, yes: bool) -> bool:
    """Deleting is the one thing --fix can't undo by itself, so ask first."""
    print()
    print(_y(f"  These point at files that are gone: {', '.join(aliases)}"))
    if yes:
        return True
    if not sys.stdin.isatty():
        print("  Not removing them without a yes. Re-run with --fix --yes.")
        return False
    answer = input(f"  Remove {'it' if len(aliases) == 1 else 'them'}? [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def cmd_doctor(args):
    cfg     = load_config()
    aliases = cfg.get("aliases", {})
    do_fix  = getattr(args, "fix", False)

    if not aliases:
        print("\n  No aliases registered - nothing to check.")
        check_path()
        print()
        return

    ok_count = missing_count = warning_count = fixed_count = 0
    to_remove = []
    changed   = False

    print("\n  Running diagnostics...\n")
    print(f"  {'ALIAS':<20} {'STATUS':<14} DETAIL")
    print("  " + "-" * 80)

    for alias, info in sorted(aliases.items()):
        atype    = info.get("type", "run")
        target   = info.get("target", "") if atype in ("url", "inline") else info.get("script", "")
        launcher, _ = launcher_paths(alias)

        if not launcher.exists() and info.get("enabled", True):
            if not do_fix:
                print(f"  {alias:<20} {_y('no launcher'):<22}  run: shalias doctor --fix")
                warning_count += 1
                continue
            print(f"  {alias:<20} {_g('rebuilt'):<22}  launcher was missing")
            fixed_count += 1

        if atype in ("url", "inline", "chain"):
            detail = target[:50] if target else str(info.get("chain", []))
            print(f"  {alias:<20} {_g('ok'):<22}  {detail}")
            ok_count += 1
            continue

        if not target:
            print(f"  {alias:<20} {_r('no target'):<22}  no script path in config")
            warning_count += 1
            continue

        if not Path(target).exists():
            missing_count += 1
            if do_fix:
                to_remove.append(alias)
            print(f"  {alias:<20} {_r('missing'):<22}  {target}")
            continue

        if atype == "run" and Path(target).is_dir():
            if do_fix:
                info["type"] = "open"
                info.pop("interpreter", None)
                changed = True
                print(f"  {alias:<20} {_g('now opens'):<22}  {target}")
                fixed_count += 1
            else:
                print(f"  {alias:<20} {_y('folder'):<22}  set to run, but it's a folder; --fix makes it open")
                warning_count += 1
            continue

        if atype == "run":
            interp_bin = (info.get("interpreter", "") or "").split()[0]
            if interp_bin and not shutil.which(interp_bin):
                print(f"  {alias:<20} {_y('no interpreter'):<22}  '{interp_bin}' not found in PATH")
                warning_count += 1
                continue

        print(f"  {alias:<20} {_g('ok'):<22}  {target}")
        ok_count += 1

    if to_remove and not _confirm_removal(to_remove, getattr(args, "yes", False)):
        to_remove = []
    fixed_count += len(to_remove)

    if do_fix and (to_remove or changed):
        backup_config()
        for alias in to_remove:
            remove_launcher(alias)
            del cfg["aliases"][alias]
        save_config(cfg)
    if do_fix:
        # Rewriting every live launcher also adds anything an older version
        # didn't create, like the Git Bash shims on Windows.
        for alias, info in cfg["aliases"].items():
            if info.get("enabled", True):
                write_launcher(alias, info)

    total = len(aliases)
    print()
    print("  Summary " + "-" * 42)
    print(f"  Checked      : {total}")
    print(f"  {_g('OK')}          : {ok_count}")
    print(f"  Missing      : {missing_count}")
    print(f"  Warnings     : {warning_count}")
    if do_fix:
        print(f"  Fixed        : {fixed_count}")
    if (missing_count or warning_count) and not do_fix:
        print()
        print("  Fix script path  : shalias edit <alias> --script <new-path>")
        print("  Fix interpreter  : shalias edit <alias> --interpreter <cmd>")
        print("  Remove broken    : shalias doctor --fix")
    check_path()
    print()
