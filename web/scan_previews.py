"""Persistent previews rendered by one background worker, outside HTTP threads."""
import hashlib
import json
import logging
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from scan_documents import document_page, document_pages, THUMBNAIL_SIZE

LOG = logging.getLogger(__name__)


class PreviewCache:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='scan-preview')
        self.lock = threading.Lock()
        self.pending = {}
        self.errors = {}

    def folder(self, source):
        info = source.stat()
        revision = f'v1:{source.name}:{info.st_size}:{info.st_mtime_ns}:{info.st_ino}'
        return self.root / hashlib.sha256(revision.encode()).hexdigest()

    def request(self, source, kind, page=1):
        folder = self.folder(source)
        target = folder / ('info.json' if kind == 'info' else 'thumbnail.jpg' if kind == 'thumbnail' else f'page-{page}.jpg')
        if target.is_file():
            return target
        if page < 1:
            raise ValueError('Неверный номер страницы')
        info = folder / 'info.json'
        if info.is_file() and page > json.loads(info.read_text())['pages']:
            raise ValueError('Страница не найдена')
        key = (folder.name, page)
        with self.lock:
            if key in self.errors:
                raise RuntimeError(self.errors[key])
            if key not in self.pending and len(self.pending) < 8:
                self.pending[key] = self.executor.submit(self.prepare, source, folder, page)
        return None

    def prepare(self, source, folder, page=1):
        key = (folder.name, page)
        try:
            info = folder / 'info.json'
            pages = json.loads(info.read_text())['pages'] if info.is_file() else document_pages(source)
            if not 1 <= page <= pages:
                raise ValueError('Страница не найдена')
            stream, _ = document_page(source, page)
            with stream, TemporaryDirectory(dir=self.root) as work:
                work = Path(work)
                with Image.open(stream) as image, image.convert('RGB') as preview:
                    preview.save(work / f'page-{page}.jpg', 'JPEG', quality=85)
                    if page == 1:
                        preview.thumbnail(THUMBNAIL_SIZE)
                        preview.save(work / 'thumbnail.jpg', 'JPEG', quality=80)
                (work / 'info.json').write_text(json.dumps({'pages': pages}))
                # Never publish a preview if the source changed while rendering.
                if self.folder(source) != folder:
                    return
                folder.mkdir(parents=True, exist_ok=True)
                for asset in work.iterdir():
                    asset.replace(folder / asset.name)
        except Exception as error:
            LOG.exception('Preview failed for %s', source.name)
            with self.lock:
                if len(self.errors) >= 128:
                    self.errors.pop(next(iter(self.errors)))
                self.errors[key] = f'{source.name}: {error}'
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def discard(self, source):
        folder = self.folder(source)
        # In-flight readers may finish through their existing file descriptors.
        shutil.rmtree(folder, ignore_errors=True)
