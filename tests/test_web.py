import threading
import time
import pytest
from app import create_app
from test_scanner import CAPS
from scanner import parse_capabilities


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv('PRINTSERVER_SCANS',str(tmp_path/'scans'))
    app=create_app(tmp_path/'state');app.config['TESTING']=True
    def admin_call(operation, **fields):
        if operation == 'state': return {'root_setup_required': False}
        if operation == 'authenticate':
            if fields.get('password') != 'separate-root-password': raise RuntimeError('Неверный пароль root')
            return {'token': 'root-test-token'}
        return {}
    app.config['ADMIN_CALL'] = admin_call
    client=app.test_client()
    csrf=client.get('/api/bootstrap').json['csrf']
    response=client.post('/api/setup',json={'password':'test-password-123'},headers={'X-CSRF-Token':csrf})
    assert response.status_code==200
    return app,client,{'X-CSRF-Token':response.json['csrf']}


def test_auth_csrf_and_reset_confirmation(web):
    app,client,headers=web
    assert app.test_client().get('/api/scans').json == []
    assert client.post('/api/reset',json={'confirmation':'ERASE'}).status_code==403
    assert client.post('/api/reset',json={'confirmation':'no'},headers=headers).status_code==403
    assert client.post('/api/password',json={'password':'another-password'},headers={**headers,'Origin':'http://evil.local'}).status_code==403
    assert client.post('/api/setup',json={'password':'second-password'},headers=headers).status_code==409


def test_scan_async_and_download(web):
    app,client,headers=web
    class Fake:
        def capabilities(self): return parse_capabilities(CAPS)
        def scan(self,xml,dest): dest.write_bytes(b'jpeg-image');return 10
    app.config['SCANNER']=Fake()
    response=client.post('/api/scan',headers=headers,json={'profile':0,'mode':'RGB24','format':'image/jpeg','x':1200,'y':1200})
    assert response.status_code==202
    for _ in range(100):
        job=client.get('/api/jobs/'+response.json['id']).json
        if job['status']!='running': break
        time.sleep(.01)
    assert job['status']=='done'
    assert client.get('/api/scans/'+job['file']).data==b'jpeg-image'
    assert client.get('/api/scans').json[0]['name']==job['file']


def test_exclusive_scanner_and_update(web):
    app,client,headers=web
    response=client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    headers={'X-CSRF-Token':response.json['csrf']}
    finish=threading.Event()
    class Fake:
        def capabilities(self): return parse_capabilities(CAPS)
        def scan(self,xml,dest): finish.wait(3);dest.write_bytes(b'jpeg');return 4
    app.config['SCANNER']=Fake()
    payload={'profile':0,'mode':'RGB24','format':'image/jpeg','x':300,'y':300}
    try:
        assert client.post('/api/scan',headers=headers,json=payload).status_code==202
        assert client.post('/api/scan',headers=headers,json=payload).status_code==409
        assert client.post('/api/update',headers=headers,data=b'unsigned-update').status_code==409
    finally: finish.set()


def test_download_rejects_symlink(web,tmp_path):
    app,client,_=web
    secret=tmp_path/'secret';secret.write_text('secret')
    (app.config['SCANS']/'secret.jpg').symlink_to(secret)
    assert client.get('/api/scans/secret.jpg').status_code==404


def wait_job(client, job):
    for _ in range(200):
        result = client.get('/api/jobs/' + job['id']).json
        if result['status'] != 'running': return result
        time.sleep(.01)
    raise AssertionError('Job did not finish')


def guest(app):
    client = app.test_client()
    return client, {'X-CSRF-Token': client.get('/api/bootstrap').json['csrf']}


