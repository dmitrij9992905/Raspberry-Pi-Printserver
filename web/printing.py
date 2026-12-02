"""IPP requests over the local USB bridge; document bytes are streamed."""
import http.client
import struct
import subprocess
import time
from pathlib import Path


def attribute(tag, name, value):
    name = name.encode()
    value = value.encode() if isinstance(value, str) else value
    return bytes([tag]) + struct.pack('!H', len(name)) + name + struct.pack('!H', len(value)) + value


def request_body(operation, extra=b''):
    return (struct.pack('!BBHI', 1, 1, operation, 1) + b'\x01'
            + attribute(0x47, 'attributes-charset', 'utf-8')
            + attribute(0x48, 'attributes-natural-language', 'en')
            + attribute(0x45, 'printer-uri', 'ipp://localhost:60000/ipp/print')
            + extra + b'\x03')


def decode(data):
    if len(data) < 9:
        raise RuntimeError('МФУ вернул неполный ответ IPP')
    status = struct.unpack_from('!H', data, 2)[0]
    attrs, pos, name = {}, 8, ''
    while pos < len(data):
        tag = data[pos]; pos += 1
        if tag == 3:
            break
        if tag <= 15:
            name = ''; continue
        if pos + 2 > len(data):
            raise RuntimeError('Повреждён ответ IPP')
        n = struct.unpack_from('!H', data, pos)[0]; pos += 2
        if pos + n + 2 > len(data):
            raise RuntimeError('Повреждён ответ IPP')
        if n:
            name = data[pos:pos+n].decode(errors='replace')
        pos += n
        n = struct.unpack_from('!H', data, pos)[0]; pos += 2
        if pos + n > len(data):
            raise RuntimeError('Повреждён ответ IPP')
        value = data[pos:pos+n]; pos += n
        if tag in (0x21, 0x23) and n == 4:
            value = struct.unpack('!i', value)[0]
        elif tag == 0x22 and n == 1:
            value = bool(value[0])
        elif tag == 0x32 and n == 9:
            value = struct.unpack('!iiB', value)
        elif tag == 0x33 and n == 8:
            value = struct.unpack('!ii', value)
        else:
            value = value.decode(errors='replace')
        if name:
            attrs.setdefault(name, []).append(value)
    if status >= 0x0400:
        reason = ', '.join(map(str, attrs.get('status-message', [])))
        raise RuntimeError(f'IPP 0x{status:04x}: {reason}')
    return attrs


