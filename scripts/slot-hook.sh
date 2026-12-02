#!/bin/sh
set -eu
[ "${1:-}" = slot-post-install ] || exit 0
case "$RAUC_SLOT_NAME" in
    rootfs.0) label=rootfs_a ;;
    rootfs.1) label=rootfs_b ;;
    boot.0) label=boot_a ;;
    boot.1) label=boot_b ;;
    oem.0) label=oem_a ;;
    oem.1) label=oem_b ;;
    *) echo "Unknown slot: $RAUC_SLOT_NAME" >&2; exit 1 ;;
esac
# RAUC mounts ext4 slots for post-install hooks. Updating the label is supported
# on a mounted filesystem; changing its UUID here would fail. All boot/mount
# paths in this appliance use explicit partition devices, independent of UUIDs.
tune2fs -L "$label" "$RAUC_SLOT_DEVICE"
