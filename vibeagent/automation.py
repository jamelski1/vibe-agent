"""Always-on maintenance: a background watcher that starts at login, and a git hook per repository.

Two independent ways to keep a map current without anyone pressing a button:

Background watcher
    A hidden process that runs `watch.Watcher` for every repository on a watch list. Settings
    live in a per-user folder (`~/.vibe-agent`, or $VIBE_AGENT_HOME). The process re-reads them on
    every cycle, so repositories can be added or removed, and the whole thing switched off, by
    editing that file; no process is ever killed. Starting at login is done with a value under
    the current user's `Run` registry key, which needs no administrator rights. Windows only.

Git hook
    A `pre-commit` hook in one repository that runs `vibe update` and stages the refreshed map,
    so the map is committed together with the code it describes. Works wherever git does. It
    never blocks a commit, and never replaces a pre-commit hook it did not write.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import layer, scan, watch

PKG_PARENT = Path(__file__).resolve().parent.parent
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "VibeAgentWatch"
HOOK_MARK = "# vibe-agent: keep the architecture map current"
DEFAULTS = {"background": False, "interval": 5.0, "every_minutes": 0.0, "watch": []}
LOG_LIMIT = 200_000  # bytes


# ------------------------------------------------------------------- settings

def home() -> Path:
    return Path(os.environ.get("VIBE_AGENT_HOME") or Path.home() / ".vibe-agent")


def load_config() -> dict:
    try:
        raw = json.loads((home() / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    cfg = {**DEFAULTS, **{k: raw[k] for k in DEFAULTS if k in raw}} if isinstance(raw, dict) else dict(DEFAULTS)
    cfg["interval"] = min(max(float(cfg["interval"]), 1.0), 3600.0)
    cfg["every_minutes"] = min(max(float(cfg["every_minutes"]), 0.0), 1440.0)
    cfg["watch"] = [str(p) for p in cfg["watch"] if isinstance(p, str)]
    return cfg


def save_config(cfg: dict) -> dict:
    home().mkdir(parents=True, exist_ok=True)
    tmp = home() / "config.json.tmp"
    tmp.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=2), encoding="utf-8")
    tmp.replace(home() / "config.json")
    return load_config()


def set_watched(repo: Path, on: bool) -> dict:
    """Add a repository to, or remove it from, the background watch list."""
    cfg, key = load_config(), str(Path(repo).resolve())
    cfg["watch"] = [p for p in cfg["watch"] if p != key] + ([key] if on else [])
    return save_config(cfg)


# --------------------------------------------------------- background watcher

def status() -> dict:
    """Whether a background watcher is alive, judged by its heartbeat file."""
    try:
        st = json.loads((home() / "status.json").read_text(encoding="utf-8"))
        age = time.time() - float(st["time"])
    except (OSError, ValueError, KeyError, TypeError):
        return {"running": False}
    limit = max(30.0, 3 * load_config()["interval"])
    return {"running": age < limit, "pid": st.get("pid"), "seconds_since_heartbeat": round(age, 1),
            "last_runs": st.get("last_runs", {})}


def _log(line: str) -> None:
    path = home() / "watch.log"
    try:
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            path.write_text(path.read_text(encoding="utf-8", errors="replace")[-LOG_LIMIT // 2:], encoding="utf-8")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def run_background(max_cycles: int = 0) -> int:
    """The background process: watch every listed repository until switched off in the settings.

    `max_cycles` is for tests; 0 means run until `background` is turned off.
    """
    if status()["running"]:
        return 0  # another instance is already doing this
    home().mkdir(parents=True, exist_ok=True)
    watchers: dict[str, watch.Watcher] = {}
    cycles = 0
    try:
        while True:
            cfg = load_config()
            if not cfg["background"]:
                break
            for key in [k for k in watchers if k not in cfg["watch"]]:
                del watchers[key]
            for key in cfg["watch"]:
                if key not in watchers and Path(key).is_dir():
                    watchers[key] = watch.Watcher(key, say=_log)
            for w in watchers.values():
                w.interval, w.every = cfg["interval"], cfg["every_minutes"] * 60
                w.tick()
            (home() / "status.json").write_text(json.dumps({
                "pid": os.getpid(), "time": time.time(),
                "last_runs": {k: w.runs[-1] for k, w in watchers.items() if w.runs}}), encoding="utf-8")
            cycles += 1
            if max_cycles and cycles >= max_cycles:
                break
            time.sleep(cfg["interval"])
    finally:
        try:
            (home() / "status.json").unlink()
        except OSError:
            pass
    return 0


def startup_supported() -> bool:
    return sys.platform == "win32"


def _python_hidden() -> str:
    """An interpreter that opens no console window, where one exists."""
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return str(pyw if pyw.exists() else sys.executable)


def _write_launcher() -> Path:
    home().mkdir(parents=True, exist_ok=True)
    path = home() / "watch_launcher.pyw"
    path.write_text("# Started at login by Vibe Agent's background maintenance. Safe to delete when it is off.\n"
                    "import sys\n"
                    f"sys.path.insert(0, {str(PKG_PARENT)!r})\n"
                    "from vibeagent import automation\n"
                    "automation.run_background()\n", encoding="utf-8")
    return path


def startup_command() -> str:
    return f'"{_python_hidden()}" "{_write_launcher()}"'


def _startup_set(command: str | None) -> None:
    """Write (or with None, delete) this user's start-at-login entry. Windows registry, HKCU only."""
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if command is None:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)


