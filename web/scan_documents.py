"""Render scan previews and assemble documents on the print server."""
import io
import math
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from PIL import Image, ImageOps

THUMBNAIL_SIZE = (240, 240)


def validate_document(path, suffix=None):
    """Reject incomplete transfers without expanding full-resolution scans in RAM."""
    suffix = suffix or path.suffix
    with path.open('rb') as stream:
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(max(0, size - 4096))
        tail = stream.read()
    if suffix == '.jpg' and not tail.rstrip(b'\x00\t\n\r ').endswith(b'\xff\xd9'):
        raise ValueError('JPEG оборван: отсутствует конец изображения')
    if suffix == '.pdf':
        if not tail.rstrip(b'\x00\t\n\f\r ').endswith(b'%%EOF'):
            raise ValueError('PDF оборван: отсутствует конец документа')
    else:
        with Image.open(path) as image:
            image.verify()


def ghostscript(device, output, inputs, *options, timeout):
    command = (
        ['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dPDFSTOPONERROR',
         '-dNumRenderingThreads=1', '-dMaxBitmap=16777216', '-dBufferSpace=8388608',
         '-sDEVICE=' + device, '-sOutputFile=' + str(output), *options,
         '-f', *(str(path.absolute()) for path in inputs)]
    )
    return run_ghostscript(command, timeout)


def run_ghostscript(command, timeout):
    # Keep diagnostics on disk, including errors Ghostscript writes to stdout.
    with TemporaryFile() as log:
        try:
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f'Ghostscript: превышено время ожидания ({timeout} с)') from error
        log.seek(0, 2)
        log.seek(max(0, log.tell() - 4096))
        details = log.read().decode('utf-8', errors='replace').strip()
        if result.returncode:
            raise RuntimeError(f'Ghostscript: код завершения {result.returncode}\n{details}')
        return details


def merge_pdf(paths, output):
    jpeg_pages = []
    for source in paths:
        try:
            validate_document(source)
            if source.suffix != '.pdf':
                with Image.open(source) as image:
                    if image.format == 'JPEG' and image.mode in {'L', 'RGB'} and image.getexif().get(274, 1) == 1:
                        jpeg_pages.append((source, image.size, image.mode, page_dpi(image)))
        except (OSError, ValueError, SyntaxError) as error:
            raise RuntimeError(f'{source.name}: {error}') from error
    if len(jpeg_pages) == len(paths):
        # A scan-only JPEG document needs no rasterisation or Ghostscript pass.
        # Copy each compressed image straight into the final PDF, one page at a time.
        jpeg_pages_pdf(jpeg_pages, output)
        return
    # Keep intermediates beside the output on userdata, never on the RAM-backed /tmp.
    with TemporaryDirectory(dir=output.parent) as work:
        inputs = []
        for source in paths:
            if source.suffix == '.pdf':
                inputs.append(source)
                continue
            with Image.open(source) as image:
                # eSCL normally returns JPEG. Embed its compressed bytes directly: decoding
                # and recompressing a 1200 dpi scan can exhaust a Pi 1's memory.
                if image.format == 'JPEG' and image.mode in {'L', 'RGB'} and image.getexif().get(274, 1) == 1:
                    intermediate = Path(work) / f'{len(inputs)}.pdf'
                    jpeg_pdf(source, intermediate, image.size, image.mode, page_dpi(image))
                    inputs.append(intermediate)
                    continue
                for frame in range(getattr(image, 'n_frames', 1)):
                    image.seek(frame)
                    dpi = page_dpi(image)
                    intermediate = Path(work) / f'{len(inputs)}.pdf'
                    orientation = image.getexif().get(274)
                    # Keep the original frame untouched for the next seek in multi-page images.
                    if orientation in (2, 3, 4, 5, 6, 7, 8):
                        with ImageOps.exif_transpose(image) as page:
                            save_page(page, intermediate, dpi[::-1] if orientation >= 5 else dpi)
                    else:
                        save_page(image, intermediate, dpi)
                    inputs.append(intermediate)
        if len(inputs) == 1 and inputs[0].parent == Path(work):
            inputs[0].replace(output)
        else:
            ghostscript('pdfwrite', output, inputs, '-dAutoRotatePages=/None',
                        '-dPassThroughJPEGImages=true', timeout=600)


def page_dpi(image):
    dpi = image.info.get('dpi')
    if not isinstance(dpi, (tuple, list)) or len(dpi) != 2:
        return (300, 300)
    if not all(isinstance(value, (int, float)) and 10 <= value <= 9600 for value in dpi):
        return (300, 300)
    return dpi


def jpeg_pdf(source, output, size, mode, dpi):
    jpeg_pages_pdf([(source, size, mode, dpi)], output)


