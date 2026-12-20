"""Streaming eSCL client. One completed device job per web scan, always DELETE."""
import http.client
import os
import shutil
import time
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from scan_documents import validate_document

SCAN = 'http://schemas.hp.com/imaging/escl/2011/05/03'
PWG = 'http://www.pwg.org/schemas/2010/12/sm'
ET.register_namespace('scan', SCAN)
ET.register_namespace('pwg', PWG)
FORMATS = {'image/jpeg': '.jpg', 'image/png': '.png', 'application/pdf': '.pdf', 'image/tiff': '.tif'}


def local_name(node):
    return node.tag.rsplit('}', 1)[-1]


def nodes(node, name):
    return [child for child in node.iter() if local_name(child) == name]


def value(node, name, default=None):
    matches = nodes(node, name)
    return matches[0].text if matches else default


def parse_capabilities(xml):
    root = ET.fromstring(xml)
    result = []
    # Profiles retain their own mode/format/resolution constraints.
    for tag, source in [('PlatenInputCaps', 'Platen'), ('AdfSimplexInputCaps', 'Feeder')]:
        for caps in nodes(root, tag):
            profiles = nodes(caps, 'SettingProfile') or [caps]
            for profile in profiles:
                discrete = []
                for res in nodes(profile, 'DiscreteResolution'):
                    pair = [int(value(res, 'XResolution')), int(value(res, 'YResolution'))]
                    if pair not in discrete:
                        discrete.append(pair)
                ranges = []
                for res in nodes(profile, 'ResolutionRange'):
                    axes = []
                    for axis in ['XResolutionRange', 'YResolutionRange']:
                        r = nodes(res, axis) or nodes(res, axis.replace('Range', ''))
                        if not r:
                            break
                        axes.append({k: int(value(r[0], k, '1' if k == 'Step' else '0')) for k in ['Min', 'Max', 'Step']})
                    if len(axes) == 2:
                        ranges.append(axes)
                modes = sorted({n.text for n in nodes(profile, 'ColorMode') if n.text})
                formats = sorted({n.text for name in ['DocumentFormat', 'DocumentFormatExt'] for n in nodes(profile, name) if n.text in FORMATS})
                if not formats:
                    continue
                if not discrete and not ranges:
                    continue
                result.append({'id': len(result), 'source': source, 'modes': modes, 'formats': formats,
                               'resolutions': sorted(discrete), 'ranges': ranges,
                               'format_ext': bool(nodes(profile, 'DocumentFormatExt')),
                               'width': int(value(caps, 'MaxWidth', '2550')),
                               'height': int(value(caps, 'MaxHeight', '3508'))})
    if not result:
        raise ValueError('Сканер не сообщил поддерживаемые профили eSCL')
    return {'model': value(root, 'MakeAndModel', 'USB scanner'), 'profiles': result}


def valid_resolution(profile, x, y):
    if [x, y] in profile['resolutions']:
        return True
    for axes in profile['ranges']:
        if all(r['Min'] <= v <= r['Max'] and (v - r['Min']) % max(r['Step'], 1) == 0
               for v, r in zip([x, y], axes)):
            return True
    return False


def preview_resolution(profile):
    choices = list(profile['resolutions']) + [[a[0]['Min'], a[1]['Min']] for a in profile['ranges']]
    return min(choices, key=lambda pair: (abs(max(pair) - 100), max(pair)))


def settings(profile, x, y, mode, fmt, preview=False):
    if not valid_resolution(profile, x, y) or mode not in profile['modes'] or fmt not in profile['formats']:
        raise ValueError('Неподдерживаемые параметры сканирования')
    root = ET.Element(f'{{{SCAN}}}ScanSettings')
    def element(parent, ns, name, text):
        node = ET.SubElement(parent, f'{{{ns}}}{name}')
        node.text = str(text)
        return node
    element(root, PWG, 'Version', '2.0')
    regions = ET.SubElement(root, f'{{{PWG}}}ScanRegions')
    region = ET.SubElement(regions, f'{{{PWG}}}ScanRegion')
    element(region, PWG, 'ContentRegionUnits', 'escl:ThreeHundredthsOfInches')
    element(region, PWG, 'Height', profile['height'])
    element(region, PWG, 'Width', profile['width'])
    element(region, PWG, 'XOffset', 0)
    element(region, PWG, 'YOffset', 0)
    element(root, PWG, 'InputSource', profile['source'])
    element(root, SCAN, 'ColorMode', mode)
    element(root, SCAN, 'XResolution', x)
    element(root, SCAN, 'YResolution', y)
    element(root, PWG, 'DocumentFormat', fmt)
    if profile.get('format_ext'):
        element(root, SCAN, 'DocumentFormatExt', fmt)
    # Intent is optional; preview uses a supported low-resolution normal job.
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


