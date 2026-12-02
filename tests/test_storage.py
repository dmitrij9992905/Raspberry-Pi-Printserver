import json
import os
import subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def table(image):
    return json.loads(subprocess.check_output(['sfdisk','--json',str(image)]))['partitiontable']['partitions']


def test_userdata_grows_to_card_end_without_moving_other_partitions(tmp_path):
    image=tmp_path/'sd.img'
    with image.open('wb') as stream: stream.truncate(160*1024**2)
    layout='''label: dos
unit: sectors

start=8192, size=8192, type=c, bootable
start=16384, size=16384, type=83
start=32768, size=16384, type=83
start=49152, size=278528, type=f
start=51200, size=16384, type=83
start=69632, size=16384, type=83
start=88064, size=16384, type=83
start=106496, size=16384, type=83
start=124928, size=16384, type=83
start=143360, size=16384, type=83
'''
    subprocess.run(['sfdisk',str(image)],input=layout,text=True,check=True,capture_output=True)
    before=table(image)
    credentials = b'Externally provisioned credentials must survive growth.\n' * 64
    with image.open('r+b') as stream:
        stream.seek(before[8]['start']*512 + 1024)
        stream.write(credentials)
    fs=tmp_path/'userdata.ext4'
    subprocess.run(['mkfs.ext4','-F','-L','userdata',str(fs),'8M'],check=True,capture_output=True)
    with image.open('r+b') as stream:
        stream.seek(before[9]['start']*512)
        stream.write(fs.read_bytes())
    with image.open('rb') as stream:
        stream.seek(before[9]['start']*512+1024)
        superblock=stream.read(1024)
    with image.open('r+b') as stream: stream.truncate(256*1024**2)
    subprocess.run([str(ROOT/'overlay/usr/sbin/grow-userdata'),str(image)],
                   env={**os.environ,'PRINTSERVER_STORAGE_TEST':'1'},check=True,capture_output=True)
    after=table(image)
    with image.open('rb') as stream:
        stream.seek(after[9]['start']*512+1024)
        assert stream.read(1024)==superblock, 'Growth must preserve the ext4 signature'
        stream.seek(after[8]['start']*512 + 1024)
        assert stream.read(len(credentials)) == credentials
    for number in [0,1,2,4,5,6,7,8]:
        assert before[number] == after[number]
    assert before[9]['start'] == after[9]['start']
    assert after[9]['start']+after[9]['size'] == 256*1024**2//512
    assert before[3]['start']==after[3]['start']
    assert after[3]['start']+after[3]['size'] == 256*1024**2//512
    subprocess.run([str(ROOT/'overlay/usr/sbin/grow-userdata'),str(image)],
                   env={**os.environ,'PRINTSERVER_STORAGE_TEST':'1'},check=True,capture_output=True)
    assert after==table(image)
