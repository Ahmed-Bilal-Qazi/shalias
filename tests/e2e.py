"""
End-to-end check: add aliases with the installed `shalias`, then type their
names into fresh shells, the way a person would after opening a new terminal.

Unit tests can't catch "the alias exists but the shell can't find it" - that
only shows up with a real PATH, a real registry or rc file, and a real shell.

This changes your real PATH and ~/.shalias, so it only runs in CI or with --yes:

    python tests/e2e.py --yes
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOWS = sys.platform == "win32"
BIN_DIR = Path.home() / ".shalias" / "bin"
HELLO   = "e2e-hello"
INLINE  = "e2e-inline"


def shalias(*args):
    out = subprocess.run(["shalias", *args], capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"shalias {' '.join(args)} failed:\n{out.stdout}{out.stderr}")
    return out.stdout


def fresh_windows_env():
    """PATH as a newly opened terminal gets it: straight from the registry."""
    import winreg

    def read(root, key):
        try:
            with winreg.OpenKey(root, key) as k:
                return winreg.QueryValueEx(k, "Path")[0]
        except OSError:
            return ""

    machine = read(winreg.HKEY_LOCAL_MACHINE,
                   r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
    user = read(winreg.HKEY_CURRENT_USER, "Environment")
    return dict(os.environ, PATH=os.path.expandvars(f"{machine};{user}"))


def find_git_bash():
    """Git Bash lives in <git root>/bin/bash.exe; System32's bash.exe is WSL."""
    git = shutil.which("git")
    if not git:
        return None
    for parent in Path(git).resolve().parents:
        candidate = parent / "bin" / "bash.exe"
        if candidate.exists():
            return candidate
    return None


def shells():
    """(label, argv-builder, env) for every shell a user might type into."""
    if WINDOWS:
        env = fresh_windows_env()
        found = [
            ("cmd",        lambda c: ["cmd", "/c", c], env),
            ("powershell", lambda c: ["powershell", "-NoProfile", "-Command", c], env),
        ]
        git_bash = find_git_bash()
        if git_bash:
            found.append(("git bash", lambda c: [str(git_bash), "-c", c], env))
        else:
            print("note: Git Bash not found, skipping it")
        return found

    # Start from a PATH without our folder, so only the rc file can supply it.
    here = str(BIN_DIR)
    clean = os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep)
                            if p.rstrip("/") != here)
    env = dict(os.environ, PATH=clean)
    how = {".bashrc": ("bash", "-ic"), ".zshrc": ("zsh", "-ic"),
           ".bash_profile": ("bash", "-lc"), ".profile": ("bash", "-lc")}
    found = []
    for rc, argv in how.items():
        path = Path.home() / rc
        if path.exists() and here in path.read_text(errors="ignore") and shutil.which(argv[0]):
            found.append((f"{argv[0]} via {rc}", lambda c, a=argv: [*a, c], env))
    if not found:
        sys.exit(f"no shell startup file mentions {here} - PATH was never set up")
    return found


def main():
    if not (os.environ.get("CI") or "--yes" in sys.argv):
        sys.exit(__doc__)

    work = Path(tempfile.mkdtemp())
    # A folder name that breaks naive quoting in both cmd and bash.
    folder = work / "it's a & b 100%"
    folder.mkdir()
    script = folder / "hello.py"
    script.write_text("import sys; print('hello-ok', *sys.argv[1:])\n")

    failures = []
    try:
        # A fresh terminal may not have our Python on PATH, so name it exactly.
        print(shalias("add", str(script), "--alias", HELLO, "--interpreter", sys.executable))
        print(shalias("add", "echo inline-ok", "--inline", "--alias", INLINE))

        for label, argv, env in shells():
            for alias, expect in ((HELLO, "hello-ok one two"), (INLINE, "inline-ok one two")):
                out = subprocess.run(argv(f"{alias} one two"), env=env,
                                     capture_output=True, text=True, timeout=60)
                lines = [ln.strip() for ln in out.stdout.splitlines()]
                ok = expect in lines
                print(f"{'ok  ' if ok else 'FAIL'}  {label:<22} {alias}")
                if not ok:
                    failures.append(f"{label} / {alias}: exit {out.returncode}\n"
                                    f"  stdout: {out.stdout!r}\n  stderr: {out.stderr!r}")
    finally:
        for alias in (HELLO, INLINE):
            subprocess.run(["shalias", "remove", alias], capture_output=True)
        shutil.rmtree(work, ignore_errors=True)

    if failures:
        sys.exit("\n".join(["", "End-to-end failures:", *failures]))
    print("\nEvery alias ran from every shell.")


if __name__ == "__main__":
    main()
