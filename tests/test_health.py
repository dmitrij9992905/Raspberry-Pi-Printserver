import os
import subprocess
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('bad_service,bad_release,bad_mount', [
    ('', '', ''), ('printserver-smb.service', '', ''), ('dropbear.service', '', ''),
    ('ipp-usb-control', '', ''), ('ipp-usb-empty', '', ''),
    ('', '/boot/release', ''), ('', '/oem/release', ''),
    ('', '', '/boot'), ('', '', '/credentials'),
])
def test_slot_marked_good_only_when_complete_slot_is_ready(tmp_path,bad_service,bad_release,bad_mount):
    log=tmp_path/'commands'
    helpers={
        'mountpoint':'test "$2" != "$BAD_MOUNT"',
        'cmp':'test "$3" != "$BAD_RELEASE"', 'wget':'exit 0', 'sleep':'exit 0',
        'ipp-usb':'''case "$BAD_SERVICE" in
ipp-usb-control) echo 'Get http://localhost/status: ipp-usb daemon not running';;
ipp-usb-empty) exit 0;;
*) echo 'ipp-usb daemon: running';;
esac''',
        'systemctl':'''printf '%s\\n' "$*" >> "$HEALTH_LOG"
if [ "$1" = is-active ] && [ -n "$BAD_SERVICE" ] && [ "$3" = "$BAD_SERVICE" ]; then exit 1; fi
exit 0''',
        'rauc':'''printf 'RAUC %s\\n' "$*" >> "$HEALTH_LOG"'''
    }
    for name,body in helpers.items():
        script=tmp_path/name;script.write_text('#!/bin/sh\n'+body+'\n');script.chmod(0o755)
    env={**os.environ,'PATH':str(tmp_path)+':'+os.environ['PATH'],'HEALTH_LOG':str(log),
         'BAD_SERVICE':bad_service,'BAD_RELEASE':bad_release,'BAD_MOUNT':bad_mount}
    result=subprocess.run([str(ROOT/'overlay/usr/sbin/printserver-health')],env=env)
    failed = bool(bad_service or bad_release or bad_mount)
    assert result.returncode == int(failed)
    assert ('RAUC status mark-good' in log.read_text()) == (not failed)
    assert ('--no-block reboot' in log.read_text()) == failed
