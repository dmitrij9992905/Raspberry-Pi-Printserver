#!/usr/bin/env python3
"""Validate target ELF links and the OEM separation without executing ARM code."""
import sys
from pathlib import Path
from elfdeps import dependencies, resolve

root, host=map(Path,sys.argv[1:])
readelf=next((host/'bin').glob('*-readelf'))
for name in ['/usr/sbin/smbd','/usr/bin/smbpasswd','/usr/sbin/dropbear','/usr/sbin/ipp-usb','/usr/sbin/nginx','/usr/bin/rauc','/usr/bin/kmod','/usr/bin/gs','/usr/bin/htop','/usr/lib/systemd/systemd']:
    queue=[name];seen=set();known={}
    while queue:
        item=queue.pop()
        if item in seen: continue
        seen.add(item)
        assert resolve(root,item).is_file(), item
        for dep in dependencies(root,item,readelf,known):
            assert not dep.startswith('/oem/'),f'OS service {name} requires OEM: {dep}'
            known[Path(dep).name]=dep
            queue.append(dep)
    if name == '/usr/bin/kmod':
        assert any(lib.startswith('liblzma.so') for lib in known), 'modprobe lacks XZ support'
for order in (root/'lib/modules').glob('*/modules.order'):
    if order.stat().st_size:
        index = order.with_name('modules.dep')
        assert index.is_file() and '.ko.xz:' in index.read_text(), 'depmod did not index compressed modules'
assert (root/'oem/app/app.py').is_file()
assert (root/'oem/usr/bin/python3').exists()
site_packages = root / 'oem/usr/lib'
for pattern in ('python*/encodings/__init__.py', 'python*/site-packages/flask/__init__.py',
                'python*/site-packages/gunicorn/__init__.py', 'python*/site-packages/PIL/Image.py',
                'python*/site-packages/PIL/_imaging.*.so'):
    assert any(site_packages.glob(pattern)), f'Missing OEM Python runtime component: {pattern}'
assert (root/'oem/app/static/en.json').is_file(), 'Missing English interface catalog'
project = Path(__file__).resolve().parents[1]
sources = list((project/'web').glob('*.py'))
for folder in ('static', 'templates'):
    sources.extend(path for path in (project/'web'/folder).rglob('*') if path.is_file())
for source in sources:
    staged = root/'oem/app'/source.relative_to(project/'web')
    assert staged.is_file() and staged.read_bytes() == source.read_bytes(), f'Outdated OEM application file: {staged}; rebuild the images'
assert not (root/'usr/bin/python3').exists(), 'Python runtime must be in OEM'
print('Verified: OS services resolve their ELF dependencies independently of OEM Python')
