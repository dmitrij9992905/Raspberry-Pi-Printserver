#!/usr/bin/env bash
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
image=pi-printserver-build:2025.02.20
if [[ ${1:-} == image ]]; then
    shift
    exec docker build -t "$image" "$project_dir" "$@"
fi
args=(run --rm --init --user "$(id -u):$(id -g)"
    --env HOME=/tmp/build-home --env BR2_DL_DIR=/workspace/dl
    --env BR2_CCACHE_DIR=/workspace/ccache
    --volume "$project_dir:/workspace" --workdir /workspace)
for name in RAUC_KEY RAUC_CERT RAUC_VERSION; do
    if [[ -v $name ]]; then args+=(--env "$name=${!name}"); fi
done
if [[ -t 0 && -t 1 ]]; then args+=(-it); fi
if [[ $# == 0 ]]; then set -- ./build.sh; fi
exec docker "${args[@]}" "$image" "$@"
