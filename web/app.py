"""Single-worker web application, with streamed scans and signed RAUC uploads."""
import fcntl
import json
import logging
import os
import secrets
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit, unquote

from flask import Flask, abort, jsonify, request, send_file, session, render_template, redirect
from werkzeug.security import check_password_hash, generate_password_hash
from scan_documents import merge_pdf
from scanner import Scanner, FORMATS, preview_resolution, settings
from printing import Printer
from admin_client import admin_call
from guests import GuestStore
from updates import boot_id, boot_status
from system_metrics import SystemMetrics
from scan_previews import PreviewCache

LOG = logging.getLogger(__name__)


def atomic_json(path, data):
    tmp = path.with_suffix('.' + uuid.uuid4().hex + '.tmp')
    with open(tmp, 'w') as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.replace(path)


def create_app(state=None):
    state = Path(state or os.environ.get('PRINTSERVER_STATE', '/userdata/var/lib/printserver'))
    state.mkdir(parents=True, exist_ok=True)
    secret_file = state / 'secret'
    try:
        fd = os.open(secret_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    app = Flask(__name__, static_folder='static')
    english = json.loads((Path(app.static_folder) / 'en.json').read_text(encoding='utf-8'))

    @app.context_processor
    def interface_language():
        preference = request.cookies.get('printserver_lang', 'auto')
        if preference not in {'ru', 'en'}:
            preference = 'auto'
        language = preference
        if preference == 'auto':
            preferred = next((tag for tag, quality in request.accept_languages if tag != '*' and quality), '')
            language = 'ru' if preferred.lower().split('-')[0] == 'ru' else 'en'
        translations = english if language == 'en' else {}
        return dict(language=language, language_preference=preference,
                    translations=translations, t=lambda text: translations.get(text, text))

    app.secret_key = secret_file.read_bytes()
    app.config.update(PERMANENT_SESSION_LIFETIME=timedelta(days=3650), SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict', MAX_CONTENT_LENGTH=3 * 1024**3)
    app.config['STATE'] = state
    app.config['SCANS'] = Path(os.environ.get('PRINTSERVER_SCANS', '/userdata/scans'))
    app.config['SCANNER'] = Scanner()
    app.config['PRINTER'] = Printer()
    app.config['ADMIN_CALL'] = admin_call
    app.config['SCANS'].mkdir(parents=True, exist_ok=True)
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='device-job')
    lock = threading.Lock()
    jobs = {}
    pdf_downloads = {}
    preview_cache = PreviewCache(state / 'scan-previews')
    app.extensions['scan_previews'] = preview_cache
    resource_metrics = SystemMetrics()
    config_file = state / 'config.json'
    if not config_file.exists():
        atomic_json(config_file, {'password': None})

    manifest_file = state / 'scans-index.json'
    manifest_lock = threading.Lock()
    guest_store = GuestStore(state/'guest-sessions.json')
    policy_cache = {'guest_ttl_seconds':86400, 'checked':0}
    policy_lock = threading.Lock()

    def config():
        return json.loads(config_file.read_text())

    def manifest():
        return json.loads(manifest_file.read_text()) if manifest_file.exists() else {}

    def privileged():
        return bool(session.get('admin_token') and session.get('admin_until', 0) > time.time())

    def archived():
        return bool(session.get('authenticated') or privileged())

    def allowed_file(name):
        return archived() or manifest().get(name, {}).get('owner') == session['sid']

    def policy():
        with policy_lock:
            if time.monotonic() - policy_cache['checked'] > 5:
                try:
                    result = app.config['ADMIN_CALL']('policy')
                    policy_cache['guest_ttl_seconds'] = int(result.get('guest_ttl_seconds', 86400))
                except (OSError, RuntimeError):
                    pass
                policy_cache['checked'] = time.monotonic()
            return policy_cache['guest_ttl_seconds']

    @app.before_request
    def protect():
        if request.path in {'/health', '/api/system/status', '/api/update/status'}:
            return
        session.permanent = True
        session.setdefault('device', secrets.token_urlsafe(24))
        record = guest_store.resolve(session['device'], policy(),
                    request.headers.get('X-Real-IP', request.remote_addr or ''), request.user_agent.string,
                    seed=session.get('sid'), role='root' if privileged() else 'user' if session.get('authenticated') else 'guest')
        session['sid'] = record['id']
        if request.method != 'GET':
            origin = request.headers.get('Origin')
            if origin and urlsplit(origin).netloc != request.host:
                abort(403, 'Origin mismatch')
            token = request.headers.get('X-CSRF-Token', '')
            if not token or not secrets.compare_digest(token, session.get('csrf', '')):
                abort(403, 'CSRF token missing')
        admin = {'/api/root/password', '/api/reset', '/api/reboot', '/api/update', '/api/ipp'}
        if request.path in admin or (request.path.startswith('/api/admin/') and request.path != '/api/admin/login'):
            if not privileged():
                abort(403, 'Для этого действия войдите в администрирование')
            try:
                app.config['ADMIN_CALL']('check', token=session['admin_token'])
            except RuntimeError as error:
                session.pop('admin_token', None)
                abort(403, str(error))
        if request.method == 'POST' and request.path in {'/api/scan','/api/print','/api/ipp'}:
            if app.config['ADMIN_CALL']('update_busy').get('busy'):
                abort(409, 'Дождитесь завершения обновления прошивки')
        if request.path in {'/api/password', '/api/root/setup'} and not archived():
            abort(401, 'Войдите как printserver')

    @app.errorhandler(Exception)
    def error(exc):
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.description), exc.code
        LOG.exception('Request failed')
        return jsonify(error=str(exc)), 400

    @app.after_request
    def private_results(response):
        if request.path.startswith(('/api/', '/admin')) or request.endpoint == 'page':
            response.headers['Cache-Control'] = 'private, no-store'
        if request.endpoint in {'scan_thumbnail', 'scan_page'} and response.status_code in {200, 304}:
            response.headers['Cache-Control'] = 'private, no-cache'
        return response

    @app.get('/')
    def index():
        return redirect('/print')

    pages = {'print':'Печать', 'scan':'Сканирование', 'scans':'Сканы', 'accounts':'Учётные записи'}
    admin_pages = {'overview':'Состояние системы', 'sessions':'Сеансы', 'scans':'Все сканы',
                   'update':'Обновление прошивки', 'security':'Доступ и пароли',
                   'system':'Перезагрузка и сброс', 'ipp':'Команды IPP'}

    @app.get('/<page>')
    def page(page):
        if page not in pages:
            abort(404)
        return render_template(page+'.html', page=page, title=pages[page])

    @app.get('/admin')
    def admin_index():
        return redirect('/admin/overview')

    @app.get('/admin/<section>')
    def admin_page(section):
        if section not in admin_pages:
            abort(404)
        if privileged():
            try:
                app.config['ADMIN_CALL']('check', token=session['admin_token'])
                return render_template('admin/'+section+'.html', page='admin-'+section,
                                       title=admin_pages[section], section=section, admin_pages=admin_pages)
            except (OSError, RuntimeError):
                session.pop('admin_token', None)
        return render_template('admin/login.html', page='admin-login', title='Вход в администрирование', next_page='/admin/'+section)

    @app.get('/health')
    def health():
        return jsonify(ready=True)

    @app.get('/api/system/status')
    def system_status():
        release = Path('/etc/printserver-release')
        return jsonify(boot_id=boot_id(), version=release.read_text().strip() if release.exists() else 'development', validation=boot_status())

    @app.get('/api/bootstrap')
    def bootstrap():
        session.setdefault('csrf', secrets.token_urlsafe(32))
        if privileged():
            try:
                app.config['ADMIN_CALL']('check', token=session['admin_token'])
            except (OSError, RuntimeError):
                session.pop('admin_token', None)
                session.pop('admin_until', None)
        try:
            admin_state = app.config['ADMIN_CALL']('state')
        except (OSError, RuntimeError):
            admin_state = {'root_setup_required': False, 'admin_available': False}
        return jsonify(setup=not bool(config()['password']), authenticated=bool(session.get('authenticated')),
                       admin=privileged(), username='printserver', archive=archived(),
                       csrf=session['csrf'], guest_session=session['sid'],
                       device_name=guest_store.devices[session['device']]['name'],
                       guest_ttl_seconds=policy(), account_ready=bool(config().get('account_synced')), **admin_state)

    def password(field='password', minimum=6):
        result = (request.get_json() or {}).get(field, '')
        if not isinstance(result, str) or not minimum <= len(result) <= 128 or any(ord(c) < 32 or ord(c) == 127 for c in result):
            abort(400, f'Пароль должен содержать от {minimum} до 128 символов')
        return result

    @app.post('/api/setup')
    def setup():
        if not lock.acquire(False):
            abort(409)
        try:
            cfg = config()
            if cfg['password']:
                abort(409, 'Первичная настройка уже выполнена')
            new_password = password()
            app.config['ADMIN_CALL']('user_password', password=new_password)
            cfg.update(password=generate_password_hash(new_password, method='pbkdf2:sha256:260000'), account_synced=True)
            atomic_json(config_file, cfg)
        finally:
            lock.release()
        session['authenticated'] = True
        session['csrf'] = secrets.token_urlsafe(32)
        return jsonify(csrf=session['csrf'])

    @app.post('/api/login')
    def login():
        supplied = (request.get_json() or {}).get('password', '')
        cfg = config()
        if not isinstance(supplied, str) or len(supplied) > 128 or not cfg['password'] or not check_password_hash(cfg['password'], supplied):
            time.sleep(1)
            abort(401, 'Неверный пароль printserver')
        # Upgrade existing installations without copying/changing the root password.
        if not cfg.get('account_synced'):
            app.config['ADMIN_CALL']('user_password', password=supplied)
            cfg['account_synced'] = True
            atomic_json(config_file, cfg)
        session['authenticated'] = True
        session['csrf'] = secrets.token_urlsafe(32)
        return jsonify(csrf=session['csrf'])

    @app.post('/api/password')
    def change_password():
        cfg = config()
        new_password = password()
        app.config['ADMIN_CALL']('user_password', password=new_password)
        cfg.update(password=generate_password_hash(new_password, method='pbkdf2:sha256:260000'), account_synced=True)
        atomic_json(config_file, cfg)
        return jsonify(ok=True)

    @app.post('/api/admin/login')
    def admin_login():
        result = app.config['ADMIN_CALL']('authenticate', password=(request.get_json() or {}).get('password', ''))
        session['admin_token'] = result['token']
        session['admin_until'] = time.time() + 900
        session['csrf'] = secrets.token_urlsafe(32)
        return jsonify(csrf=session['csrf'])

    @app.post('/api/admin/logout')
    def admin_logout():
        app.config['ADMIN_CALL']('logout', token=session['admin_token'])
        session.pop('admin_token', None); session.pop('admin_until', None)
        return jsonify(ok=True)

    @app.post('/api/root/setup')
    def root_setup():
        app.config['ADMIN_CALL']('root_setup', password=password(minimum=12))
        return jsonify(ok=True)

    @app.post('/api/root/password')
    def root_password():
        app.config['ADMIN_CALL']('root_password', password=password(minimum=12), token=session['admin_token'])
        return jsonify(ok=True)

    @app.post('/api/logout')
    def logout():
        if session.get('admin_token'):
            try:
                app.config['ADMIN_CALL']('logout', token=session['admin_token'])
            except (OSError, RuntimeError):
                pass
        device = session['device']
        guest_store.end(session['sid'])
        session.clear()
        session['device'] = device
        session.permanent = True
        return jsonify(ok=True)

    @app.post('/api/device/name')
    def device_name():
        guest_store.rename(session['device'], (request.get_json() or {}).get('name'))
        return jsonify(ok=True)

    @app.get('/api/admin/guests')
    def guests():
        records = guest_store.listing(policy())
        return jsonify(guest_ttl_seconds=policy(), sessions=records, active_count=len(records))

    @app.post('/api/admin/settings')
    def guest_settings():
        data = request.get_json() or {}
        result = app.config['ADMIN_CALL']('set_policy', token=session['admin_token'], guest_ttl_seconds=data.get('guest_ttl_seconds'))
        policy_cache.update(guest_ttl_seconds=result['guest_ttl_seconds'], checked=time.monotonic())
        return jsonify(result)

    @app.post('/api/admin/guests/<session_id>/end')
    def end_guest(session_id):
        # Verify the root capability at the broker too, not only the UI cookie.
        app.config['ADMIN_CALL']('check', token=session['admin_token'])
        if not guest_store.end(session_id):
            abort(404, 'Сеанс уже завершён')
        return jsonify(ok=True)

    def submit(kind, action, already_locked=False):
        if not already_locked and not lock.acquire(False):
            abort(409, 'Дождитесь завершения текущего задания')
        fd = os.open(state / 'device.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            lock.release()
            abort(409, 'Устройство занято')
        job_id = uuid.uuid4().hex
        owner = session['sid']
        job = {'id': job_id, 'kind': kind, 'status': 'running'}
        # Bound in-memory history even on a continuously used device.
        while len(jobs) >= 100:
            _, old_job = jobs.pop(next(iter(jobs)))
            pdf_downloads.pop(old_job.get('download'), None)
        jobs[job_id] = (owner, job)
        def run():
            try:
                job.update(action())
                job['status'] = 'done'
            except Exception as exc:
                LOG.exception('%s failed', kind)
                job.update(status='error', error=str(exc))
                if exc.__cause__:
                    job['details'] = str(exc.__cause__)
            finally:
                os.close(fd)
                lock.release()
        executor.submit(run)
        return jsonify(job), 202

    @app.get('/api/status')
    def status():
        usage = shutil.disk_usage(app.config['SCANS'])
        release = Path('/etc/printserver-release')
        return jsonify(free=usage.free, total=usage.total, busy=lock.locked(),
                       version=release.read_text().strip() if release.exists() else 'development')

    @app.get('/api/admin/metrics')
    def admin_metrics():
        return jsonify(resource_metrics.sample())

    @app.get('/api/capabilities')
    def capabilities():
        return jsonify(app.config['SCANNER'].capabilities())

    @app.post('/api/scan')
    def scan():
        data = request.get_json()
        caps = app.config['SCANNER'].capabilities()
        index = int(data['profile'])
        if index < 0 or index >= len(caps['profiles']):
            abort(400, 'Неизвестный профиль')
        profile = caps['profiles'][index]
        preview = data.get('preview') is True
        x, y = preview_resolution(profile) if preview else (int(data['x']), int(data['y']))
        mode, fmt = data['mode'], data['format']
        if preview:
            fmt = next((f for f in ['image/jpeg', 'image/png', 'application/pdf'] if f in profile['formats']), fmt)
        xml = settings(profile, x, y, mode, fmt, preview)
        name = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8] + ('-preview' if preview else '') + FORMATS[fmt]
        owner = session['sid']
        def action():
            total = app.config['SCANNER'].scan(xml, app.config['SCANS'] / name)
            with manifest_lock:
                index = manifest()
                index[name] = {'owner': owner, 'preview': preview, 'created': time.time()}
                atomic_json(manifest_file, index)
            preview_cache.request(app.config['SCANS'] / name, 'thumbnail')
            return {'file': name, 'bytes': total, 'preview': preview}
        return submit('scan', action)

    @app.get('/api/jobs/<job_id>')
    def job_status(job_id):
        if job_id not in jobs:
            abort(404, 'Задание не найдено; служба могла перезапуститься')
        owner, job = jobs[job_id]
        if not archived() and owner != session['sid']:
            abort(404)
        return jsonify(job)

    def scan_entries(all_sessions):
        owner = session['sid']
        result = []
        with manifest_lock:
            index = manifest()
            present = set()
            for path in app.config['SCANS'].iterdir():
                if path.suffix not in FORMATS.values():
                    continue
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                present.add(path.name)
                entry = index.get(path.name, {})
                if all_sessions or entry.get('owner') == owner:
                    result.append({'name': path.name, 'bytes': info.st_size, 'modified': info.st_mtime,
                                   'created': entry.get('created', info.st_mtime), 'type': path.suffix[1:].upper(),
                                   'preview': entry.get('preview', '-preview.' in path.name)})
            missing = index.keys() - present
            if missing:
                for name in missing:
                    del index[name]
                atomic_json(manifest_file, index)
        return sorted(result, key=lambda entry: entry['created'], reverse=True)

    @app.get('/api/scans')
    def scans():
        return jsonify(scan_entries(archived() and request.args.get('scope') != 'session'))

    @app.post('/api/admin/scans/pdf')
    @app.post('/api/scans/pdf')
    def scans_pdf():
        data = request.get_json()
        names = data.get('files') if isinstance(data, dict) else None
        save = data.get('save') if isinstance(data, dict) else None
        if not isinstance(names, list) or not 1 <= len(names) <= 100 or type(save) is not bool:
            abort(400, 'Выберите от 1 до 100 сканов и способ получения PDF')
        if any(not isinstance(name, str) for name in names) or len(set(names)) != len(names):
            abort(400, 'Некорректный выбор сканов')
        paths = [scan_file(name) for name in names]
        owner = session['sid']
        token = uuid.uuid4().hex
        name = time.strftime('scans-%Y%m%d-%H%M%S-') + token[:8] + '.pdf'

        def action():
            folder = app.config['SCANS']
            with tempfile.TemporaryDirectory(dir=folder) as work:
                output = Path(work) / name
                try:
                    merge_pdf(paths, output)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    raise RuntimeError('Не удалось собрать PDF из выбранных сканов') from error
                if save:
                    destination = folder / name
                    with manifest_lock:
                        index = manifest()
                        index[name] = {'owner': owner, 'preview': False, 'created': time.time()}
                        output.replace(destination)
                        try:
                            atomic_json(manifest_file, index)
                        except OSError:
                            destination.unlink(missing_ok=True)
                            raise
                    return {'file': name}
                # Limit retained output on the device. Open downloads finish even after eviction.
                if len(pdf_downloads) >= 4:
                    pdf_downloads.pop(next(iter(pdf_downloads)))
                # The open file stays available after the temporary directory is removed.
                pdf_downloads[token] = (owner, name, output.open('rb'))
                return {'download': token}

        return submit('pdf', action)

    @app.get('/api/scans/pdf/<token>')
    def download_pdf(token):
        result = pdf_downloads.get(token)
        if not result or result[0] != session['sid']:
            abort(404)
        _, name, stream = result
        return send_file(f'/proc/self/fd/{stream.fileno()}', mimetype='application/pdf',
                         as_attachment=True, download_name=name, conditional=False)

    def preview_asset(name, kind, page=1):
        source = scan_file(name)
        try:
            asset = preview_cache.request(source, kind, page)
        except (OSError, ValueError, RuntimeError) as error:
            return jsonify(error='Не удалось создать превью', details=str(error)), 422
        if asset is None:
            response = jsonify(pending=True)
            response.status_code = 202
            response.headers['Retry-After'] = '1'
            return response
        if kind == 'info':
            return jsonify(json.loads(asset.read_text()))
        return send_file(asset, mimetype='image/jpeg', conditional=True)

    @app.get('/api/admin/scans/<name>/thumbnail')
    @app.get('/api/scans/<name>/thumbnail')
    def scan_thumbnail(name):
        return preview_asset(name, 'thumbnail')

    @app.get('/api/scans/<name>/document')
    @app.get('/api/admin/scans/<name>/document')
    def scan_document(name):
        return preview_asset(name, 'info')

    @app.get('/api/scans/<name>/pages/<int:page>')
    @app.get('/api/admin/scans/<name>/pages/<int:page>')
    def scan_page(name, page):
        return preview_asset(name, 'page', page)

    @app.get('/api/admin/scans')
    def admin_scans():
        files = scan_entries(True)
        return jsonify(files=files, count=len(files))

    @app.get('/api/admin/scans/<name>')
    def admin_download(name):
        return send_file(scan_file(name), as_attachment=request.args.get('inline') != '1', download_name=name)

    @app.delete('/api/admin/scans/<name>')
    def admin_delete(name):
        return delete(name)

    def scan_file(name):
        if Path(name).name != name or Path(name).suffix not in FORMATS.values():
            abort(404)
        file = app.config['SCANS'] / name
        if not file.is_file() or file.is_symlink() or not allowed_file(name):
            abort(404)
        return file

    @app.get('/api/scans/<name>')
    def download(name):
        return send_file(scan_file(name), as_attachment=request.args.get('inline') != '1', download_name=name)

    @app.delete('/api/scans/<name>')
    def delete(name):
        source = scan_file(name)
        preview_cache.discard(source)
        source.unlink()
        with manifest_lock:
            index = manifest()
            index.pop(name, None)
            atomic_json(manifest_file, index)
        return jsonify(ok=True)

    @app.get('/api/printer')
    def printer():
        attrs = app.config['PRINTER'].capabilities()
        return jsonify(model=attrs.get('printer-make-and-model', ['Принтер'])[0],
                       formats=attrs.get('document-format-supported', []),
                       accepting=attrs.get('printer-is-accepting-jobs', [False])[0],
                       reasons=attrs.get('printer-state-reasons', []), options=Printer.options(attrs))

    @app.post('/api/print')
    def print_document():
        if request.mimetype != 'application/pdf':
            abort(400, 'Выберите PDF-файл')
        try:
            print_options = {'copies':int(request.args.get('copies', '1')),
                             'quality':int(request.args['quality']) if request.args.get('quality') else None,
                             'color_mode':request.args.get('color') or None,
                             'sides':request.args.get('sides') or None}
        except ValueError:
            abort(400, 'Неверные параметры печати')
        if not 1 <= print_options['copies'] <= 999:
            abort(400, 'Количество копий: от 1 до 999')
        length = request.content_length
        if not length or length > min(128 * 1024**2, shutil.disk_usage(state).free - 64 * 1024**2):
            abort(400, 'Не указан размер PDF или недостаточно места')
        if not lock.acquire(False):
            abort(409, 'Устройство занято')
        file = state / ('print-' + uuid.uuid4().hex + '.pdf')
        uploaded = False
        try:
            with file.open('xb') as stream:
                count = 0
                while chunk := request.stream.read(65536):
                    count += len(chunk)
                    if count > length:
                        abort(400, 'Неверный размер PDF')
                    stream.write(chunk)
            if count != length:
                abort(400, 'Загрузка PDF прервана')
            with file.open('rb') as stream:
                if stream.read(5) != b'%PDF-':
                    abort(400, 'Файл не является PDF')
            uploaded = True
        finally:
            if not uploaded:
                file.unlink(missing_ok=True)
                lock.release()
        title = unquote(request.headers.get('X-Filename', 'document.pdf'))[:128]
        def action():
            try:
                return app.config['PRINTER'].print_pdf(file, title, **print_options)
            finally:
                file.unlink(missing_ok=True)
        return submit('print', action, already_locked=True)

    @app.post('/api/ipp')
    def raw_ipp():
        data = request.get_json()
        payload = bytes.fromhex(data.get('hex', ''))
        if not 8 <= len(payload) <= 1024 * 1024:
            abort(400, 'Ожидается бинарный IPP-запрос в HEX, от 8 байт до 1 МиБ')
        def action():
            conn, response = app.config['SCANNER'].request('POST', '/ipp/print', payload, {'Content-Type': 'application/ipp'})
            try:
                reply = response.read(1024 * 1024 + 1)
                if len(reply) > 1024 * 1024:
                    raise ValueError('Ответ IPP превышает 1 МиБ')
                return {'http_status': response.status, 'hex': reply.hex()}
            finally:
                conn.close()
        return submit('ipp', action)

    @app.post('/api/reset')
    def reset():
        if request.get_json().get('confirmation') != 'ERASE':
            abort(400, 'Введите ERASE для удаления настроек и всех сканов')
        token = session['admin_token']
        def action():
            time.sleep(2)
            app.config['ADMIN_CALL']('reset', token=token)
            return {'reboot': True}
        return submit('reset', action)

    @app.post('/api/reboot')
    def reboot():
        token = session['admin_token']
        def action():
            time.sleep(2)
            app.config['ADMIN_CALL']('reboot', token=token)
            return {'reboot': True}
        return submit('reboot', action)

    @app.post('/api/update')
    def update():
        # Spool to SD, never to RAM. Acquire the device lock before upload.
        length = request.content_length
        if not length or length > shutil.disk_usage(state).free - 64 * 1024**2:
            abort(400, 'Не указан размер обновления или недостаточно места в userdata')
        if not lock.acquire(False):
            abort(409, 'Устройство занято')
        file = state / 'update.raucb'
        transaction = request.headers.get('X-Update-Id', '')
        receipt = request.headers.get('X-Update-Token', '')
        uploaded = False
        opened = False
        try:
            status = app.config['ADMIN_CALL']('update_status', id=transaction, receipt=receipt)
            if status.get('phase') != 'uploading' or status.get('size') != length:
                abort(409, 'Подготовьте загрузку на странице обновления')
            count = 0
            checked = time.monotonic()
            opened = True
            with file.open('wb') as stream:
                while True:
                    chunk = request.stream.read(65536)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > length:
                        abort(400, 'Неверный размер обновления')
                    stream.write(chunk)
                    if time.monotonic() - checked >= 1:
                        app.config['ADMIN_CALL']('update_progress', id=transaction, receipt=receipt, received=count)
                        checked = time.monotonic()
                stream.flush()
                os.fsync(stream.fileno())
            if count != length:
                abort(400, 'Загрузка обновления прервана')
            app.config['ADMIN_CALL']('update_progress', id=transaction, receipt=receipt, received=count)
            app.config['ADMIN_CALL']('update_start', id=transaction, receipt=receipt)
            uploaded = True
        except BaseException:
            if opened:
                file.unlink(missing_ok=True)
            if transaction and receipt:
                try:
                    app.config['ADMIN_CALL']('update_failed', id=transaction, receipt=receipt)
                except (OSError, RuntimeError):
                    pass
            raise
        finally:
            lock.release()
        return jsonify(id=transaction, started=True), 202

    @app.post('/api/admin/update/prepare')
    def prepare_update():
        if lock.locked():
            abort(409, 'Дождитесь завершения задания')
        size = (request.get_json() or {}).get('size')
        if type(size) is not int or size <= 0 or size*2 > shutil.disk_usage(state).free - 64 * 1024**2:
            abort(400, 'Недостаточно места для загрузки и проверки обновления')
        return jsonify(app.config['ADMIN_CALL']('update_prepare', token=session['admin_token'], size=size))

    @app.get('/api/admin/update/current')
    def current_update():
        return jsonify(app.config['ADMIN_CALL']('update_current', token=session['admin_token']))

    @app.get('/api/update/status')
    def update_status():
        transaction = request.headers.get('X-Update-Id', '')
        receipt = request.headers.get('X-Update-Token', '')
        if len(transaction) != 32 or not 20 <= len(receipt) <= 128:
            abort(403, 'Нет идентификатора обновления')
        try:
            return jsonify(app.config['ADMIN_CALL']('update_status', id=transaction, receipt=receipt))
        except OSError:
            abort(503, 'Служба управления запускается. Ожидайте восстановления связи.')
        except RuntimeError as error:
            if 'Недействительный идентификатор' in str(error):
                abort(403, str(error))
            abort(503, 'Статус обновления временно недоступен. Проверка продолжится.')

    return app


app = create_app()
