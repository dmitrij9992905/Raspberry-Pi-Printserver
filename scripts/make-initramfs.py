#!/usr/bin/env python3
import gzip
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from elfdeps import copy_closure

root, images, host = map(Path, sys.argv[1:])
project = Path(__file__).resolve().parent.parent
readelf = next((host / 'bin').glob('*-readelf'))
with tempfile.TemporaryDirectory(prefix='printserver-initramfs-') as name:
    dest = Path(name)
    for folder in ('proc', 'sys', 'dev', 'run', 'newroot', 'userdata', 'etc', 'bin', 'sbin', 'usr/sbin'):
        (dest / folder).mkdir(parents=True, exist_ok=True)
    binaries = ['/bin/busybox', '/usr/sbin/gpio-reset', '/usr/sbin/grow-userdata']
    for tool in ('e2fsck', 'mkfs.ext4', 'resize2fs', 'sfdisk', 'blkid', 'blockdev'):
        matches = [f'/{d}/{tool}' for d in ('sbin', 'usr/sbin', 'bin', 'usr/bin') if (root / d / tool).exists()]
        if not matches:
            raise RuntimeError(f'Initramfs tool missing: {tool}')
        binaries.append(matches[0])
    copy_closure(root, binaries, dest, readelf)
    for applet in ('sh', 'mount', 'umount', 'mkdir', 'touch', 'sleep', 'cat', 'date', 'grep', 'cp', 'rm', 'ln', 'chmod', 'tr', 'kill', 'watchdog', 'switch_root', 'reboot'):
        (dest / 'bin' / applet).symlink_to('busybox')
    shutil.copy2(project / 'board/raspberrypi/init', dest / 'init')
    # Defaults needed by libext2fs and dynamic loader.
    for config in ('mke2fs.conf', 'ld.so.conf'):
        if (root / 'etc' / config).exists():
            shutil.copy2(root / 'etc' / config, dest / 'etc' / config)
    # gen_init_cpio can encode device nodes while building as an ordinary user.
    paths = sorted(dest.rglob('*'))
    spec = []
    for path in paths:
        name = '/' + str(path.relative_to(dest))
        mode = stat.S_IMODE(path.lstat().st_mode)
        if path.is_symlink():
            spec.append(f'slink {name} {path.readlink()} {mode:o} 0 0')
        elif path.is_dir():
            spec.append(f'dir {name} {mode:o} 0 0')
        else:
            spec.append(f'file {name} {path} {mode:o} 0 0')
    spec += ['nod /dev/console 600 0 0 c 5 1', 'nod /dev/null 666 0 0 c 1 3']
    specfile = dest / 'cpio-spec'
    specfile.write_text('\n'.join(spec) + '\n')
    generator = images.parent / 'build/linux-custom/usr/gen_init_cpio'
    archive = subprocess.check_output([str(generator), '-t', '0', str(specfile)])
    output = images / 'initramfs.cpio.gz'
    with open(output, 'wb') as stream:
        stream.write(gzip.compress(archive, compresslevel=9, mtime=0))
    subprocess.run([str(host / 'bin/mkimage'), '-A', 'arm', '-O', 'linux', '-T', 'ramdisk', '-C', 'gzip',
                    '-n', 'Pi Printserver early boot', '-d', str(output), str(images / 'uInitrd')], check=True)