def test_guest_full_and_preview_scans_are_visible_only_in_their_session(web):
    app, owner, _ = web
    class Fake:
        def capabilities(self): return parse_capabilities(CAPS)
        def scan(self, xml, dest): dest.write_bytes(b'complete-scan'); return 13
    app.config['SCANNER'] = Fake()
    a, ha = guest(app); b, hb = guest(app)
    payload={'profile':0,'mode':'RGB24','format':'image/jpeg','x':300,'y':300}
    jobs = []
    for preview in [False, True]:
        response = a.post('/api/scan', headers=ha, json={**payload, 'preview': preview})
        assert response.status_code == 202
        jobs.append(wait_job(a, response.json))
    files = a.get('/api/scans').json
    assert len(files) == 2 and {f['preview'] for f in files} == {True, False}
    assert all(a.get('/api/scans/' + f['name']).data == b'complete-scan' for f in files)
    assert b.get('/api/scans').json == []
    assert b.get('/api/jobs/' + jobs[0]['id']).status_code == 404
    for file in files:
        assert b.get('/api/scans/' + file['name']).status_code == 404
        assert b.delete('/api/scans/' + file['name'], headers=hb).status_code == 404
    assert len(owner.get('/api/scans').json) == 2
    assert a.post('/api/logout', headers=ha, json={}).status_code == 200
    assert a.get('/api/scans').json == []
    assert a.get('/api/scans/' + files[0]['name']).status_code == 404


def test_guest_printing_needs_no_login_but_system_actions_need_root(web):
    app, user, headers = web
    class FakePrinter:
        def print_pdf(self, path, title, **options):
            assert path.read_bytes() == b'%PDF-test-document'
            assert options == {'copies':2, 'quality':5, 'color_mode':'monochrome', 'sides':'one-sided'}
            return {'accepted': True, 'printer_job_id': 7}
    app.config['PRINTER'] = FakePrinter()
    client, csrf = guest(app)
    response = client.post('/api/print?copies=2&quality=5&color=monochrome&sides=one-sided', data=b'%PDF-test-document', headers={**csrf, 'Content-Type':'application/pdf'})
    assert response.status_code == 202
    assert wait_job(client, response.json)['accepted']
    assert not list(app.config['STATE'].glob('print-*'))
    for endpoint in ['reboot', 'reset', 'update', 'root/password', 'ipp']:
        assert client.post('/api/' + endpoint, json={}, headers=csrf).status_code == 403
        assert user.post('/api/' + endpoint, json={}, headers=headers).status_code == 403


def test_user_and_root_password_changes_are_independent(web):
    app, client, headers = web
    calls = []
    original = app.config['ADMIN_CALL']
    def recorded(operation, **fields):
        calls.append((operation, fields))
        return original(operation, **fields)
    app.config['ADMIN_CALL'] = recorded
    assert client.post('/api/password',json={'password':'ordinary-new-password'},headers=headers).status_code == 200
    assert calls[-1][0] == 'user_password'
    assert client.post('/api/admin/login',json={'password':'ordinary-new-password'},headers=headers).status_code == 400
    result = client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    assert result.status_code == 200
    headers = {'X-CSRF-Token': result.json['csrf']}
    assert client.post('/api/root/password',json={'password':'another-root-password'},headers=headers).status_code == 200
    assert calls[-1] == ('root_password', {'password':'another-root-password', 'token':'root-test-token'})
    again, csrf = guest(app)
    assert again.post('/api/login',json={'password':'ordinary-new-password'},headers=csrf).status_code == 200


def test_legacy_full_scans_are_available_to_user_but_not_to_guests(web):
    app, client, _ = web
    (app.config['SCANS']/'old-full-scan.pdf').write_bytes(b'%PDF-test')
    assert client.get('/api/scans').json[0]['preview'] is False
    anon, _ = guest(app)
    assert anon.get('/api/scans').json == []
    assert anon.get('/api/scans/old-full-scan.pdf').status_code == 404


