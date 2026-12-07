#!/usr/bin/env python3
"""Place the application, Python runtime and its libraries in the OEM slot."""
import shutil
import sys
from pathlib import Path
from elfdeps import dependencies, copy_closure

root, host = map(Path, sys.argv[1:])
readelf = next((host / 'bin').glob('*-readelf'))
oem = root / 'oem'
def move_into_oem(source, target):
    if source.is_dir() and not source.is_symlink() and target.is_dir() and not target.is_symlink():
        # An incremental build can install only a new Python package into the target.
        for child in source.iterdir():
            move_into_oem(child, target / child.name)
        source.rmdir()
    else:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        shutil.move(source, target)


for folder, pattern in (('usr/lib', 'python3*'), ('usr/lib', 'libpython3*'), ('usr/bin', 'python3*'), ('usr/bin', 'gunicorn')):
    for source in (root / folder).glob(pattern):
        target = oem / source.relative_to(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        move_into_oem(source, target)
# The Python extension modules' native dependencies are private OEM copies.
needed = set()
for file in oem.rglob('*'):
    if file.is_file() and not file.is_symlink():
        with file.open('rb') as stream:
            if stream.read(4) == b'\x7fELF':
                needed.update(dependencies(root, '/' + str(file.relative_to(root)), readelf))
copy_closure(root, needed, oem / 'lib', readelf, flat=True)
