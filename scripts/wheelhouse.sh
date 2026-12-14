#!/bin/sh
# Build dist/tabnap-wheelhouse.tar.gz: tabnap's wheel and its dependencies' pure-Python wheels, so the installer
# and updates never need PyPI (some networks can't reach it, or only slowly). Attached to each GitHub release by
# .github/workflows/release.yml.  Usage: scripts/wheelhouse.sh [out-dir]
set -eu
out="${1:-dist}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out" "$work/wheelhouse"
uv build --wheel --out-dir "$work/wheelhouse"
# py3-none-any wheels only: one wheelhouse for every Mac and Python version.
uvx --from pip pip download --quiet --only-binary=:all: --platform any --implementation py --abi none \
  --python-version 3.12 --dest "$work/wheelhouse" "iterm2>=2.7"
ls "$work/wheelhouse"
tar -C "$work" -czf "$out/tabnap-wheelhouse.tar.gz" wheelhouse
echo "wrote $out/tabnap-wheelhouse.tar.gz"
