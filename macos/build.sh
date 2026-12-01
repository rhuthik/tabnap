#!/bin/sh
# Build the Tabnap window (universal binary, ad-hoc signed) and its icon into src/tabnap/macapp/.
# Run after changing main.swift or icon.swift; commit the outputs (installs from git don't compile Swift).
set -eu
cd "$(dirname "$0")"
OUT=../src/tabnap/macapp
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT"

for arch in arm64 x86_64; do
  swiftc -O -target "$arch-apple-macos12" main.swift -o "$TMP/Tabnap-$arch"
done
lipo -create "$TMP/Tabnap-arm64" "$TMP/Tabnap-x86_64" -output "$OUT/Tabnap"
strip -x "$OUT/Tabnap" 2>/dev/null || true
codesign --force --sign - "$OUT/Tabnap"

swift icon.swift "$TMP/icon.png"
ICONSET="$TMP/AppIcon.iconset"
mkdir "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$TMP/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$TMP/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$OUT/AppIcon.icns"
ls -l "$OUT"