def startup_registered() -> bool:
    if not startup_supported():
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
        return True
    except OSError:
        return False


def _spawn() -> None:
    """Start the background watcher now, detached from this process."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([_python_hidden(), str(_write_launcher())], creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def set_background(on: bool) -> dict:
    """Switch background maintenance on (register at login and start now) or off."""
    if on and not startup_supported():
        raise RuntimeError("Starting at login is only implemented for Windows so far. "
                           "Use `vibe watch` in a terminal, or the git hook, instead.")
    cfg = load_config()
    cfg["background"] = bool(on)
    cfg = save_config(cfg)
    if startup_supported():
        _startup_set(startup_command() if on else None)
    if on and not status()["running"]:
        _spawn()
    return cfg  # when switched off, the running process sees the setting and exits on its next cycle


# ---------------------------------------------------------------------- git hook

def _hooks_dir(repo: Path) -> Path | None:
    out = scan.git(repo, "rev-parse", "--git-path", "hooks")
    if not out:
        return None
    p = Path(out.strip())
    return p if p.is_absolute() else (repo / p)


def _sh(path) -> str:
    """A path as a double-quoted POSIX shell word (git runs hooks with sh, on Windows too)."""
    s = str(path).replace("\\", "/")
    for ch in '\\$`"':
        s = s.replace(ch, "\\" + ch)
    return f'"{s}"'


def hook_script() -> str:
    return ("#!/bin/sh\n"
            f"{HOOK_MARK}\n"
            "# Installed by Vibe Agent. Refreshes .vibe/ from the working tree and stages it, so the map\n"
            "# is committed with the code. It never blocks a commit. Remove with `vibe hook remove`.\n"
            f"PYTHONPATH={_sh(PKG_PARENT)} {_sh(sys.executable)} -m vibeagent update . >/dev/null \\\n"
            '  || echo "vibe: could not refresh the architecture map; committing anyway" >&2\n'
            f"git add -- {layer.VIBE} {layer.AI_README} 2>/dev/null\n"
            "exit 0\n")


def hook_status(repo: Path) -> str:
    """'no-git', 'absent', 'installed', or 'foreign' (a pre-commit hook someone else wrote)."""
    hooks = _hooks_dir(Path(repo))
    if hooks is None:
        return "no-git"
    try:
        text = (hooks / "pre-commit").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "absent"
    return "installed" if HOOK_MARK in text else "foreign"


def set_hook(repo: Path, on: bool) -> str:
    """Install or remove the pre-commit hook. Returns the resulting hook_status."""
    repo = Path(repo).resolve()
    state = hook_status(repo)
    if state == "no-git":
        raise RuntimeError(f"{repo} is not a git repository, so it has no hooks.")
    if state == "foreign":
        raise RuntimeError("This repository already has a pre-commit hook that Vibe Agent did not write. "
                           "It was left alone. To combine them, add this line to it: "
                           "python -m vibeagent update . && git add .vibe README-AI.md")
    path = _hooks_dir(repo) / "pre-commit"
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(hook_script())
        path.chmod(0o755)
    elif state == "installed":
        path.unlink()
    return hook_status(repo)


# --------------------------------------------------------------------------- CLI

def main(args) -> int:
    if args.cmd == "hook":
        try:
            if args.action == "status":
                print(hook_status(Path(args.repo).resolve()))
            else:
                state = set_hook(Path(args.repo), args.action == "install")
                print("pre-commit hook installed: the map is refreshed and staged on every commit."
                      if state == "installed" else "pre-commit hook removed.")
        except RuntimeError as e:
            raise SystemExit(str(e))
        return 0
    if args.action == "run":
        return run_background()
    try:
        if args.action in ("on", "off"):
            set_background(args.action == "on")
        elif args.action in ("add", "remove"):
            if not args.repo:
                raise SystemExit("give the repository to add or remove")
            set_watched(Path(args.repo), args.action == "add")
    except RuntimeError as e:
        raise SystemExit(str(e))
    cfg, st = load_config(), status()
    print(f"background maintenance: {'on' if cfg['background'] else 'off'}"
          f" ({'running' if st['running'] else 'not running'}"
          f"{', starts at login' if startup_registered() else ''})")
    print(f"checks every {cfg['interval']:g}s"
          + (f", and runs every {cfg['every_minutes']:g} min regardless" if cfg["every_minutes"] else ""))
    for p in cfg["watch"] or ["(no repositories on the watch list)"]:
        print(f"  {p}")
    return 0