class Printer:
    def __init__(self, host='localhost', port=60000, timeout=180):
        self.host, self.port, self.timeout = host, port, timeout

    def send(self, body, document=None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            size = Path(document).stat().st_size if document else 0
            conn.putrequest('POST', '/ipp/print')
            conn.putheader('Content-Type', 'application/ipp')
            conn.putheader('Content-Length', str(len(body) + size))
            conn.endheaders(body)
            if document:
                with open(document, 'rb') as stream:
                    while chunk := stream.read(65536):
                        conn.send(chunk)
            response = conn.getresponse()
            if response.status in (502, 503, 504):
                raise ConnectionError(f'Печать: HTTP {response.status}')
            if response.status != 200:
                raise RuntimeError(f'Печать: HTTP {response.status}')
            return decode(response.read(2 * 1024**2))
        finally:
            conn.close()

    def capabilities(self):
        keys = ['printer-make-and-model', 'document-format-supported', 'printer-state',
                'printer-state-reasons', 'printer-is-accepting-jobs', 'printer-uri-supported',
                'uri-authentication-supported', 'operations-supported']
        keys += ['color-supported', 'pclm-source-resolution-supported',
                 'pclm-strip-height-preferred', 'pclm-strip-height-supported',
                 'pclm-compression-method-preferred', 'urf-supported',
                 'copies-supported', 'copies-default', 'print-quality-supported', 'print-quality-default',
                 'print-color-mode-supported', 'print-color-mode-default', 'sides-supported', 'sides-default']
        extra = b''.join(attribute(0x44, 'requested-attributes' if i == 0 else '', key)
                         for i, key in enumerate(keys))
        for attempt in range(3):
            try:
                return self.send(request_body(0x000B, extra))
            except (OSError, http.client.HTTPException):
                if attempt == 2:
                    raise
                time.sleep(.5)

    @staticmethod
    def options(caps):
        copies = caps.get('copies-supported', [(1, 1)])[0]
        return {'copies_min':max(1, copies[0]), 'copies_max':min(999, copies[1]),
                'qualities':caps.get('print-quality-supported', []),
                'quality_default':caps.get('print-quality-default', [None])[0],
                'color_modes':caps.get('print-color-mode-supported', []),
                'color_default':caps.get('print-color-mode-default', [''])[0],
                'sides':caps.get('sides-supported', []),
                'sides_default':caps.get('sides-default', [''])[0]}

    def print_file(self, path, mime, name, resolution=None, monochrome=False,
                   copies=1, quality=None, color_mode=None, sides=None):
        extra = (attribute(0x42, 'requesting-user-name', 'printserver')
                 + attribute(0x42, 'job-name', name[:128])
                 + attribute(0x49, 'document-format', mime))
        job = b''
        if resolution or monochrome:
            if resolution:
                job += attribute(0x32, 'printer-resolution', struct.pack('!iiB', *resolution, 3))
        if color_mode or monochrome:
            job += attribute(0x44, 'print-color-mode', color_mode or 'monochrome')
        if copies != 1:
            job += attribute(0x21, 'copies', struct.pack('!i', copies))
        if quality is not None:
            job += attribute(0x23, 'print-quality', struct.pack('!i', quality))
        if sides:
            job += attribute(0x44, 'sides', sides)
        if job:
            extra += b'\x02' + job
        attrs = self.send(request_body(0x0002, extra), path)
        return {'printer_job_id': attrs.get('job-id', [None])[0], 'accepted': True}

    def print_pdf(self, path, name, copies=1, quality=None, color_mode=None, sides=None):
        caps = self.capabilities()
        choices = self.options(caps)
        if type(copies) is not int or not choices['copies_min'] <= copies <= choices['copies_max']:
            raise ValueError(f"Количество копий: {choices['copies_min']}–{choices['copies_max']}")
        for value, key in [(quality, 'qualities'), (color_mode, 'color_modes'), (sides, 'sides')]:
            if value is not None and value not in choices[key]:
                raise ValueError('Выбранный режим печати не поддерживается МФУ')
        job_options = dict(copies=copies, quality=quality, color_mode=color_mode, sides=sides)
        formats = caps.get('document-format-supported', [])
        if 'application/pdf' in formats:
            return self.print_file(path, 'application/pdf', name, **job_options)
        monochrome = color_mode in ('monochrome', 'auto-monochrome') or not caps.get('color-supported', [False])[0]
        urf = caps.get('urf-supported', [])
        if 'image/urf' in formats and (('W8' in urf and monochrome) or ('SRGB24' in urf and not monochrome)):
            rates = [int(n) for token in urf if token.startswith('RS')
                     for n in token[2:].split('-') if n.isdecimal() and 72 <= int(n) <= 2400]
            dpi = min(rates, default=300)
            resolution = (dpi, dpi)
            device = 'urfgray' if monochrome else 'urfrgb'
            mime, suffix, render_options = 'image/urf', '.urf', []
        elif 'application/PCLm' in formats:
            resolutions = [(x, y) for x, y, unit in caps.get('pclm-source-resolution-supported', [])
                           if unit == 3 and 72 <= x <= 2400 and 72 <= y <= 2400]
            resolution = min(resolutions, key=lambda r: r[0] * r[1]) if resolutions else (600, 600)
            heights = [h for h in caps.get('pclm-strip-height-supported', [16]) if type(h) is int and 1 <= h <= 4096]
            preferred = caps.get('pclm-strip-height-preferred', [16])[0]
            height = preferred if preferred in heights else min(heights, default=16)
            compression = {'flate':'Flate', 'jpeg':'JPEG', 'rle':'RLE'}.get(
                str(caps.get('pclm-compression-method-preferred', ['flate'])[0]).lower(), 'Flate')
            device = 'pclm8' if monochrome else 'pclm'
            mime, suffix = 'application/PCLm', '.pclm'
            render_options = ['-dStripHeight=' + str(height), '-sCompression=' + compression]
        else:
            raise RuntimeError('МФУ не поддерживает PDF, подходящий URF или PCLm')
        converted = Path(str(path) + suffix)
        try:
            subprocess.run(['gs', '-q', '-dSAFER', '-dBATCH', '-dNOPAUSE',
                            '-sDEVICE=' + device, f'-r{resolution[0]}x{resolution[1]}',
                            *render_options, '-dNumRenderingThreads=1',
                            '-dMaxBitmap=16777216', '-dBufferSpace=8388608',
                            '-sOutputFile=' + str(converted), str(path)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=600)
            return self.print_file(converted, mime, name,
                                   resolution=resolution, monochrome=monochrome, **job_options)
        finally:
            converted.unlink(missing_ok=True)
