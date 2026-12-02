#!/bin/sh
set -eu
# This receives Buildroot's temporary filesystem copy, NOT output/target.
target=$1
"$HOST_DIR/sbin/mkfs.ext4" -F -L oem_a -U random -m 0 \
    -O ^64bit,^metadata_csum,^orphan_file -d "$target/oem" "$BINARIES_DIR/oem.ext4" 512M
# Leave just the mountpoint in rootfs. OEM contents exist only in OEM images.
find "$target/oem" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