def jpeg_pages_pdf(pages, output):
    """Write compressed JPEG pages with bounded memory and no image re-encoding."""
    offsets = [0]
    with output.open('wb') as stream:
        stream.write(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')

        def obj(number, data):
            offsets.append(stream.tell())
            stream.write(f'{number} 0 obj\n'.encode('ascii') + data + b'\nendobj\n')

        obj(1, b'<< /Type /Catalog /Pages 2 0 R >>')
        kids = ' '.join(f'{3 + index * 3} 0 R' for index in range(len(pages)))
        obj(2, f'<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>'.encode('ascii'))
        for index, (source, size, mode, dpi) in enumerate(pages):
            page_id = 3 + index * 3
            width, height = (pixels * 72 / resolution for pixels, resolution in zip(size, dpi))
            content = f'q {width:.6f} 0 0 {height:.6f} 0 0 cm /Scan Do Q\n'.encode('ascii')
            obj(page_id, (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.6f} {height:.6f}] '
                          f'/Resources << /XObject << /Scan {page_id + 1} 0 R >> >> /Contents {page_id + 2} 0 R >>').encode('ascii'))
            offsets.append(stream.tell())
            colorspace = 'DeviceGray' if mode == 'L' else 'DeviceRGB'
            with source.open('rb') as jpeg:
                length = source.stat().st_size
                stream.write((f'{page_id + 1} 0 obj\n<< /Type /XObject /Subtype /Image /Width {size[0]} '
                              f'/Height {size[1]} /ColorSpace /{colorspace} /BitsPerComponent 8 '
                              f'/Filter /DCTDecode /Length {length} >>\nstream\n').encode('ascii'))
                shutil.copyfileobj(jpeg, stream, length=65536)
            stream.write(b'\nendstream\nendobj\n')
            obj(page_id + 2, f'<< /Length {len(content)} >>\nstream\n'.encode('ascii') + content + b'endstream')
        xref = stream.tell()
        count = len(offsets)
        stream.write(f'xref\n0 {count}\n0000000000 65535 f \n'.encode('ascii'))
        for offset in offsets[1:]:
            stream.write(f'{offset:010d} 00000 n \n'.encode('ascii'))
        stream.write(f'trailer\n<< /Size {count} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode('ascii'))


def document_pages(path):
    if path.suffix == '.pdf':
        result = run_ghostscript(
            ['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dNODISPLAY',
             '--permit-file-read=' + str(path.absolute()), '-sDocumentFile=' + str(path.absolute()),
             '-c', 'DocumentFile (r) file runpdfbegin pdfpagecount = quit'], 30)
        return int(result.splitlines()[-1])
    with Image.open(path) as image:
        return getattr(image, 'n_frames', 1)


def document_page(path, page):
    if page < 1:
        raise ValueError('Неверный номер страницы')
    if path.suffix == '.pdf':
        # Fit by resolution rather than PDFFitPage: that option rotates landscape
        # pages to match the output device, making document text appear sideways.
        result = run_ghostscript(
            ['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dNODISPLAY',
             '--permit-file-read=' + str(path.absolute()), '-sDocumentFile=' + str(path.absolute()),
             '-c', 'DocumentFile (r) file runpdfbegin '
             f'pdfpagecount {page} lt {{ (PAGE_NOT_FOUND) = }} {{ '
             f'{page} pdfgetpage /Page exch def Page /MediaBox get /Box exch def '
             'Box 2 get Box 0 get sub = Box 3 get Box 1 get sub = '
             'Page /Rotate known { Page /Rotate get } { 0 } ifelse = '
             'Page /UserUnit known { Page /UserUnit get } { 1 } ifelse = } ifelse quit'], 30)
        if result.endswith('PAGE_NOT_FOUND'):
            raise ValueError('Страница не найдена')
        width, height, rotation, unit = map(float, result.splitlines()[-4:])
        if not all(math.isfinite(value) for value in (width, height, rotation, unit)) or min(width, height, unit) <= 0:
            raise ValueError('Неверный размер страницы PDF')
        if rotation % 180:
            width, height = height, width
        resolution = min(120, 1400 * 72 / (width * unit), 1800 * 72 / (height * unit))
        with TemporaryDirectory() as work:
            output = Path(work) / 'page.png'
            ghostscript('png16m', output, [path], f'-dFirstPage={page}', f'-dLastPage={page}',
                        f'-r{resolution:.8f}', timeout=60)
            if not output.exists():
                raise ValueError('Страница не найдена')
            return io.BytesIO(output.read_bytes()), 'image/png'
    with Image.open(path) as image:
        if page > getattr(image, 'n_frames', 1):
            raise ValueError('Страница не найдена')
        image.seek(page - 1)
        if image.format == 'JPEG':
            image.draft('RGB', (1400, 1800))
        image.thumbnail((1400, 1800))
        with ImageOps.exif_transpose(image) as oriented, oriented.convert('RGB') as preview:
            output = io.BytesIO()
            preview.save(output, 'JPEG', quality=90)
    output.seek(0)
    return output, 'image/jpeg'


def save_page(image, output, dpi):
    if image.mode in {'1', 'L', 'RGB', 'CMYK'}:
        image.save(output, 'PDF', dpi=dpi, quality=95)
    else:
        with image.convert('RGB') as page:
            page.save(output, 'PDF', dpi=dpi, quality=95)
