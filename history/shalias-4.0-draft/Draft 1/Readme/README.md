# shalias — Cross-Platform Script Alias Manager · v4.0

[![PyPI version](https://img.shields.io/pypi/v/shalias.svg)](https://pypi.org/project/shalias/)
[![Python](https://img.shields.io/pypi/pyversions/shalias.svg)](https://pypi.org/project/shalias/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-blue.svg)]()

Run scripts, open files, and launch URLs as permanent terminal commands — on **Windows, macOS, and Linux**. No config files to edit, no PATH gymnastics, no remembering where things live.

---

## What's new in v4.0

- **Modular codebase** — split into `commands/`, `config.py`, `launcher.py`, `path_manager.py`, `utils.py` for easy maintenance and future extension
- **`shalias rename-cmd`** — give shalias a shorter name (e.g. `sa`) without reinstalling
- **`--format table|json|plain`** — unified output format flag for `list`, `search`, and `stats`
- **`list --type`** — filter the alias list by type (`run`, `url`, `inline`, etc.)
- **fish + PowerShell completion** — `shalias completion fish` and `shalias completion powershell`
- **48 unit tests** — full test suite covering config, launcher, utils, and all core commands

---

## Quick start

```bash
# 1. Install
pip install shalias

# 2. Add aliases
shalias add myscript.py                              # auto-detected type
shalias add report.pdf --alias report               # opens with system default
shalias add https://github.com --alias gh           # opens in browser
shalias add "git log --oneline -10" --alias gl --inline

# 3. Run from anywhere
report
gl
gh
```

---

## Installation

### Option A — pip (recommended)

```bash
pip install shalias
```

No extra steps needed. To upgrade later:

```bash
pip install --upgrade shalias
```

### Option B — run directly (no pip)

```bash
python shalias/cli.py install
```

Creates `~/.shalias/bin/`, drops a `shalias` launcher there, and adds it to your PATH. Open a new terminal once done.

---

## Give shalias a shorter name

If you want to type `sa` instead of `shalias`:

```bash
shalias rename-cmd sa
```

This creates a `~/.shalias/bin/sa` launcher that forwards to shalias. The original `shalias` command still works as a fallback. The chosen name is stored in config so help text and hints update accordingly.

To undo or pick a different name, just run `rename-cmd` again.

---

## Adding aliases

The `--type` flag is optional — shalias detects it automatically:

| Target | Detected as |
|---|---|
| `https://...` | `url` |
| `.py .js .rb .sh ...` | `run` |
| `.pdf .docx .png ...` | `open` |

```bash
# Run a script (interpreter auto-detected)
shalias add app.py

# Override the interpreter
shalias add app.py --interpreter python3.11

# Open a file with the system default app
shalias add ~/reports/q3.pdf --alias q3

# Open a URL
shalias add https://github.com --alias gh

# Inline shell command
shalias add "git status && git log --oneline -5" --alias gst --inline

# With a custom name, description, and group
shalias add deploy.py --alias deploy --description "push to prod" --group devops
```

### Working directory

```bash
shalias add app.py --cwd script    # always run from the script's own folder
shalias add app.py --cwd /path/to  # always run from a specific directory
shalias add app.py --cwd current   # run from wherever you call the alias (default)
```

### Environment variables

```bash
shalias add server.py --alias dev --env PORT=8080 --env DEBUG=true
```

---

## Chaining

```bash
shalias chain release --run test build deploy
```

Running `release` now runs `test`, then `build`, then `deploy` in order.

---

## Output formats

`list`, `search`, and `stats` all support `--format`:

```bash
shalias list --format table    # default — human-readable table
shalias list --format json     # machine-readable JSON (pipe to jq)
shalias list --format plain    # tab-separated, one alias per line

shalias stats --format json
shalias search deploy --format plain
```

---

## Listing and filtering

```bash
shalias list                        # all aliases
shalias list --group devops         # filter by group
shalias list --type url             # filter by type
shalias list --sort uses            # sort by most used
shalias list --sort recent          # sort by most recently run
shalias list --check                # also verify file targets exist
```

---

## Commands

| Command | What it does |
|---|---|
| `shalias install` | One-time setup |
| `shalias add` | Register an alias |
| `shalias chain <n> --run a b c` | Create a sequential chain |
| `shalias clone <src> <dst>` | Duplicate an alias |
| `shalias rename-cmd <name>` | Give shalias a shorter command name |
| `shalias list` | Show all aliases |
| `shalias list --sort uses` | Sort by most used |
| `shalias list --sort recent` | Sort by most recently run |
| `shalias list --type <type>` | Filter by alias type |
| `shalias list --check` | Also verify file targets still exist |
| `shalias list --format json\|plain` | Machine-readable output |
| `shalias search <term>` | Search by name, path, group, or description |
| `shalias run <alias>` | Run an alias by name |
| `shalias run a b c --parallel` | Run multiple aliases at the same time |
| `shalias run-group <group>` | Run all aliases in a group |
| `shalias edit <alias>` | Modify an alias (interactive prompt) |
| `shalias rename <old> <new>` | Rename an alias |
| `shalias remove <alias>` | Delete an alias |
| `shalias freeze <alias>` | Lock against edits |
| `shalias unfreeze <alias>` | Unlock |
| `shalias stats` | Usage counts and last-run timestamps |
| `shalias stats --format json\|plain` | Stats in machine-readable format |
| `shalias doctor` | Check for broken aliases |
| `shalias doctor --fix` | Auto-remove aliases with missing files |
| `shalias export <file>` | Save config to JSON |
| `shalias import <file>` | Load config from JSON |
| `shalias import <file> --dry-run` | Preview import without applying it |
| `shalias update` | Pull the latest version from GitHub |
| `shalias completion bash\|zsh\|fish\|powershell` | Print shell completion script |
| `shalias config` | Open config.json in your editor |
| `shalias uninstall` | Remove from PATH and delete launchers |

---

## Shell completion

**Bash:**
```bash
source <(shalias completion bash)
# Add to ~/.bashrc to make permanent
```

**Zsh:**
```bash
source <(shalias completion zsh)
# Add to ~/.zshrc
```

**Fish:**
```bash
shalias completion fish | source
# Add to ~/.config/fish/config.fish
```

**PowerShell:**
```powershell
shalias completion powershell | Invoke-Expression
# Add to your $PROFILE
```

---

## Backup and restore

```bash
shalias export backup.json
shalias import backup.json
shalias import backup.json --dry-run   # preview first
```

shalias also takes automatic rolling backups (last 10) before any destructive operation. They live in `~/.shalias/backups/`.

---

## Editing aliases

Interactive mode (no flags):

```bash
$ shalias edit myapp
  Editing: myapp
  Hit Enter to keep current value. Space + Enter to clear.
  alias name       [myapp]:
  type             [run]:
  script path      [/home/me/scripts/app.py]: /home/me/scripts/app_v2.py
  interpreter      [python3]:
  description      [my app]:
  group            [none]:
  cwd              [none]: script
```

Or use flags directly:

```bash
shalias edit myapp --script /new/path/app.py
shalias edit myapp --interpreter python3.11
shalias edit myapp --env DB_URL=postgres://localhost/dev
```

---

## Supported interpreters

| Extension | Default interpreter |
|---|---|
| `.py` | `python3` / `python` |
| `.js` | `node` |
| `.ts` | `ts-node` |
| `.sh` | `bash` |
| `.ps1` | `powershell` |
| `.rb` | `ruby` |
| `.pl` | `perl` |
| `.lua` | `lua` |
| `.php` | `php` |
| `.r` / `.R` | `Rscript` |
| `.go` | `go run` |

Override with `--interpreter`:

```bash
shalias add script.xyz --alias test --interpreter my_custom_runner
```

---

## How it works

```
shalias add app.py
    |
    v
Creates ~/.shalias/bin/app  (or app.bat on Windows)
    |
    v
That directory is in your PATH
    |
    v
app [args...]  -->  python3 /full/path/to/app.py [args...]
```

Each launcher is a tiny shell script (or `.bat`) that calls your actual file. Arguments pass straight through.

---

## File layout

```
~/.shalias/
├── bin/            <- launchers live here (on your PATH)
├── config.json     <- all alias data
└── backups/        <- rolling config snapshots
```

**Source layout:**

```
shalias/
├── cli.py              <- entry point and argument parser
├── constants.py        <- version, paths, platform flags, lookup tables
├── colors.py           <- terminal color helpers
├── config.py           <- load / save / backup
├── launcher.py         <- generate and remove shell launchers
├── path_manager.py     <- add/remove from PATH (Windows + Unix)
├── utils.py            <- validators, type detection, --format rendering
└── commands/
    ├── alias_ops.py    <- add, chain, clone, remove, rename, freeze
    ├── edit.py         <- interactive + flag-driven edit
    ├── list_search.py  <- list, search, stats
    ├── run_ops.py      <- run, run-group, doctor
    ├── io_ops.py       <- export, import, update, config, rename-cmd
    ├── shell_ops.py    <- completion (bash/zsh/fish/powershell)
    └── track.py        <- internal usage tracking
```

---

## Troubleshooting

**Command not found after install**
Restart your terminal, or run `source ~/.bashrc`. On Windows, open a new cmd window.

**Script runs but can't find its own files**
```bash
shalias edit myalias --cwd script
```

**Alias stopped working**
```bash
shalias doctor
shalias edit myalias --script /new/path/to/script.py
```

**Wrong interpreter**
```bash
shalias edit myalias --interpreter python3.11
```

---

## Requirements

- Python 3.8+
- Windows, macOS, or Linux
- No admin/root required
- No external dependencies

---

## Contributing

Bug reports and ideas welcome — open an issue. When reporting a problem, include the output of `shalias doctor` and your OS + Python version.

Keep it lightweight and dependency-free.
