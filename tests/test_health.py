import json
import os
import subprocess
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]


def run_health(tmp_path,bad_service='',bad_release='',bad_mount='',restart_at=0,install_from=0,install_until=0):
    log=tmp_path/'commands';clock=tmp_path/'clock';clock.write_text('1000')
    helpers={
        'mountpoint':'test "$2" != "$BAD_MOUNT"',
        'cmp':'test "$3" != "$BAD_RELEASE"', 'wget':'exit 0', 'timeout':'exit 127',
        'cut':'cat "$HEALTH_CLOCK"',
        'sleep':'value=$(cat "$HEALTH_CLOCK"); echo "$((value + $1))" > "$HEALTH_CLOCK"',
        'ipp-usb':'''case "$BAD_SERVICE" in
ipp-usb-control) echo 'Get http://localhost/status: ipp-usb daemon not running';;
ipp-usb-empty) exit 0;;
*) echo 'ipp-usb daemon: running';;
esac''',
        'systemctl':'''printf '%s\\n' "$*" >> "$HEALTH_LOG"
if [ "$1" = is-active ] && [ -n "$BAD_SERVICE" ] && [ "$3" = "$BAD_SERVICE" ]; then exit 1; fi
if [ "$1" = show ]; then
 if [ "$RESTART_AT" -gt 0 ] && [ "$(cat "$HEALTH_CLOCK")" -ge "$RESTART_AT" ]; then echo second; else echo first; fi
fi
exit 0''',
        'busctl':'''time=$(cat "$HEALTH_CLOCK")
if [ "$time" -ge "$INSTALL_FROM" ] && [ "$time" -lt "$INSTALL_UNTIL" ]; then
    echo 's "installing"'
else
    echo 's "idle"'
fi''',
        'rauc':'''printf 'RAUC %s @%s\\n' "$*" "$(cat "$HEALTH_CLOCK")" >> "$HEALTH_LOG"'''
    }
    for name,body in helpers.items():
        script=tmp_path/name;script.write_text('#!/bin/sh\n'+body+'\n');script.chmod(0o755)
    env={**os.environ,'PATH':str(tmp_path)+':'+os.environ['PATH'],'HEALTH_LOG':str(log),'HEALTH_CLOCK':str(clock),
         'PRINTSERVER_BOOT_STATUS':str(tmp_path/'boot.json'),'RESTART_AT':str(restart_at),
         'INSTALL_FROM':str(install_from),'INSTALL_UNTIL':str(install_until),
         'BAD_SERVICE':bad_service,'BAD_RELEASE':bad_release,'BAD_MOUNT':bad_mount}
    result=subprocess.run([str(ROOT/'overlay/usr/sbin/printserver-health')],env=env,timeout=20)
    return result,log.read_text(),json.loads((tmp_path/'boot.json').read_text())


@pytest.mark.parametrize('bad_service,bad_release,bad_mount', [
    ('', '', ''), ('printserver-smb.service', '', ''), ('dropbear.service', '', ''),
    ('printserver-admin.service','',''), ('ipp-usb-control', '', ''), ('ipp-usb-empty', '', ''),
    ('', '/boot/release', ''), ('', '/oem/release', ''), ('', '', '/boot'), ('', '', '/credentials'),
])
def test_slot_marked_good_only_when_complete_slot_is_ready(tmp_path,bad_service,bad_release,bad_mount):
    result,log,state=run_health(tmp_path,bad_service,bad_release,bad_mount)
    failed=bool(bad_service or bad_release or bad_mount)
    assert result.returncode==int(failed)
    assert ('RAUC status mark-good' in log)==(not failed)
    assert ('--no-block reboot' in log)==failed
    assert state['state']==('failed' if failed else 'confirmed')
    if not failed:assert 'RAUC status mark-good @1060' in log


def test_service_restart_resets_the_full_minute_of_validation(tmp_path):
    result,log,state=run_health(tmp_path,restart_at=1030)
    assert result.returncode==0 and state['state']=='confirmed'
    assert 'RAUC status mark-good @1090' in log



def test_installation_can_outlast_boot_deadline_without_reboot(tmp_path):
    result, log, state = run_health(tmp_path, bad_service='printserver-web.service',
                                    install_from=1160, install_until=1600)
    assert result.returncode == 1 and state['state'] == 'failed'
    assert '--no-block reboot' in log
    assert int((tmp_path / 'clock').read_text()) >= 1897
