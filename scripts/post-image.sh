#!/bin/sh
set -eu
project=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
images=$1
work="$BUILD_DIR/printserver-genimage"
mkdir -p "$work/boot"
mkdir -p "$work/slot-boot"
cp "$images/zImage" "$images/bcm2708-rpi-b-plus.dtb" "$images/uInitrd" "$work/slot-boot/"
cp "$TARGET_DIR/etc/printserver-release" "$work/slot-boot/release"
"$HOST_DIR/sbin/mkfs.ext4" -F -L boot_a -U random -m 0 \
    -O ^64bit,^metadata_csum,^orphan_file -d "$work/slot-boot" "$images/boot-a.ext4" 64M
cp --sparse=always "$images/boot-a.ext4" "$images/boot-b.ext4"
"$HOST_DIR/sbin/tune2fs" -L boot_b -U random "$images/boot-b.ext4"
# Factory-only provisioning. OTA bundles never contain this filesystem.
mkdir -p "$work/factory/credentials"
cp "$project/credentials/"* "$work/factory/credentials/"
cp "$images/rpi-firmware/bootcode.bin" "$images/rpi-firmware/start.elf" \
    "$images/rpi-firmware/fixup.dat" "$project/board/raspberrypi/config.txt" \
    "$images/u-boot.bin" "$images/bcm2708-rpi-b-plus.dtb" "$work/boot/"
"$HOST_DIR/bin/mkimage" -A arm -T script -C none -n 'RAUC Pi Printserver A/B' \
    -d "$project/board/raspberrypi/boot.cmd" "$work/boot/boot.scr"
cp --sparse=always "$images/rootfs.ext4" "$images/rootfs-b.ext4"
"$HOST_DIR/sbin/tune2fs" -L rootfs_b -U random "$images/rootfs-b.ext4"
# OEM contains the business application and its private runtime/libraries.
cp --sparse=always "$images/oem.ext4" "$images/oem-b.ext4"
"$HOST_DIR/sbin/tune2fs" -L oem_b -U random "$images/oem-b.ext4"
cp "$work/boot/"* "$images/"
rm -rf "$work/tmp"
"$HOST_DIR/bin/genimage" --rootpath "$work/factory" --tmppath "$work/tmp" \
    --inputpath "$images" --outputpath "$images" --config "$project/board/raspberrypi/genimage.cfg" \
    --loglevel 5
python3 "$project/scripts/verify-image.py" "$images/sdcard.img"
xz -T8 -3 --keep --force "$images/sdcard.img"
