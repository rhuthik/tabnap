#!/bin/sh
# tabnap installer:  curl -fsSL https://raw.githubusercontent.com/rhuthik/tabnap/main/install.sh | sh
#
# Installs the `tabnap` command with uv (or pipx), then opens the Tabnap setup window on macOS (`tabnap onboard`)
# or asks in the terminal (`tabnap install`): which features you want, iTerm2 / tmux. Nothing is installed system-wide.
# Needs no git: tabnap comes as a source archive (a Mac without the developer tools has no git).
set -eu

SOURCE="${TABNAP_SOURCE:-https://github.com/rhuthik/tabnap/archive/refs/heads/main.tar.gz}"
if [ "$(uname)" = "Darwin" ]; then
  SPEC="tabnap[iterm] @ $SOURCE"   # iTerm2 support needs the iterm2 Python package
else
  SPEC="tabnap @ $SOURCE"
fi

if [ -t 1 ]; then B="$(printf '\033[1m')"; D="$(printf '\033[2m')"; R="$(printf '\033[0m')"; else B=""; D=""; R=""; fi
say() { printf '%s\n' "$*"; }
step() { printf '\n%s[%s/3] %s%s\n' "$B" "$1" "$2" "$R"; }
hint() { printf '%s      %s%s\n' "$D" "$*" "$R"; }
ask() {  # ask "question" -> 0 for yes
  printf '%s [Y/n] ' "$1"
  read -r answer </dev/tty || answer=""
  case "$answer" in [nN]*) return 1 ;; *) return 0 ;; esac
}

step 1 "Checking for uv or pipx"
UV="$(command -v uv || true)"
[ -n "$UV" ] || { [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"; } || true
if [ -n "$UV" ]; then
  say "      Found uv: $UV"
elif command -v pipx >/dev/null 2>&1; then
  say "      Found pipx: $(command -v pipx)"
else
  say "      tabnap installs with uv (https://docs.astral.sh/uv), a small Python tool manager. It isn't installed."
  if ask "      Install uv now (from astral.sh, into ~/.local/bin)?"; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
    UV="$HOME/.local/bin/uv"
    [ -x "$UV" ] || UV="$(command -v uv)"
  else
    say "Install uv or pipx, then run this again."
    exit 1
  fi
fi

step 2 "Downloading and installing tabnap"
hint "Usually under a minute. The first time, uv also downloads Python (about 25 MB); progress shows below."
if [ -n "$UV" ]; then
  # --refresh-package: fetch main again rather than reusing a cached copy of an older one.
  "$UV" tool install --force --refresh-package tabnap --python 3.12 "$SPEC"
else
  pipx install --force "$SPEC"
fi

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
