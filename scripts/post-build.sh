#!/bin/sh
set -eu
target=$1
project=$(CDPATH='' cd -- "$(dirname "$0")/.." && pwd)
cert=${RAUC_CERT:-$project/keys/dev.cert.pem}
for option in OVERLAY_FS DM_VERITY BLK_DEV_DM SQUASHFS BLK_DEV_LOOP GPIO_CDEV IPV6; do
    grep -q "^CONFIG_$option=y$" "$BUILD_DIR/linux-custom/.config" || {
        echo "Required kernel option CONFIG_$option is not built in; run ./build.sh linux-reconfigure" >&2
        exit 1
    }
done
[ "$(stat -c %Y "$BINARIES_DIR/zImage")" -ge "$(stat -c %Y "$BUILD_DIR/linux-custom/.config")" ] || {
    echo "Kernel image is older than its configuration; finish kernel rebuild first" >&2
    exit 1
}
[ -f "$cert" ]
install -D -m 0644 "$cert" "$target/etc/rauc/ca.cert.pem"
mkdir -p "$target/oem" "$target/userdata" "$target/boot" "$target/credentials" "$target/run" "$target/root" "$target/home"
cp -a "$project/oem/." "$target/oem/"
# Buildroot does not rebuild a local package when only its sources change.
# Always refresh the web application before constructing OEM/update images.
mkdir -p "$target/oem/app"
cp -a "$project/web/"*.py "$project/web/static" "$project/web/templates" "$target/oem/app/"
printf '%s\n' "${PRINTSERVER_RELEASE:-1.3.6}" > "$target/etc/printserver-release"
cp "$target/etc/printserver-release" "$target/oem/release"
/bin/date -u +%s > "$target/etc/printserver-build-epoch"
# Kernel, DTB and initramfs are packaged in separate boot_a/boot_b images.
find "$target/boot" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
rm -f "$target/etc/resolv.conf"
ln -s /run/systemd/resolve/resolv.conf "$target/etc/resolv.conf"
rm -f "$target/var/run" "$target/var/lock"
ln -s /run "$target/var/run"
ln -s /run/lock "$target/var/lock"
# Replace Dropbear's volatile default before initramfs persists it.
if [ -L "$target/etc/dropbear" ]; then rm "$target/etc/dropbear"; fi
mkdir -p "$target/etc/dropbear"
touch "$target/etc/machine-id"
mkdir -p "$target/etc/systemd/system/multi-user.target.wants"
for unit in printserver-admin.service ipp-usb.service printserver-web.service printserver-health.service printserver-smb.service nginx.service avahi-daemon.service rauc.service systemd-networkd.service systemd-resolved.service systemd-timesyncd.service dropbear.service; do
    ln -sf "/usr/lib/systemd/system/$unit" "$target/etc/systemd/system/multi-user.target.wants/$unit"
done
for unit in smb smbd nmb nmbd samba samba-ad-dc winbind ctdb; do
    ln -sf /dev/null "$target/etc/systemd/system/$unit.service"
done
mkdir -p "$target/etc/systemd/system/timers.target.wants"
ln -sf /usr/lib/systemd/system/printserver-logrotate.timer "$target/etc/systemd/system/timers.target.wants/printserver-logrotate.timer"
# Persistent /var must contain directories, including on an incremental build
# whose old SysV skeleton had /var/log and /var/lib symlinks into /tmp.
for dir in log lib cache spool tmp; do
    if [ -L "$target/var/$dir" ]; then rm "$target/var/$dir"; fi
    mkdir -p "$target/var/$dir"
done
chmod 1777 "$target/var/tmp"
# Serve nginx only once OEM and the web process are ready.
# Runtime state is mounted by initramfs before systemd starts.
python3 "$project/scripts/stage-oem.py" "$target" "$HOST_DIR"
python3 "$project/scripts/check-runtime.py" "$target" "$HOST_DIR"
python3 "$project/scripts/make-initramfs.py" "$target" "$BINARIES_DIR" "$HOST_DIR"
