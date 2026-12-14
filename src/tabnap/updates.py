"""Updates: the newest tabnap release on GitHub, and installing it the same way tabnap was installed.

The check is one unauthenticated request to the GitHub API a day; it sends nothing but tabnap's version
in the User-Agent. Installing runs `uv tool install` / `pipx install` for the release's tag, then the
daemon exits and its service manager starts the new version.
"""
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request

from tabnap import __version__

REPO = os.environ.get("TABNAP_UPDATE_REPO") or "rhuthik/tabnap"
CHECK_SECONDS = 24 * 3600
TAG_RE = re.compile(r"^v?(\d+(?:\.\d+){1,3})$")


def parse(version):
    m = TAG_RE.match(str(version or "").strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else ()


def newer(candidate, current=__version__):
    a, b = parse(candidate), parse(current)
    return bool(a) and bool(b) and a > b


def fetch_latest(timeout=10):
    """{"version", "tag", "notes", "url", "published"} for the latest GitHub release, or None if it has no
    version tag. Raises OSError / ValueError when GitHub can't be reached or answers nonsense."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": f"tabnap/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # no release published yet
            return None
        raise
    tag = str(data.get("tag_name") or "")
    m = TAG_RE.match(tag)
    if not m:
        return None
    return {"version": m.group(1), "tag": tag, "notes": str(data.get("body") or "")[:20000],
            "url": str(data.get("html_url") or f"https://github.com/{REPO}/releases"),
            "published": str(data.get("published_at") or "")}


def how_installed(prefix=None):
    """"uv" or "pipx" when tabnap can update itself; "local" for an install from a checkout (update it with
    git pull); "other" for anything else (pip into some environment: tabnap leaves that to you)."""
    prefix = prefix or sys.prefix
    receipt = os.path.join(prefix, "uv-receipt.toml")
    if os.path.exists(receipt):
        try:
            with open(receipt, "rb") as fh:
                reqs = tomllib.load(fh).get("tool", {}).get("requirements", [])
        except (OSError, tomllib.TOMLDecodeError):
            return "other"
        mine = next((r for r in reqs if isinstance(r, dict) and r.get("name") == "tabnap"), {})
        return "local" if mine.get("editable") or mine.get("directory") or mine.get("path") else "uv"
    if f"{os.sep}pipx{os.sep}venvs{os.sep}" in prefix + os.sep:
        return "pipx"
    return "other"


def install_command(tag, method):
    """argv that installs release `tag`, or None when this install can't update itself."""
    if not TAG_RE.match(tag or ""):
        raise ValueError(f"not a release tag: {tag!r}")
    from tabnap.groups import find_binary
    extra = "[iterm]" if sys.platform == "darwin" else ""
    # The tag's source archive, not git+https: a Mac without the developer tools has no git (its stand-in
    # pops an "install the command line tools" dialog and the install sits there).
    spec = f"tabnap{extra} @ https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz"
    if method == "uv" and find_binary("uv"):
        return [find_binary("uv"), "tool", "install", "--force", "--python", "3.12", spec]
    if method == "pipx" and find_binary("pipx"):
        return [find_binary("pipx"), "install", "--force", spec]
    return None


def install(tag, method=None, timeout=600):
    """Install release `tag`. Returns the installer's output; raises RuntimeError with it on failure."""
    argv = install_command(tag, method or how_installed())
    if not argv:
        raise RuntimeError("this tabnap wasn't installed with uv or pipx, so it can't update itself")
    out = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    text = (out.stdout + out.stderr).strip()
    if out.returncode != 0:
        raise RuntimeError(text[-800:] or f"exit {out.returncode}")
    return text