class Scanner:
    # ipp-usb redirects loopback requests unless their Host is localhost.
    # Use its canonical hostname for every verb, including POST and DELETE.
    def __init__(self, host='localhost', port=60000, timeout=180):
        self.host, self.port, self.timeout = host, port, timeout

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            return connection, connection.getresponse()
        except BaseException:
            connection.close()
            raise

    def capabilities(self):
        for attempt in range(3):
            try:
                return self._capabilities()
            except (OSError, http.client.HTTPException, ET.ParseError):
                if attempt == 2:
                    raise
                time.sleep(.5)

    def _capabilities(self):
        conn, response = self.request('GET', '/eSCL/ScannerCapabilities')
        try:
            if response.status in (502, 503, 504):
                raise ConnectionError(f'eSCL ScannerCapabilities: HTTP {response.status}')
            if response.status != 200:
                raise RuntimeError(f'eSCL ScannerCapabilities: HTTP {response.status}')
            return parse_capabilities(response.read(2 * 1024 * 1024))
        finally:
            conn.close()

    def job_path(self, location):
        url = urllib.parse.urlsplit(location)
        if url.scheme and url.scheme != 'http':
            raise ValueError('Invalid scanner job URL')
        # Never connect to a location supplied by the device: only keep a strict job path.
        path = url.path
        if not path.startswith('/eSCL/ScanJobs/') or '..' in path or url.query or url.fragment:
            raise ValueError('Invalid scanner job path')
        return path.rstrip('/')

    def scan(self, xml, destination, max_bytes=None):
        destination = Path(destination)
        partial = destination.with_suffix(destination.suffix + '.part')
        job = None
        max_bytes = max_bytes or max(0, shutil.disk_usage(destination.parent).free - 64 * 1024 * 1024)
        if max_bytes <= 0:
            raise RuntimeError('Недостаточно места в userdata')
        try:
            conn, response = self.request('POST', '/eSCL/ScanJobs', xml, {'Content-Type': 'text/xml'})
            try:
                if response.status != 201:
                    raise RuntimeError(f'Создание задания: HTTP {response.status}: {response.read(1024).decode(errors="replace")}')
                job = self.job_path(response.getheader('Location', ''))
                response.read()
            finally:
                conn.close()
            deadline = time.monotonic() + 600
            while True:
                conn, response = self.request('GET', job + '/NextDocument')
                try:
                    if response.status == 503 and time.monotonic() < deadline:
                        response.read(4096)
                    elif response.status == 200:
                        expected = response.length
                        total = 0
                        with partial.open('xb') as output:
                            while True:
                                data = response.read(65536)
                                if not data:
                                    break
                                if total == 0:
                                    signatures = {'.jpg':(b'\xff\xd8\xff',), '.png':(b'\x89PNG\r\n\x1a\n',),
                                                  '.pdf':(b'%PDF-',), '.tif':(b'II*\x00', b'MM\x00*')}
                                    if not data.startswith(signatures[destination.suffix]):
                                        raise RuntimeError('Сканер вернул данные другого формата вместо документа')
                                total += len(data)
                                if total > max_bytes:
                                    raise RuntimeError('Скан превышает доступное место в userdata')
                                output.write(data)
                            output.flush()
                            os.fsync(output.fileno())
                        if not total:
                            raise RuntimeError('Сканер вернул пустой документ')
                        if expected is not None and total != expected:
                            raise RuntimeError(f'Передача скана оборвана: получено {total} из {expected} байт')
                        try:
                            validate_document(partial, destination.suffix)
                        except (OSError, ValueError, SyntaxError) as error:
                            raise RuntimeError(f'Скан повреждён или передан не полностью: {error}') from error
                        partial.replace(destination)
                        return total
                    else:
                        raise RuntimeError(f'Получение изображения: HTTP {response.status}')
                finally:
                    conn.close()
                time.sleep(1)
        finally:
            # HP M28/M31 needs every job released, including failed/timed-out scans.
            if job:
                try:
                    conn, response = self.request('DELETE', job)
                    try:
                        response.read(4096)
                    finally:
                        conn.close()
                except OSError:
                    pass
            partial.unlink(missing_ok=True)
