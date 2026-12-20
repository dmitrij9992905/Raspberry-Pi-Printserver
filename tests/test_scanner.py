import http.server
import io
import threading
import xml.etree.ElementTree as ET
from contextlib import contextmanager
import pytest
from scanner import Scanner, parse_capabilities, settings, valid_resolution
from PIL import Image

_jpeg = io.BytesIO()
Image.new('RGB', (32, 32), 'white').save(_jpeg, 'JPEG')
JPEG = _jpeg.getvalue()

CAPS = b'''<scan:ScannerCapabilities xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
<pwg:MakeAndModel>HP LaserJet M28-M31</pwg:MakeAndModel><scan:Platen><scan:PlatenInputCaps>
<scan:MaxWidth>2550</scan:MaxWidth><scan:MaxHeight>3508</scan:MaxHeight><scan:SettingProfiles><scan:SettingProfile>
<scan:ColorModes><scan:ColorMode>RGB24</scan:ColorMode><scan:ColorMode>Grayscale8</scan:ColorMode></scan:ColorModes>
<scan:DocumentFormats><pwg:DocumentFormat>image/jpeg</pwg:DocumentFormat></scan:DocumentFormats><scan:SupportedResolutions><scan:DiscreteResolutions>
<scan:DiscreteResolution><scan:XResolution>75</scan:XResolution><scan:YResolution>75</scan:YResolution></scan:DiscreteResolution>
<scan:DiscreteResolution><scan:XResolution>300</scan:XResolution><scan:YResolution>300</scan:YResolution></scan:DiscreteResolution>
<scan:DiscreteResolution><scan:XResolution>1200</scan:XResolution><scan:YResolution>1200</scan:YResolution></scan:DiscreteResolution>
</scan:DiscreteResolutions></scan:SupportedResolutions></scan:SettingProfile></scan:SettingProfiles>
</scan:PlatenInputCaps></scan:Platen></scan:ScannerCapabilities>'''


def test_caps_preserve_high_resolution_and_validate():
    p = parse_capabilities(CAPS)['profiles'][0]
    assert [1200,1200] in p['resolutions']
    assert valid_resolution(p, 1200,1200)
    assert not valid_resolution(p, 600,600)
    xml = ET.fromstring(settings(p,1200,1200,'RGB24','image/jpeg'))
    assert xml.find('.//{*}XResolution').text == '1200'
    assert xml.find('.//{*}ContentRegionUnits').text.endswith('ThreeHundredthsOfInches')
    with pytest.raises(ValueError):
        settings(p,600,600,'RGB24','image/jpeg')


def test_ranges_support_independent_axes():
    xml = CAPS.decode()
    start, end = xml.index('<scan:DiscreteResolutions>'), xml.index('</scan:DiscreteResolutions>')+len('</scan:DiscreteResolutions>')
    xml = xml[:start]+'''<scan:ResolutionRange><scan:XResolution><scan:Min>75</scan:Min><scan:Max>1200</scan:Max><scan:Step>75</scan:Step></scan:XResolution><scan:YResolution><scan:Min>150</scan:Min><scan:Max>2400</scan:Max><scan:Step>150</scan:Step></scan:YResolution></scan:ResolutionRange>'''+xml[end:]
    p = parse_capabilities(xml)['profiles'][0]
    assert valid_resolution(p,1200,2400)
    assert not valid_resolution(p,1201,2400)


