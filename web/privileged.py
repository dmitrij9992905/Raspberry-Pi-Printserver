"""Narrow local administration API. No shell, arbitrary paths or commands."""
import hmac
import grp
import json
import os
import pwd
import secrets
import socket
import socketserver
import stat
import struct
import subprocess
import threading
import time
from pathlib import Path
from updates import UpdateManager

SOCKET = Path('/run/printserver-admin/control.sock')
UPLOAD = Path('/userdata/var/lib/printserver/update.raucb')
PRIVATE = Path('/var/lib/printserver-admin')


def valid_password(value, minimum=12):
    if not isinstance(value, str) or not minimum <= len(value) <= 128 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'Пароль должен содержать от {minimum} до 128 символов')
    return value


def shadow_hash(account):
    for line in Path('/etc/shadow').read_text().splitlines():
        fields = line.split(':')
        if fields[0] == account:
            return fields[1]
    raise ValueError('Учётная запись не найдена')


def root_locked():
    return shadow_hash('root').startswith(('!', '*')) or not shadow_hash('root')


def root_setup_required():
    return root_locked() and not (PRIVATE/'root-configured').exists()


def mark_root_configured():
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    (PRIVATE/'root-configured').touch(mode=0o600, exist_ok=True)


class Broker:
    def __init__(self):
        self.tokens = {}
        self.auth_lock = threading.Lock()
        self.password_lock = threading.Lock()
        self.last_auth = 0
        self.updates = UpdateManager(PRIVATE, UPLOAD)

    def authorize(self, token):
        if not isinstance(token, str) or self.tokens.get(token, 0) <= time.monotonic():
            raise PermissionError('Войдите как root для управления системой')

    def set_password(self, account, password):
        valid_password(password, 6 if account == 'printserver' else 12)
        subprocess.run(['chpasswd', '-c', 'SHA512'], input=f'{account}:{password}\n'.encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=30)
        if account == 'root':
            mark_root_configured()
        if account == 'printserver':
            subprocess.run(['smbpasswd', '-a', '-s', account], input=(password+'\n'+password+'\n').encode(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=30)
            user = pwd.getpwnam('printserver')
            for path in Path('/var/lib/printserver-samba/private').glob('*'):
                if path.is_file() and not path.is_symlink():
                    os.chown(path, user.pw_uid, user.pw_gid)
                    path.chmod(0o600)

    def dispatch(self, request):
        operation = request.get('operation')
        if operation == 'update_status':
            return self.updates.status(request.get('id'), request.get('receipt'))
        if operation == 'update_busy':
            return {'busy': self.updates.busy()}
        if operation == 'update_progress':
            self.updates.received(request.get('id'), request.get('receipt'), request.get('received'))
            return {}
        if operation == 'update_failed':
            self.updates.fail_upload(request.get('id'), request.get('receipt'))
            return {}
        if operation == 'update_start':
            return self.updates.begin(request.get('id'), request.get('receipt'))
        if operation == 'state':
            return {'root_setup_required': root_setup_required()}
        if operation == 'policy':
            path = PRIVATE/'policy.json'
            return json.loads(path.read_text()) if path.exists() else {'guest_ttl_seconds':86400}
        if operation == 'authenticate':
            password = request.get('password', '')
            if not isinstance(password, str) or len(password) > 128:
                raise PermissionError('Неверный пароль root')
            with self.auth_lock:
                time.sleep(max(0, 1 - (time.monotonic() - self.last_auth)))
                self.last_auth = time.monotonic()
                import _crypt
                expected = shadow_hash('root')
                actual = _crypt.crypt(password, expected) if expected and not root_locked() else ''
                if not actual or not hmac.compare_digest(actual, expected):
                    raise PermissionError('Неверный пароль root')
                now = time.monotonic()
                self.tokens = {key: expiry for key, expiry in self.tokens.items() if expiry > now}
                token = secrets.token_urlsafe(32)
                self.tokens[token] = now + 900
                return {'token': token}
        if operation == 'user_password':
            with self.password_lock:
                self.set_password('printserver', request.get('password'))
            return {}
        if operation == 'root_setup':
            with self.password_lock:
                if not root_setup_required():
                    raise PermissionError('Пароль root уже задан')
                self.set_password('root', request.get('password'))
            return {}
        self.authorize(request.get('token'))
        if operation == 'update_current':
            return self.updates.current()
        if operation == 'update_prepare':
            return self.updates.prepare(request.get('size'))
        if operation == 'check':
            return {}
        if operation == 'set_policy':
            ttl = request.get('guest_ttl_seconds')
            if type(ttl) is not int or ttl < 0 or ttl > 31536000 or (ttl != 0 and ttl < 60):
                raise ValueError('Срок жизни: от 1 минуты до 365 дней либо 0 для ручного завершения')
            PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
            tmp = PRIVATE/'policy.tmp'
            with tmp.open('w') as stream:
                json.dump({'guest_ttl_seconds':ttl}, stream)
                stream.flush(); os.fsync(stream.fileno())
            tmp.replace(PRIVATE/'policy.json')
            return {'guest_ttl_seconds':ttl}
        if operation == 'logout':
            self.tokens.pop(request['token'], None)
            return {}
        if operation == 'root_password':
            with self.password_lock:
                self.set_password('root', request.get('password'))
            return {}
        if operation in {'reboot', 'reset'} and self.updates.busy():
            raise ValueError('Дождитесь завершения обновления')
        if operation == 'reboot':
            subprocess.run(['systemctl', '--no-block', 'reboot'], check=True, timeout=10)
            return {}
        if operation == 'reset':
            subprocess.run(['/usr/sbin/printserver-reset'], check=True, timeout=30)
            return {}
        raise ValueError('Неизвестная операция')


def serve():
    if os.getuid() != 0:
        raise SystemExit('Administration service must be started by systemd as root')
    user = pwd.getpwnam('printserver')
    if not root_locked():
        mark_root_configured()
    broker = Broker()
    broker.updates.recover()
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                _, uid, _ = struct.unpack('3i', self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != user.pw_uid:
                    raise PermissionError('Неверный пользователь службы')
                self.request.settimeout(10)
                line = self.rfile.readline(16385)
                if len(line) > 16384:
                    raise ValueError('Слишком большой запрос')
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise ValueError('Неверный запрос')
                result = {'ok': True, 'result': broker.dispatch(request)}
            except Exception as exc:
                # Subprocess errors do not include passwords (stdin only).
                result = {'ok': False, 'error': str(exc)}
            self.wfile.write(json.dumps(result, ensure_ascii=False).encode() + b'\n')
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True
    SOCKET.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    os.chown(SOCKET.parent, 0, user.pw_gid)
    SOCKET.parent.chmod(0o750)
    SOCKET.unlink(missing_ok=True)
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o660); os.chown(SOCKET, 0, user.pw_gid)
        server.serve_forever()


def prepare():
    try:
        grp.getgrnam('printserver')
    except KeyError:
        subprocess.run(['addgroup', '-g', '1001', 'printserver'], check=True)
    try:
        user = pwd.getpwnam('printserver')
    except KeyError:
        subprocess.run(['adduser', '-D', '-H', '-u', '1001', '-G', 'printserver',
                        '-h', '/home/printserver', '-s', '/bin/sh', 'printserver'], check=True)
        user = pwd.getpwnam('printserver')
    if user.pw_uid != 1001 or user.pw_gid != 1001:
        raise RuntimeError('Unexpected printserver UID/GID')
    try:
        shadow_hash('printserver')
    except ValueError:
        with open('/etc/shadow', 'a') as shadow:
            shadow.write('printserver:!:0:0:99999:7:::\n')
    # Fresh private service directories: do not expose or migrate system Samba secrets.
    folders = ['/userdata/scans', '/userdata/var/lib/printserver', '/userdata/var/cache/printserver',
               '/home/printserver', '/var/lib/printserver-ipp-usb', '/var/log/printserver-ipp-usb',
               '/var/lib/printserver-samba', '/var/lib/printserver-samba/private',
               '/var/cache/printserver-samba', '/var/log/printserver-samba', '/run/samba']
    for folder in folders:
        path = Path(folder)
        if path.is_symlink():
            raise RuntimeError('Unexpected symlink: ' + folder)
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chown(path, user.pw_uid, user.pw_gid, follow_symlinks=False)
        path.chmod(0o700)
    # Only existing application-owned state and completed scan files change owner.
    state = Path('/userdata/var/lib/printserver')
    paths = [state/name for name in ['config.json', 'secret', 'device.lock', 'scans-index.json', 'guest-sessions.json']]
    paths += [p for p in Path('/userdata/scans').iterdir() if p.suffix in {'.jpg', '.png', '.pdf', '.tif'}]
    for path in paths:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.fchown(fd, user.pw_uid, user.pw_gid)
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['prepare']:
        prepare()
    else:
        serve()