def test_user_password_accepts_six_characters_but_root_requires_twelve(web):
    app, client, headers = web
    assert client.post('/api/password',json={'password':'abc123'},headers=headers).status_code == 200
    assert client.post('/api/password',json={'password':'abc12'},headers=headers).status_code == 400
    result = client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    headers = {'X-CSRF-Token':result.json['csrf']}
    assert client.post('/api/root/password',json={'password':'abc123'},headers=headers).status_code == 400


def test_guest_is_persistent_and_admin_can_end_its_access(web):
    app, admin, headers = web
    old=app.config['ADMIN_CALL']
    def call(op, **fields):
        if op=='set_policy': return {'guest_ttl_seconds':fields['guest_ttl_seconds']}
        return old(op, **fields)
    app.config['ADMIN_CALL']=call
    a, ha=guest(app)
    first=a.get('/api/bootstrap').json['guest_session']
    assert a.get('/api/bootstrap').json['guest_session']==first
    response=admin.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    headers={'X-CSRF-Token':response.json['csrf']}
    assert admin.post('/api/admin/settings',json={'guest_ttl_seconds':0},headers=headers).status_code==200
    assert admin.get('/api/admin/guests').json['guest_ttl_seconds']==0
    assert a.post('/api/admin/settings',json={'guest_ttl_seconds':0},headers=ha).status_code==403
    assert admin.post('/api/admin/guests/'+first+'/end',json={},headers=headers).status_code==200
    assert a.get('/api/bootstrap').json['guest_session']!=first


def test_admin_explorer_requires_root_and_includes_legacy_files(web):
    app,client,headers=web
    (app.config['SCANS']/'old-full-scan.pdf').write_bytes(b'%PDF-test')
    (app.config['SCANS']/'link.pdf').symlink_to('/etc/passwd')
    assert client.get('/api/admin/scans').status_code==403
    anon,_=guest(app)
    assert anon.get('/api/admin/scans/old-full-scan.pdf').status_code==403
    result=client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    headers={'X-CSRF-Token':result.json['csrf']}
    data=client.get('/api/admin/scans').json
    assert data['count']==1 and data['files'][0]['type']=='PDF'
    assert client.get('/api/admin/scans/old-full-scan.pdf').data==b'%PDF-test'
    assert client.get('/api/admin/scans/link.pdf').status_code==404
    assert client.post('/api/admin/logout',json={},headers=headers).status_code==200
    assert client.get('/api/admin/scans').status_code==403


def test_upload_reservation_progress_and_background_start(web):
    app,client,headers=web;old=app.config['ADMIN_CALL'];ticket={'id':'a'*32,'receipt':'r'*43,'size':6};progress=[];started=[]
    def call(op,**fields):
        if op=='update_prepare':return ticket
        if op=='update_status':
            if fields.get('receipt')!=ticket['receipt']:raise RuntimeError('invalid receipt')
            return {'phase':'uploading','size':6}
        if op=='update_progress':progress.append(fields['received']);return {}
        if op=='update_start':
            started.append((app.config['STATE']/'update.raucb').read_bytes());return {'started':True}
        return old(op,**fields)
    app.config['ADMIN_CALL']=call
    assert client.post('/api/admin/update/prepare',json={'size':6},headers=headers).status_code==403
    result=client.post('/api/admin/login',json={'password':'separate-root-password'},headers=headers)
    headers={'X-CSRF-Token':result.json['csrf']}
    assert client.post('/api/admin/update/prepare',json={'size':6},headers=headers).json==ticket
    tracking={'X-Update-Id':ticket['id'],'X-Update-Token':ticket['receipt']}
    response=client.post('/api/update',data=b'bundle',headers={**headers,**tracking,'Content-Type':'application/octet-stream'})
    assert response.status_code==202 and started==[b'bundle'] and progress==[6]
    anon,_=guest(app)
    assert anon.get('/api/update/status').status_code==403
    assert anon.get('/api/update/status',headers=tracking).status_code==200
    assert anon.get('/api/update/status',headers={**tracking,'X-Update-Token':'wrong-receipt-'+'r'*32}).status_code!=200
