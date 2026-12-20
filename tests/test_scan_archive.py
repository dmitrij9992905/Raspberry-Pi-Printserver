import shutil

import pytest
from PIL import Image

from app import atomic_json
from scan_documents import merge_pdf
from test_web import web, guest, wait_job, wait_preview


def owned_file(app, client, name):
    owner = client.get('/api/bootstrap').json['guest_session']
    atomic_json(app.config['STATE'] / 'scans-index.json', {name: {'owner': owner, 'created': 1}})
    return app.config['SCANS'] / name


@pytest.mark.skipif(not shutil.which('gs'), reason='Ghostscript is required')
def test_document_pages_are_readable_and_private(web):
    app, _, _ = web
    client, _ = guest(app)
    source = app.config['SCANS'] / 'image.png'
    Image.new('RGB', (480, 320), 'white').save(source)
    path = owned_file(app, client, 'scan.pdf')
    merge_pdf([source], path)
    assert wait_preview(client, '/api/scans/scan.pdf/document').json == {'pages': 1}
    assert wait_preview(client, '/api/scans/scan.pdf/pages/1').mimetype == 'image/jpeg'
    assert client.get('/api/scans/scan.pdf/pages/2').status_code == 422
    other, _ = guest(app)
    for suffix in ['/document', '/pages/1']:
        assert other.get('/api/scans/scan.pdf' + suffix).status_code == 404
        assert other.get('/api/admin/scans/scan.pdf' + suffix).status_code == 403


def test_pdf_job_returns_damaged_filename_and_reason(web):
    app, _, _ = web
    client, headers = guest(app)
    owned_file(app, client, 'damaged.jpg').write_bytes(b'\xff\xd8\xffunfinished')
    response = client.post('/api/scans/pdf', headers=headers,
                           json={'files': ['damaged.jpg'], 'save': False})
    assert response.status_code == 202
    job = wait_job(client, response.json)
    assert job['status'] == 'error'
    assert job['error'] == 'Не удалось собрать PDF из выбранных сканов'
    assert 'damaged.jpg' in job['details'] and 'JPEG оборван' in job['details']
    assert {path.name for path in app.config['SCANS'].iterdir()} == {'damaged.jpg'}


def test_document_error_returns_details(web):
    app, client, _ = web
    (app.config['SCANS'] / 'bad.png').write_bytes(b'not an image')
    response = wait_preview(client, '/api/scans/bad.png/document')
    assert response.status_code == 422
    assert response.json['error'] == 'Не удалось создать превью'
    assert response.json['details']
