#!/usr/bin/env python3
"""Read an MBR/EBR SD image without mounts or root privileges."""
import struct
import sys
from pathlib import Path

SECTOR = 512
MiB = 1024**2


def partitions(image):
    def table(sector):
        image.seek(sector * SECTOR)
        data = image.read(SECTOR)
        if data[510:] != b'\x55\xaa':
            raise ValueError(f'Bad partition-table signature at {sector}')
        return [struct.unpack('<B3sB3sII', data[446+i*16:462+i*16]) for i in range(4)]
    result = {}
    entries = table(0)
    for number, (boot, _, kind, _, start, size) in enumerate(entries, 1):
        if kind:
            result[number] = {'start': start, 'size': size, 'type': kind, 'boot': boot}
    extended = result[4]['start']
    sector, number, seen = extended, 5, set()
    while True:
        if sector in seen:
            raise ValueError('EBR cycle')
        seen.add(sector)
        first, next_entry, *_ = table(sector)
        _, _, kind, _, offset, size = first
        if not kind:
            break
        result[number] = {'start': sector+offset, 'size': size, 'type': kind}
        if next_entry[2] == 0:
            break
        sector = extended + next_entry[4]
        number += 1
    return result


def verify(path):
    with open(path, 'rb') as image:
        parts = partitions(image)
        assert set(parts) == set(range(1,11)), parts
        assert parts[1]['start'] == 8192
        assert parts[1]['size'] * SECTOR == 64 * MiB
        assert parts[1]['type'] == 0x0c and parts[1]['boot'] == 0x80
        assert parts[4]['type'] in (0x05, 0x0f, 0x85)
        expected = {2: ('rootfs_a', 2048), 3: ('rootfs_b', 2048), 5: ('oem_a', 512), 6: ('oem_b', 512), 7: ('boot_a', 64), 8: ('boot_b', 64), 9: ('credentials', 16), 10: ('userdata', 64)}
        for number, (label, size) in expected.items():
            p = parts[number]
            assert p['size'] * SECTOR == size * MiB, (number, p)
            image.seek(p['start'] * SECTOR + 1024)
            sb = image.read(1024)
            assert sb[56:58] == b'\x53\xef', (number, 'not ext4')
            assert sb[120:136].rstrip(b'\0').decode() == label, (number, 'bad label')
        previous_end = 0
        for number in [1,2,3,5,6,7,8,9,10]:
            p = parts[number]
            assert p['start'] >= previous_end
            previous_end = p['start'] + p['size']
        assert parts[5]['start'] >= parts[4]['start']
        assert previous_end <= parts[4]['start'] + parts[4]['size']
        assert Path(path).stat().st_size < 8_000_000_000
        assert previous_end*SECTOR <= Path(path).stat().st_size
        print('Verified: MBR + extended, rootfs 2×2 GiB, OEM 2×512 MiB, boot 2×64 MiB, credentials 16 MiB, userdata 64 MiB')
        for number, entry in parts.items():
            print(f'p{number}: offset={entry["start"]*SECTOR}, bytes={entry["size"]*SECTOR}')
    return parts


if __name__ == '__main__':
    verify(sys.argv[1])