@contextmanager
def device(fail=False, document=JPEG, cap_fail_once=False, short_response=False):
    class Handler(http.server.BaseHTTPRequestHandler):
        active = None
        deleted = 0
        counter = 0
        cap_attempts = 0
        def log_message(self, *_): pass
        def respond(self, code, body=b'', headers=None):
            self.send_response(code)
            truncated = short_response and self.path.endswith('/NextDocument')
            self.send_header('Content-Length', str(len(body) + (100 if truncated else 0)))
            if truncated:
                self.send_header('Connection', 'close')
                self.close_connection = True
            for k,v in (headers or {}).items(): self.send_header(k,v)
            self.end_headers(); self.wfile.write(body)
        def canonical_host(self):
            if self.headers.get('Host') == f'localhost:{self.server.server_port}':
                return True
            self.respond(302, headers={'Location': f'http://localhost:{self.server.server_port}{self.path}'})
            return False
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            if not self.canonical_host(): return
            if Handler.active:
                return self.respond(409)
            Handler.counter += 1
            Handler.active = '/eSCL/ScanJobs/' + str(Handler.counter)
            self.respond(201, headers={'Location': Handler.active})
        def do_GET(self):
            if not self.canonical_host(): return
            if self.path == '/eSCL/ScannerCapabilities':
                Handler.cap_attempts += 1
                if cap_fail_once and Handler.cap_attempts == 1:
                    return self.respond(503)
            self.respond(500 if fail else 200, CAPS if self.path == '/eSCL/ScannerCapabilities' else document)
        def do_DELETE(self):
            if not self.canonical_host(): return
            assert self.path == Handler.active
            Handler.active = None; Handler.deleted += 1
            self.respond(204)
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
    worker = threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    try:
        yield Scanner(port=server.server_port,timeout=2), Handler
    finally:
        server.shutdown();server.server_close();worker.join()


def test_capabilities_use_ipp_usb_canonical_host():
    with device() as (scanner, _):
        assert scanner.capabilities()['model'] == 'HP LaserJet M28-M31'


def test_temporary_metadata_failure_is_retried_without_creating_a_scan():
    with device(cap_fail_once=True) as (scanner, handler):
        assert scanner.capabilities()['model'] == 'HP LaserJet M28-M31'
        assert handler.cap_attempts == 2 and handler.counter == 0


def test_three_consecutive_scans_release_device_jobs(tmp_path):
    with device() as (scanner, handler):
        for number in range(3):
            destination=tmp_path/f'{number}.jpg'
            scanner.scan(b'<settings/>',destination,max_bytes=1000)
            assert destination.read_bytes()==JPEG
            assert handler.active is None
        assert handler.deleted == 3


def test_failed_scan_also_closes_job(tmp_path):
    with device(fail=True) as (scanner, handler):
        with pytest.raises(RuntimeError): scanner.scan(b'<settings/>',tmp_path/'bad.jpg')
        assert handler.deleted == 1 and handler.active is None
        assert list(tmp_path.iterdir()) == []


def test_no_partial_file_when_disk_limit_exceeded(tmp_path):
    with device() as (scanner, handler):
        with pytest.raises(RuntimeError): scanner.scan(b'<settings/>',tmp_path/'large.jpg',max_bytes=1)
        assert not list(tmp_path.iterdir()) and handler.deleted == 1


def test_xml_response_cannot_be_published_as_a_completed_scan(tmp_path):
    with device(document=b'<ScannerCapabilities/>') as (scanner, handler):
        with pytest.raises(RuntimeError, match='другого формата'):
            scanner.scan(b'<settings/>',tmp_path/'bad.jpg')
        assert not list(tmp_path.iterdir()) and handler.deleted == 1


def test_rejects_scanner_job_path_injection():
    scanner=Scanner()
    for path in ['/admin', '/eSCL/ScanJobs/../admin', 'file:///eSCL/ScanJobs/1', '/eSCL/ScanJobs/1?x=1']:
        with pytest.raises(ValueError): scanner.job_path(path)


def test_short_http_response_is_not_published_even_if_jpeg_is_complete(tmp_path):
    with device(short_response=True) as (scanner, handler):
        with pytest.raises(RuntimeError, match='Передача скана оборвана'):
            scanner.scan(b'<settings/>', tmp_path / 'short.jpg')
        assert not list(tmp_path.iterdir()) and handler.deleted == 1


@pytest.mark.parametrize('document', [JPEG[:-2], b'\xff\xd8\xffinvalid\xff\xd9'])
def test_incomplete_or_invalid_jpeg_is_not_published(tmp_path, document):
    with device(document=document) as (scanner, handler):
        with pytest.raises(RuntimeError, match='Скан повреждён'):
            scanner.scan(b'<settings/>', tmp_path / 'broken.jpg')
        assert not list(tmp_path.iterdir()) and handler.deleted == 1
