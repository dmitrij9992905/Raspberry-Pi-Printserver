import io
import threading

from PIL import Image

from app import atomic_json
from test_web import web, guest, wait_preview


def make_scan(app, client, name='scan.jpg'):
    source = app.config['SCANS'] / name
    Image.new('RGB', (2000, 1000), 'red').save(source)
    owner = client.get('/api/bootstrap').json['guest_session']
    atomic_json(app.config['STATE'] / 'scans-index.json', {name: {'owner': owner, 'created': 1}})
    return source


def test_card_and_viewer_reuse_persistent_previews_and_revalidate_access(web, monkeypatch):
    app, _, _ = web
    client, _ = guest(app)
    source = make_scan(app, client)
    first = wait_preview(client, '/api/scans/scan.jpg/thumbnail')
    assert first.status_code == 200 and first.mimetype == 'image/jpeg'
    assert first.headers['Cache-Control'] == 'private, no-cache'
    cache = app.extensions['scan_previews']
    cache.executor.shutdown(wait=True)
    assert (cache.folder(source) / 'page-1.jpg').is_file()
    assert (cache.folder(source) / 'thumbnail.jpg').is_file()

    def no_render(*args, **kwargs):
        raise AssertionError('Cached previews must not decode the original again')

    monkeypatch.setattr('scan_previews.document_page', no_render)
    monkeypatch.setattr('scan_previews.document_pages', no_render)
    # A new service instance must find the same files after a restart.
    from scan_previews import PreviewCache
    fresh_cache = PreviewCache(cache.root)
    assert fresh_cache.request(source, 'page').is_file()
    assert client.get('/api/scans/scan.jpg/document').json == {'pages': 1}
    viewer = client.get('/api/scans/scan.jpg/pages/1')
    assert viewer.status_code == 200 and viewer.mimetype == 'image/jpeg'
    with Image.open(io.BytesIO(viewer.data)) as image:
        assert image.width <= 1400 and image.height <= 1800
    assert client.get('/api/scans/scan.jpg/thumbnail', headers={'If-None-Match': first.headers['ETag']}).status_code == 304
    other, _ = guest(app)
    assert other.get('/api/scans/scan.jpg/thumbnail', headers={'If-None-Match': first.headers['ETag']}).status_code == 404


def test_missing_preview_does_not_hold_http_threads(web, monkeypatch):
    app, _, _ = web
    client, _ = guest(app)
    make_scan(app, client)
    started, release = threading.Event(), threading.Event()
    from scan_previews import document_page

    def slow(*args, **kwargs):
        started.set()
        release.wait(5)
        return document_page(*args, **kwargs)

    monkeypatch.setattr('scan_previews.document_page', slow)
    try:
        assert client.get('/api/scans/scan.jpg/thumbnail').status_code == 202
        assert started.wait(1)
        assert client.get('/print').status_code == 200
        assert client.get('/api/status').status_code == 200
    finally:
        release.set()
        app.extensions['scan_previews'].executor.shutdown(wait=True)


def test_changed_and_deleted_sources_do_not_keep_serving_stale_previews(web):
    app, _, _ = web
    client, headers = guest(app)
    source = make_scan(app, client)
    first = wait_preview(client, '/api/scans/scan.jpg/thumbnail').data
    cache = app.extensions['scan_previews']
    original_folder = cache.folder(source)
    Image.new('RGB', (600, 400), 'blue').save(source)
    second = wait_preview(client, '/api/scans/scan.jpg/thumbnail').data
    assert second != first and cache.folder(source) != original_folder
    current_folder = cache.folder(source)
    assert client.delete('/api/scans/scan.jpg', headers=headers).status_code == 200
    assert not current_folder.exists()
    assert client.get('/api/scans/scan.jpg/pages/1').status_code == 404
