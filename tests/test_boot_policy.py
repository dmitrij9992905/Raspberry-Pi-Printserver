from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def test_ota_relabels_only_the_requested_slot(tmp_path):
    import os
    import subprocess
    helper=tmp_path/'tune2fs';log=tmp_path/'calls'
    helper.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOOK_LOG"\n');helper.chmod(0o755)
    for slot,label,dev in [('rootfs.0','rootfs_a','/dev/mmcblk0p2'),('rootfs.1','rootfs_b','/dev/mmcblk0p3'),('oem.0','oem_a','/dev/mmcblk0p5'),('oem.1','oem_b','/dev/mmcblk0p6'),('boot.0','boot_a','/dev/mmcblk0p7'),('boot.1','boot_b','/dev/mmcblk0p8')]:
        env={**os.environ,'PATH':str(tmp_path)+':'+os.environ['PATH'],'HOOK_LOG':str(log),'RAUC_SLOT_NAME':slot,'RAUC_SLOT_DEVICE':dev}
        subprocess.run([str(ROOT/'scripts/slot-hook.sh'),'slot-post-install'],env=env,check=True)
        assert log.read_text().splitlines()[-1]==f'-L {label} {dev}'


def run_boot_policy(tmp_path, *, attempts_a='3', attempts_b='3', fail_part='', save_ok='yes'):
    import os
    import subprocess
    harness = tmp_path / 'boot-policy.bash'
    harness.write_text('''
setenv() { local name=$1; shift; printf -v "$name" '%s' "$*"; }
setexpr() { printf -v "$1" '%s' "$(( $2 - $4 ))"; }
mmc() { :; }
wdt() { echo "WDT $*"; }
saveenv() { echo "SAVE $BOOT_A_LEFT $BOOT_B_LEFT"; test "$SAVE_OK" = yes; }
ext4load() { echo "LOAD $2 $4"; test "$2" != "0:$FAIL_PART"; }
bootz() { echo "BOOT $bootargs"; exit 0; }
source "$POLICY"
''')
    env = {**os.environ, 'POLICY': str(ROOT/'board/raspberrypi/boot.cmd'),
           'BOOT_ORDER': 'A B', 'BOOT_A_LEFT': attempts_a, 'BOOT_B_LEFT': attempts_b,
           'FAIL_PART': fail_part, 'SAVE_OK': save_ok}
    return subprocess.check_output(['bash', str(harness)], env=env, text=True)


def test_kernel_and_rootfs_use_matching_separate_partitions(tmp_path):
    out = run_boot_policy(tmp_path)
    assert 'SAVE 2 3' in out
    assert 'LOAD 0:7 /zImage' in out
    assert 'LOAD 0:7 /bcm2708-rpi-b-plus.dtb' in out
    assert 'LOAD 0:7 /uInitrd' in out
    assert 'root=/dev/mmcblk0p2' in out and 'rauc.slot=A' in out


def test_load_failure_falls_back_to_complete_b_slot(tmp_path):
    out = run_boot_policy(tmp_path, fail_part='7')
    assert 'SAVE 2 2' in out
    assert 'LOAD 0:8 /zImage' in out
    assert 'root=/dev/mmcblk0p3' in out and 'rauc.slot=B' in out


def test_exhausted_slots_stay_exhausted_and_leave_uart_available(tmp_path):
    out = run_boot_policy(tmp_path, attempts_a='0', attempts_b='0')
    assert 'LOAD ' not in out and 'SAVE ' not in out
    assert 'No bootable slot' in out
    assert 'WDT dev watchdog@7e100000' in out and 'WDT stop' in out


def test_boot_requires_persisted_attempt_counter(tmp_path):
    out = run_boot_policy(tmp_path, save_ok='no')
    assert 'SAVE ' in out
    assert 'LOAD ' not in out


def test_rauc_preserves_only_the_running_slot_before_install(tmp_path):
    import os
    import subprocess

    helper = tmp_path / 'fw_setenv'
    helper.write_text('#!/bin/sh\nprintf "%s\\n" "$*"\nexit "${SAVE_STATUS:-0}"\n')
    helper.chmod(0o755)
    hook = ROOT / 'overlay/usr/sbin/printserver-rauc-pre-install'
    env = {**os.environ, 'PATH': str(tmp_path) + ':' + os.environ['PATH']}
    for slot in ('A', 'B'):
        result = subprocess.run([hook], env={**env, 'RAUC_CURRENT_BOOTNAME': slot},
                                capture_output=True, text=True, check=True)
        assert result.stdout == f'BOOT_{slot}_LEFT 3\n'

    for slot, save_status in (('', '0'), ('invalid', '0'), ('B', '1')):
        result = subprocess.run([hook], env={**env, 'RAUC_CURRENT_BOOTNAME': slot,
                                           'SAVE_STATUS': save_status}, capture_output=True)
        assert result.returncode != 0
