"""Copy only the target ELF dependencies; never execute target binaries."""
import os
import re
import shutil
import subprocess
from pathlib import Path


def resolve(root, path):
    path = Path(os.path.normpath('/' + str(path).lstrip('/')))
    for _ in range(40):
        parts = path.parts[1:]
        current = root
        for i, part in enumerate(parts):
            current /= part
            if current.is_symlink():
                link = Path(os.readlink(current))
                base = link if link.is_absolute() else Path('/') / current.parent.relative_to(root) / link
                path = Path(os.path.normpath(str(base.joinpath(*parts[i + 1:]))))
                break
        else:
            return current
    raise RuntimeError(f'Symlink loop: {path}')


def dependencies(root, binary, readelf, known=None):
    source = resolve(root, binary)
    if source.read_bytes()[:4] != b'\x7fELF':
        return []
    out = subprocess.check_output([str(readelf), '-l', '-d', str(source)], text=True)
    result = re.findall(r'Requesting program interpreter: ([^\]]+)', out)
    origin = '/' + str(source.parent.relative_to(root))
    search = []
    for rpath in re.findall(r'\((?:RPATH|RUNPATH)\).*\[([^\]]+)\]', out):
        search.extend(p.replace('${ORIGIN}', origin).replace('$ORIGIN', origin) for p in rpath.split(':') if p)
    search += ['/lib', '/usr/lib', '/oem/lib', '/oem/usr/lib']
    for name in re.findall(r'\(NEEDED\).*\[([^\]]+)\]', out):
        if known and name in known:
            result.append(known[name])
            continue
        for folder in search:
            candidate = Path('/') / folder / name
            if resolve(root, candidate).exists():
                result.append(str(candidate))
                break
        else:
            raise RuntimeError(f'Missing dependency {name} of {binary}')
    return result


def copy_closure(root, paths, destination, readelf, flat=False):
    pending = list(map(str, paths))
    done = set()
    while pending:
        path = pending.pop()
        if path in done:
            continue
        done.add(path)
        source = resolve(root, path)
        pending.extend(dependencies(root, path, readelf))
        target = destination / (Path(path).name if flat else path.lstrip('/'))
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)
    return done
