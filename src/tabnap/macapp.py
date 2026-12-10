"""Tabnap.app: a small native window (macos/main.swift) showing the daemon's /app page: onboarding, the
walkthrough, updates and the session list. The prebuilt binary ships in the package; `tabnap app install`
wraps it in ~/Applications/Tabnap.app. Built here rather than downloaded, so macOS doesn't quarantine it.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from importlib import resources
from xml.sax.saxutils import escape

from tabnap.config import HOME, STATE_DIR

APP = os.path.join(HOME, "Applications", "Tabnap.app")
BUNDLE_ID = "io.github.tabnap.app"
SCHEME = "tabnap"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/"
              "Support/lsregister")
FINGERPRINT_FILE = os.path.join(STATE_DIR, "app-fingerprint")
PAGES = ("onboard", "setup", "features", "tour", "update", "sessions")


def info_plist(version, cli):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>{BUNDLE_ID}</string>
  <key>CFBundleName</key><string>Tabnap</string>
  <key>CFBundleDisplayName</key><string>Tabnap</string>
  <key>CFBundleExecutable</key><string>Tabnap</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>{escape(version)}</string>
  <key>CFBundleVersion</key><string>{escape(version)}</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>tabnap connects to iTerm2's Python API to put idle agent tabs to sleep and wake them.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>CFBundleURLTypes</key><array><dict>
    <key>CFBundleURLName</key><string>{BUNDLE_ID}</string>
    <key>CFBundleURLSchemes</key><array><string>{SCHEME}</string></array>
  </dict></array>
  <key>TabnapCLI</key><string>{escape(cli)}</string>
</dict></plist>
"""


def bundled(name):
    return resources.files("tabnap").joinpath("macapp", name)


def available():
    return sys.platform == "darwin" and bundled("Tabnap").is_file()


# The bundle only changes when the window itself does (its binary, icon or Info.plist), not with every tabnap
# release: macOS ties the "Tabnap may control iTerm2" approval to the bundle's exact signature, so rebuilding
# it on each update would ask again every time. Bump APP_VERSION when macos/ changes.
APP_VERSION = "2"


def cli_path():
    """Where the app finds `tabnap` (to start the service). The installer's spot first, so the path doesn't
    depend on which environment happens to build the app."""
    default = os.path.join(HOME, ".local/bin/tabnap")
    return default if os.path.exists(default) else (shutil.which("tabnap") or default)


def wanted_plist():
    return info_plist(APP_VERSION, cli_path())


def fingerprint():
    """Hash of everything install() puts in the bundle. Signing rewrites the binary in place, so the
    installed files can't be compared byte for byte; this is kept next to the state instead."""
    import hashlib
    h = hashlib.sha256(wanted_plist().encode())
    for name in ("Tabnap", "AppIcon.icns"):
        if bundled(name).is_file():
            h.update(bundled(name).read_bytes())
    return h.hexdigest()


def is_current():
    try:
        with open(FINGERPRINT_FILE) as fh:
            return os.path.isdir(APP) and fh.read().strip() == fingerprint()
    except OSError:
        return False


def install():
    """(Re)build ~/Applications/Tabnap.app from the bundled binary. Returns its path."""
    if not available():
        raise RuntimeError("the Tabnap window is macOS only (and this build doesn't include it)")
    os.makedirs(os.path.dirname(APP), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".Tabnap-", dir=os.path.dirname(APP))
    try:
        app = os.path.join(tmp, "Tabnap.app")
        os.makedirs(os.path.join(app, "Contents", "MacOS"))
        os.makedirs(os.path.join(app, "Contents", "Resources"))
        exe = os.path.join(app, "Contents", "MacOS", "Tabnap")
        with bundled("Tabnap").open("rb") as src, open(exe, "wb") as dst:
            shutil.copyfileobj(src, dst)
        os.chmod(exe, 0o755)
        if bundled("AppIcon.icns").is_file():
            with bundled("AppIcon.icns").open("rb") as src, \
                    open(os.path.join(app, "Contents", "Resources", "AppIcon.icns"), "wb") as dst:
                shutil.copyfileobj(src, dst)
        with open(os.path.join(app, "Contents", "Info.plist"), "w") as fh:
            fh.write(wanted_plist())
        with open(os.path.join(app, "Contents", "PkgInfo"), "w") as fh:
            fh.write("APPL????")
        # Ad-hoc signature over the whole bundle (binary + Info.plist): Apple silicon won't run unsigned code.
        subprocess.run(["codesign", "--force", "--sign", "-", app], capture_output=True, check=True)
        if os.path.isdir(APP):
            shutil.rmtree(APP)
        os.rename(app, APP)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    subprocess.run([LSREGISTER, "-f", APP], capture_output=True)  # so tabnap:// links find it right away
    os.makedirs(os.path.dirname(FINGERPRINT_FILE), exist_ok=True)
    with open(FINGERPRINT_FILE, "w") as fh:
        fh.write(fingerprint())
    return APP


def ensure_current():
    """Rebuild the app when the window itself changed (after an update). Quiet; never raises."""
    try:
        if available() and os.path.isdir(APP) and not is_current():
            install()
            return True
    except Exception:  # pylint: disable=broad-except
        pass
    return False


def open_page(page="", port=None, token=None):
    """Show `page` in the Tabnap window, or in the browser when the window isn't installed."""
    page = page if page in PAGES else ""
    if sys.platform == "darwin" and os.path.isdir(APP):
        subprocess.run(["open", f"{SCHEME}://{page or 'home'}"], check=False)
        return "app"
    if port and token:
        webbrowser.open(f"http://127.0.0.1:{port}/app?t={token}#{page}")
        return "browser"
    return ""
