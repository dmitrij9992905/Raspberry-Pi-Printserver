import shutil
import subprocess

import pytest
from PIL import Image

from scan_documents import (document_page, document_pages, merge_pdf, page_dpi,
                            run_ghostscript, validate_document)


@pytest.mark.parametrize('count', [1, 11])
def test_jpeg_pdf_preserves_compressed_data_without_decoding(tmp_path, monkeypatch, count):
    sources, output = [], tmp_path / 'result.pdf'
    for index in range(count):
        source = tmp_path / f'scan-{index}.jpg'
        mode = 'L' if index % 2 else 'RGB'
        Image.new(mode, (600, 300), 120).save(source, dpi=(300, 150))
        sources.append(source)

    def no_decode(*args, **kwargs):
        pytest.fail('A JPEG must not be decoded or recompressed to assemble a PDF')

    monkeypatch.setattr(Image.Image, 'load', no_decode)
    monkeypatch.setattr('scan_documents.ghostscript', no_decode)
    merge_pdf(sources, output)
    pdf = output.read_bytes()
    assert all(source.read_bytes() in pdf for source in sources)
    assert f'/Count {count}'.encode() in pdf
    assert b'/MediaBox [0 0 144.000000 144.000000]' in pdf
    if shutil.which('gs'):
        assert document_pages(output) == count


@pytest.mark.parametrize('dpi', [None, 300, (300,), (0, 0), ('300', 300), (float('nan'), 300)])
def test_invalid_resolution_falls_back_to_300_dpi(dpi):
    image = Image.new('RGB', (1, 1))
    image.info['dpi'] = dpi
    assert page_dpi(image) == (300, 300)


def test_broken_scan_error_identifies_file(tmp_path):
    source = tmp_path / 'broken.jpg'
    source.write_bytes(b'\xff\xd8\xffpartial')
    with pytest.raises(RuntimeError, match='broken.jpg: JPEG оборван'):
        merge_pdf([source], tmp_path / 'result.pdf')


def test_ghostscript_error_includes_stdout_and_stderr(monkeypatch):
    def fail(command, stdout, stderr, timeout):
        stdout.write(b'Error: /ioerror in --read--\nDevice failed\n')
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr('scan_documents.subprocess.run', fail)
    with pytest.raises(RuntimeError, match='/ioerror'):
        run_ghostscript(['gs'], 5)


def test_ghostscript_timeout_is_readable(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired('gs', 5)

    monkeypatch.setattr('scan_documents.subprocess.run', timeout)
    with pytest.raises(RuntimeError, match='5 с'):
        run_ghostscript(['gs'], 5)


@pytest.mark.skipif(not shutil.which('gs'), reason='Ghostscript is required')
def test_mixed_pdf_jpeg_png_and_multipage_tiff_preserve_order(tmp_path):
    jpeg, png, tiff = (tmp_path / name for name in ['red.jpg', 'green.png', 'pages.tif'])
    Image.new('RGB', (80, 60), 'red').save(jpeg)
    Image.new('RGB', (80, 60), 'lime').save(png)
    with Image.new('RGB', (80, 60), 'blue') as first, Image.new('RGB', (80, 60), 'yellow') as second:
        first.save(tiff, save_all=True, append_images=[second])
    original = tmp_path / 'original.pdf'
    merge_pdf([jpeg], original)
    output = tmp_path / 'combined.pdf'
    merge_pdf([png, original, tiff], output)
    validate_document(output)
    assert document_pages(output) == 4
    assert document_pages(tiff) == 2
    for page, expected in enumerate([(0, 255, 0), (255, 0, 0), (0, 0, 255), (255, 255, 0)], 1):
        stream, mime = document_page(output, page)
        assert mime == 'image/png'
        with Image.open(stream) as image:
            pixel = image.getpixel((image.width // 2, image.height // 2))
            assert all(abs(actual - target) < 20 for actual, target in zip(pixel, expected))
    with pytest.raises(ValueError, match='Страница не найдена'):
        document_page(output, 5)


def test_tiff_viewer_renders_full_page_instead_of_thumbnail(tmp_path):
    source = tmp_path / 'pages.tif'
    with Image.new('RGB', (800, 600), 'red') as first, Image.new('RGB', (800, 600), 'blue') as second:
        first.save(source, save_all=True, append_images=[second])
    stream, mime = document_page(source, 2)
    with Image.open(stream) as image:
        assert image.size == (800, 600)
        assert image.getpixel((400, 300))[2] > 240


@pytest.mark.skipif(not shutil.which('gs'), reason='Ghostscript is required')
def test_pdf_viewer_preserves_landscape_orientation_and_limits_size(tmp_path):
    source, output = tmp_path / 'landscape.jpg', tmp_path / 'landscape.pdf'
    Image.new('RGB', (800, 600), 'red').save(source, dpi=(75, 75))
    merge_pdf([source], output)
    stream, _ = document_page(output, 1)
    with Image.open(stream) as image:
        assert image.width > image.height
        assert image.width <= 1400 and image.height <= 1800
        assert abs(image.width / image.height - 4 / 3) < .01
