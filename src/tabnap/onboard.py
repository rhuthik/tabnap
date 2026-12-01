"""What the onboarding window checks and fixes: iTerm2, its Python API, the agents, tmux."""
import os
import shutil
import subprocess
import sys

from tabnap import wizard
from tabnap.groups import find_binary

ITERM_DOWNLOAD = "https://iterm2.com/downloads.html"


def checks(connected):
    """Everything the setup step shows. `connected`: terminal kinds the daemon is connected to."""
    mac = sys.platform == "darwin"
    try:
        import iterm2  # noqa: F401
        package = True
    except ImportError:
        package = False
    iterm_on = False
    if mac:
        from tabnap.terminals.iterm import iterm_running
        iterm_on = iterm_running() if package else False
    tmux_conf = wizard.tmux_conf_path()
    try:
        tmux_set = wizard.TMUX_LINE_TAG in open(tmux_conf).read()
    except OSError:
        tmux_set = False
    return {
        "mac": mac,
        "brew": bool(find_binary("brew")),
        "agents": {name: bool(find_binary(name)) for name in ("claude", "codex")},
        "iterm": {"installed": wizard.iterm_installed(), "api": mac and wizard.iterm_api_enabled(),
                  "running": iterm_on, "package": package, "connected": "iterm" in connected},
        "tmux": {"installed": bool(shutil.which("tmux")), "configured": tmux_set, "connected": "tmux" in connected},
    }


def enable_api():
    subprocess.run(["defaults", "write", "com.googlecode.iterm2", "EnableAPIServer", "-bool", "true"], check=True)


def install_iterm(timeout=900):
    """brew install --cask iterm2, with the Python API switched on first so iTerm2's first start has it."""
    brew = find_binary("brew")
    if not brew:
        raise RuntimeError(f"Homebrew isn't installed; download iTerm2 from {ITERM_DOWNLOAD}")
    enable_api()
    out = subprocess.run([brew, "install", "--cask", "iterm2"], capture_output=True, text=True, timeout=timeout,
                         check=False)
    if out.returncode != 0 and not wizard.iterm_installed():
        raise RuntimeError((out.stderr or out.stdout).strip()[-600:] or f"brew exited {out.returncode}")


def open_iterm():
    subprocess.run(["open", "-a", "iTerm"], check=False)


def setup_tmux():
    exe = shutil.which("tabnap") or f"{sys.executable} -m tabnap"
    return wizard.setup_tmux(exe)
