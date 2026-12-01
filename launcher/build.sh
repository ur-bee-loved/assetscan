#!/usr/bin/env bash
# Builds remote/AssetScan.exe: the Windows launcher with Collect.ps1 and AssetScanLib.ps1
# built in. Rebuild it after any change to usb/assetscan/, so the .exe carries the same
# scripts as the stick. Needs Go 1.23 or later; runs on Linux, macOS or Git Bash on Windows.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"

rm -rf "$here/assetscan"
mkdir "$here/assetscan"
cp "$root/usb/assetscan/Collect.ps1" "$root/usb/assetscan/AssetScanLib.ps1" "$here/assetscan/"

# Windows PowerShell 5.1 reads these BOM-less scripts in the ANSI code page, so accents
# must be written as \u escapes; a literal one would show up garbled on the user's screen.
if LC_ALL=C grep -n $'[\x80-\xff]' "$here"/assetscan/*.ps1; then
    echo "The lines above have non-ASCII characters; write them as \\u escapes." >&2
    exit 1
fi

mkdir -p "$root/remote"
cd "$here"
go test ./...
GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags '-s -w -buildid=' \
    -o "$root/remote/AssetScan.exe" .
echo "Built $root/remote/AssetScan.exe"
