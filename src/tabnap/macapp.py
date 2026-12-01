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

from tabnap import __version__
from tabnap.config import HOME

APP = os.path.join(HOME, "Applications", "Tabnap.app")
BUNDLE_ID = "io.github.tabnap.app"
SCHEME = "tabnap"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/"
              "Support/lsregister")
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


def installed_version():
    try:
        import plistlib
        with open(os.path.join(APP, "Contents", "Info.plist"), "rb") as fh:
            return plistlib.load(fh).get("CFBundleShortVersionString", "")
    except (OSError, ValueError):
        return ""


def install():
    """(Re)build ~/Applications/Tabnap.app from the bundled binary. Returns its path."""
    if not available():
        raise RuntimeError("the Tabnap window is macOS only (and this build doesn't include it)")
    cli = shutil.which("tabnap") or os.path.join(HOME, ".local/bin/tabnap")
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
            fh.write(info_plist(__version__, cli))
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
    return APP


def ensure_current():
    """Rebuild the app when it's from an older tabnap (after an update). Quiet; never raises."""
    try:
        if available() and os.path.isdir(APP) and installed_version() != __version__:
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
