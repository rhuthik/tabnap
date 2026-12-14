"""What the onboarding window checks and fixes: iTerm2, its Python API, the agents, tmux."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request

from tabnap import wizard
from tabnap.config import HOME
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
        "job": dict(job),
        "agents": {name: bool(find_binary(name)) for name in ("claude", "codex")},
        "iterm": {"installed": wizard.iterm_installed(), "api": mac and wizard.iterm_api_enabled(),
                  "version": ".".join(map(str, wizard.iterm_version())),
                  "claude_integration": mac and wizard.iterm_claude_integration(),
                  "running": iterm_on, "package": package, "connected": "iterm" in connected},
        "tmux": {"installed": bool(shutil.which("tmux")), "configured": tmux_set, "connected": "tmux" in connected},
    }


def enable_api():
    subprocess.run(["defaults", "write", "com.googlecode.iterm2", "EnableAPIServer", "-bool", "true"], check=True)


ITERM_LATEST = "https://iterm2.com/downloads/stable/latest"
ITERM_TEAM = "H7V7XYVQ7D"  # George Nachman, iTerm2's developer: the download must be signed by this team

# The iTerm2 install runs in the background; the setup page polls this to show progress.
job = {"state": "idle", "step": "", "done": 0, "total": 0, "error": ""}
_job_lock = threading.Lock()


def start_iterm_install():
    with _job_lock:
        if job["state"] == "running":
            return False
        job.update(state="running", step="Starting", done=0, total=0, error="")
    threading.Thread(target=_run_iterm_install, daemon=True).start()
    return True


def _run_iterm_install():
    try:
        install_iterm()
        job.update(state="done", step="Installed")
    except Exception as e:  # pylint: disable=broad-except
        job.update(state="failed", error=str(e)[:400] or type(e).__name__)


def install_iterm(url=ITERM_LATEST):
    """Download the latest iTerm2 from iterm2.com, check its signature, put it in /Applications (or
    ~/Applications), switch the Python API on before its first start, and open it."""
    if wizard.iterm_installed():
        return
    enable_api()
    tmp = tempfile.mkdtemp(prefix="tabnap-iterm-")
    try:
        job.update(step="Downloading")
        zpath = os.path.join(tmp, "iTerm2.zip")
        req = urllib.request.Request(url, headers={"User-Agent": "tabnap"})
        with urllib.request.urlopen(req, timeout=60) as r, open(zpath, "wb") as out:
            job["total"] = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(1 << 18):
                out.write(chunk)
                job["done"] += len(chunk)
        job.update(step="Unpacking")
        subprocess.run(["ditto", "-x", "-k", zpath, tmp], check=True, capture_output=True)
        app = os.path.join(tmp, "iTerm.app")
        if not os.path.isdir(app):
            raise RuntimeError("the download didn't contain iTerm.app")
        job.update(step="Checking signature")
        check_signature(app)
        job.update(step="Installing")
        dest_dir = "/Applications" if os.access("/Applications", os.W_OK) else os.path.join(HOME, "Applications")
        os.makedirs(dest_dir, exist_ok=True)
        shutil.move(app, os.path.join(dest_dir, "iTerm.app"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    open_iterm()


def check_signature(app):
    """Raise unless `app` has a valid signature from iTerm2's developer."""
    v = subprocess.run(["codesign", "--verify", "--deep", "--strict", app], capture_output=True, text=True)
    if v.returncode != 0:
        raise RuntimeError(f"iTerm2's signature didn't verify: {v.stderr.strip()[:200]}")
    info = subprocess.run(["codesign", "-dv", app], capture_output=True, text=True).stderr
    if f"TeamIdentifier={ITERM_TEAM}" not in info:
        raise RuntimeError("the download isn't signed by iTerm2's developer; not installing it")


def open_iterm():
    subprocess.run(["open", "-a", "iTerm"], check=False)


def setup_tmux():
    exe = shutil.which("tabnap") or f"{sys.executable} -m tabnap"
    return wizard.setup_tmux(exe)
