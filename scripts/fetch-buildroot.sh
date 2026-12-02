#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
version=2025.02.20
archive="sources/buildroot-$version.tar.xz"
mkdir -p sources
if [ ! -f "$archive" ]; then
    curl -fL --retry 3 "https://buildroot.org/downloads/buildroot-$version.tar.xz" -o "$archive.tmp"
    mv "$archive.tmp" "$archive"
fi
printf '%s  %s\n' fa79fa606387b3d485a6cfd30eb2302b2cc30775ffb668f2a1269ff4c9674b6b "$archive" | sha256sum -c -
if [ ! -d "sources/buildroot-$version" ]; then tar -xf "$archive" -C sources; fi
