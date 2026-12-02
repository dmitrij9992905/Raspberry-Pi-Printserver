import struct
import pytest
from printing import Printer, attribute, decode, request_body


def test_ipp_error_response_is_not_reported_as_success():
    data = struct.pack('!BBHI',1,1,0x040B,1) + b'\x01' + attribute(0x41,'status-message','format not supported') + b'\x03'
    with pytest.raises(RuntimeError, match='format not supported'):
        decode(data)


def test_temporary_printer_metadata_failure_does_not_repeat_a_print_job(monkeypatch):
    printer=Printer();operations=[]
    def send(body,document=None):
        operations.append(struct.unpack_from('!H',body,2)[0])
        assert document is None
        if len(operations)==1:raise ConnectionError('USB reconnect')
        return {'printer-is-accepting-jobs':[True]}
    monkeypatch.setattr(printer,'send',send)
    assert printer.capabilities()['printer-is-accepting-jobs']==[True]
    assert operations==[11,11]


def test_pdf_is_converted_to_advertised_pclm_without_running_as_root(tmp_path, monkeypatch):
    source=tmp_path/'input.pdf';source.write_bytes(b'%PDF-input')
    printer=Printer(); calls=[]
    monkeypatch.setattr(printer,'capabilities',lambda:{'document-format-supported':['application/PCLm'],
        'color-supported':[False], 'pclm-source-resolution-supported':[(600,600,3)],
        'pclm-strip-height-supported':[16,32,64,128], 'pclm-strip-height-preferred':[64]})
    def run(args, **kwargs):
        assert '-dSAFER' in args and '-sDEVICE=pclm8' in args
        assert '-r600x600' in args and '-dStripHeight=64' in args and '-sCompression=Flate' in args
        next(tmp_path.glob('input.pdf')).with_name('input.pdf.pclm').write_bytes(b'%PDF-PCLm')
    def send(path,mime,name,**kwargs):
        assert kwargs == {'resolution':(600,600),'monochrome':True, 'copies':1,
                          'quality':None, 'color_mode':None, 'sides':None}
        calls.append((path.read_bytes(),mime,name))
        return {'accepted':True}
    monkeypatch.setattr('printing.subprocess.run',run)
    monkeypatch.setattr(printer,'print_file',send)
    assert printer.print_pdf(source,'test.pdf')['accepted']
    assert calls == [(b'%PDF-PCLm','application/PCLm','test.pdf')]
    assert not list(tmp_path.glob('*.pclm'))


def test_ipp_request_uses_canonical_local_printer_uri():
    body=request_body(0x000B)
    assert b'ipp://localhost:60000/ipp/print' in body
    assert body.endswith(b'\x03')


def test_ipp_resolution_is_decoded_without_losing_binary_values():
    data = struct.pack('!BBHI',1,1,0,1) + b'\x04' + attribute(
        0x32,'pclm-source-resolution-supported',struct.pack('!iiB',600,600,3)) + b'\x03'
    assert decode(data)['pclm-source-resolution-supported'] == [(600,600,3)]


def test_urf_is_selected_at_printer_resolution_and_intermediate_file_is_removed(tmp_path, monkeypatch):
    source=tmp_path/'input.pdf';source.write_bytes(b'%PDF-input');printer=Printer()
    monkeypatch.setattr(printer,'capabilities',lambda:{'document-format-supported':['application/PCLm','image/urf'],
        'color-supported':[False], 'urf-supported':['W8','RS300'], 'copies-supported':[(1,99)]})
    def run(args,**kwargs):
        assert '-sDEVICE=urfgray' in args and '-r300x300' in args
        source.with_name('input.pdf.urf').write_bytes(b'UNIRAST-test')
    def send(path,mime,name,**kwargs):
        assert path.read_bytes()==b'UNIRAST-test' and mime=='image/urf'
        assert kwargs['copies']==2 and kwargs['resolution']==(300,300)
        return {'accepted':True}
    monkeypatch.setattr('printing.subprocess.run',run);monkeypatch.setattr(printer,'print_file',send)
    assert printer.print_pdf(source,'test',copies=2)['accepted']
    assert not list(tmp_path.glob('*.urf'))


def test_print_options_are_encoded_in_job_attributes(tmp_path,monkeypatch):
    printer=Printer();packets=[]
    def send(body,document):
        packets.append(decode(body));return {'job-id':[8]}
    monkeypatch.setattr(printer,'send',send)
    printer.print_file(tmp_path/'input.pdf','application/pdf','test',copies=2,quality=5,color_mode='color',sides='two-sided-long-edge')
    assert packets[0]['copies']==[2] and packets[0]['print-quality']==[5]
    assert packets[0]['print-color-mode']==['color'] and packets[0]['sides']==['two-sided-long-edge']


@pytest.mark.parametrize('options',[{'copies':3},{'quality':5},{'color_mode':'color'},{'sides':'two-sided-long-edge'}])
def test_modes_not_advertised_by_printer_are_rejected(monkeypatch,tmp_path,options):
    printer=Printer()
    monkeypatch.setattr(printer,'capabilities',lambda:{'document-format-supported':['application/pdf'],
        'copies-supported':[(1,2)], 'print-quality-supported':[4], 'print-color-mode-supported':['monochrome'], 'sides-supported':['one-sided']})
    with pytest.raises(ValueError):printer.print_pdf(tmp_path/'input.pdf','test',**options)
