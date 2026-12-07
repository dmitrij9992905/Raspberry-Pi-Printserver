#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
mkdir -p "${HOME}/.cache" sources dl output keys
./scripts/fetch-buildroot.sh
br="$PWD/sources/buildroot-2025.02.20"
# RAUC_VERSION is also a Buildroot package variable. Use a distinct name in build hooks.
export PRINTSERVER_RELEASE=${RAUC_VERSION:-1.3.4}
args=(-C "$br" O="$PWD/output" BR2_EXTERNAL="$PWD/external")
case ${1:-build} in
    configure) make "${args[@]}" pi_printserver_defconfig ;;
    menuconfig) test -f output/.config || make "${args[@]}" pi_printserver_defconfig
        make "${args[@]}" menuconfig ;;
    bundle) ./scripts/make-bundle.sh ;;
    test) python3 -m pytest -q tests
        if test -x output/host/bin/go; then
            output/host/bin/go test external/package/ipp-usb/ipptext.go external/package/ipp-usb/ipptext_test.go
        fi ;;
    build)
        ./scripts/ensure-keys.sh
        test -f output/.config || make "${args[@]}" pi_printserver_defconfig
        make "${args[@]}" olddefconfig
        make "${args[@]}" -j"${JOBS:-8}"
        ./scripts/make-bundle.sh ;;
    *) exec make "${args[@]}" "$@" ;;
esac
