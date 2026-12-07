"""Render scan previews and assemble documents on the print server."""
import io
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

THUMBNAIL_SIZE = (240, 240)


def ghostscript(device, output, inputs, *options, timeout):
    subprocess.run(
        ['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dPDFSTOPONERROR',
         '-dNumRenderingThreads=1', '-dMaxBitmap=16777216', '-dBufferSpace=8388608',
         '-sDEVICE=' + device, '-sOutputFile=' + str(output), *options,
         '-f', *(str(path.absolute()) for path in inputs)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=timeout,
    )


def thumbnail(path):
    if path.suffix == '.pdf':
        with TemporaryDirectory() as work:
            output = Path(work) / 'preview.png'
            ghostscript('png16m', output, [path], '-dFirstPage=1', '-dLastPage=1',
                        '-dFIXEDMEDIA', '-dPDFFitPage', '-g240x240', '-r72', timeout=20)
            return io.BytesIO(output.read_bytes()), 'image/png'

    with Image.open(path) as image:
        if image.format == 'JPEG':
            image.draft('RGB', THUMBNAIL_SIZE)
        image.thumbnail(THUMBNAIL_SIZE)
        ImageOps.exif_transpose(image, in_place=True)
        output = io.BytesIO()
        with image.convert('RGB') as preview:
            preview.save(output, 'JPEG', quality=82)
    output.seek(0)
    return output, 'image/jpeg'


def merge_pdf(paths, output):
    with TemporaryDirectory() as work:
        inputs = []
        for source in paths:
            if source.suffix == '.pdf':
                inputs.append(source)
                continue
            with Image.open(source) as image:
                for frame in range(getattr(image, 'n_frames', 1)):
                    image.seek(frame)
                    dpi = image.info.get('dpi', (0, 0))
                    if not all(10 <= value <= 9600 for value in dpi):
                        dpi = (300, 300)
                    intermediate = Path(work) / f'{len(inputs)}.pdf'
                    orientation = image.getexif().get(274)
                    # Keep the original frame untouched for the next seek in multi-page images.
                    if orientation in (2, 3, 4, 5, 6, 7, 8):
                        with ImageOps.exif_transpose(image) as page:
                            save_page(page, intermediate, dpi[::-1] if orientation >= 5 else dpi)
                    else:
                        save_page(image, intermediate, dpi)
                    inputs.append(intermediate)
        ghostscript('pdfwrite', output, inputs, '-dAutoRotatePages=/None',
                    '-dPassThroughJPEGImages=true', timeout=600)


def save_page(image, output, dpi):
    if image.mode in {'1', 'L', 'RGB', 'CMYK'}:
        image.save(output, 'PDF', dpi=dpi, quality=95)
    else:
        with image.convert('RGB') as page:
            page.save(output, 'PDF', dpi=dpi, quality=95)
