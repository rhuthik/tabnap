#!/bin/sh
# tabnap installer:  curl -fsSL https://raw.githubusercontent.com/rhuthik/tabnap/main/install.sh | sh
#
# One command, no questions: installs uv if needed, then tabnap, then opens the Tabnap setup window on macOS
# (`tabnap onboard`) or asks in the terminal (`tabnap install`). Nothing is installed system-wide.
#
# Everything comes from GitHub: tabnap and its dependencies as the latest release's wheelhouse (some networks
# can't reach PyPI), Python from uv's builds there. Needs no git (a Mac without the developer tools has none).
# If the wheelhouse can't be fetched, it falls back to installing from source with PyPI.
set -eu

REPO="rhuthik/tabnap"
WHEELHOUSE="${TABNAP_WHEELHOUSE:-https://github.com/$REPO/releases/latest/download/tabnap-wheelhouse.tar.gz}"
SOURCE="${TABNAP_SOURCE:-https://github.com/$REPO/archive/refs/heads/main.tar.gz}"
EXTRA=""
[ "$(uname)" = "Darwin" ] && EXTRA="[iterm]"   # iTerm2 support needs the iterm2 Python package

if [ -t 1 ]; then B="$(printf '\033[1m')"; D="$(printf '\033[2m')"; R="$(printf '\033[0m')"; else B=""; D=""; R=""; fi
say() { printf '%s\n' "$*"; }
step() { printf '\n%s[%s/3] %s%s\n' "$B" "$1" "$2" "$R"; }
hint() { printf '%s      %s%s\n' "$D" "$*" "$R"; }

step 1 "Getting uv, the tool tabnap installs with"
UV="$(command -v uv || true)"
[ -n "$UV" ] || [ ! -x "$HOME/.local/bin/uv" ] || UV="$HOME/.local/bin/uv"
if [ -n "$UV" ]; then
  say "      Found $UV"
else
  hint "Not installed: getting it from astral.sh into ~/.local/bin."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  UV="$HOME/.local/bin/uv"
  [ -x "$UV" ] || UV="$(command -v uv)"
fi

step 2 "Downloading and installing tabnap"
hint "Usually under a minute. The first time, uv also downloads Python (about 25 MB)."
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
if [ -z "${TABNAP_SOURCE:-}" ] && curl -fL --progress-bar --retry 2 "$WHEELHOUSE" -o "$tmp/wheelhouse.tar.gz" \
    && tar -xzf "$tmp/wheelhouse.tar.gz" -C "$tmp"; then
  # --no-index: everything tabnap needs is in the wheelhouse, so PyPI is never asked.
  "$UV" tool install --force --python 3.12 --no-index --find-links "$tmp/wheelhouse" "tabnap$EXTRA"
else
  [ -n "${TABNAP_SOURCE:-}" ] || hint "Couldn't get the wheelhouse; installing from source instead."
  # --refresh-package: fetch the source again rather than reusing a cached copy of an older one.
  "$UV" tool install --force --refresh-package tabnap --python 3.12 "tabnap$EXTRA @ $SOURCE"
fi

# So new terminals find `tabnap` (uv may have come from Homebrew, which doesn't put ~/.local/bin on PATH).
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) "$UV" tool update-shell >/dev/null 2>&1 && hint "Added ~/.local/bin to your PATH: new terminals find tabnap." || true ;;
esac

TABNAP="$(command -v tabnap || true)"
[ -n "$TABNAP" ] || TABNAP="$HOME/.local/bin/tabnap"
if [ ! -x "$TABNAP" ]; then
  say "Installed, but tabnap isn't on your PATH yet. Add ~/.local/bin to PATH, then run: tabnap install"
  exit 0
fi

# On a Mac at the screen, setup happens in the Tabnap window; elsewhere (Linux, SSH, TABNAP_CLI=1) in the terminal.
if [ "$(uname)" = "Darwin" ] && [ -z "${SSH_CONNECTION:-}" ] && [ -z "${TABNAP_CLI:-}" ]; then
  step 3 "Starting tabnap and opening the setup window"
  "$TABNAP" onboard
else
  step 3 "Setting up tabnap"
  "$TABNAP" install </dev/tty
fi
