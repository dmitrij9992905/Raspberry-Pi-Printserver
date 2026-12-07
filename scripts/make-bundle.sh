#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
project=$PWD
PATH="$project/output/host/bin:$project/output/host/sbin:$PATH"
export PATH
./scripts/ensure-keys.sh
key=${RAUC_KEY:-$project/keys/dev.key.pem}
cert=${RAUC_CERT:-$project/keys/dev.cert.pem}
version=${RAUC_VERSION:-1.3.4}
case "$version" in ''|*[!A-Za-z0-9._+-]*) echo "Invalid RAUC_VERSION" >&2; exit 1 ;; esac
images=$project/output/images
# Check the actual images before signing, including previously built images.
check_release() {
    recorded=$(debugfs -R "cat $2" "$images/$1" 2>/dev/null)
    if [ "$recorded" != "$version" ]; then
        printf '%s: expected release %s, found %s\n' "$1" "$version" "${recorded:-unknown}" >&2
        exit 1
    fi
}
check_release rootfs.ext4 /etc/printserver-release
check_release oem.ext4 /release
check_release boot-a.ext4 /release
# Start with an empty directory so unrelated provisioning files cannot enter
# an update when reusing a build tree.
work=$(mktemp -d "$project/output/bundle.XXXXXX")
trap 'rm -rf "$work"' EXIT
cp --sparse=always "$images/rootfs.ext4" "$work/rootfs.ext4"
cp --sparse=always "$images/oem.ext4" "$work/oem.ext4"
cp --sparse=always "$images/boot-a.ext4" "$work/boot.ext4"
cp scripts/slot-hook.sh "$work/slot-hook"
cat > "$work/manifest.raucm" <<EOF
[update]
compatible=pi1-bplus-printserver-v2
version=$version

[bundle]
format=verity

[hooks]
filename=slot-hook

[image.rootfs]
filename=rootfs.ext4
hooks=post-install

[image.boot]
filename=boot.ext4
hooks=post-install

[image.oem]
filename=oem.ext4
hooks=post-install
EOF
bundle="$images/pi-printserver-$version.raucb"
# RAUC refuses to overwrite an existing output; use an atomic final rename.
rm -f "$bundle.tmp"
"$project/output/host/bin/rauc" bundle --cert="$cert" --key="$key" "$work" "$bundle.tmp"
# Match the device's codeSigning certificate purpose without host slot/state access.
verify_conf="$project/output/bundle-verify.conf"
cat > "$verify_conf" <<EOF
[system]
compatible=pi1-bplus-printserver-v2
bootloader=uboot

[keyring]
path=$cert
check-purpose=codesign
EOF
"$project/output/host/bin/rauc" --conf="$verify_conf" info "$bundle.tmp"
mv "$bundle.tmp" "$bundle"
(cd "$images" && sha256sum sdcard.img sdcard.img.xz "pi-printserver-$version.raucb" > SHA256SUMS)
printf 'Factory image: %s\nUpdate bundle: %s\n' "$images/sdcard.img" "$bundle"
