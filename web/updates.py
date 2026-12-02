"""Root-owned, persistent update transaction and narrowly scoped status receipt."""
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import stat
import subprocess
import threading
import time
from pathlib import Path

BOOT_STATUS = Path('/run/printserver-boot.json')
ACTIVE_PHASES = {'uploading', 'staging', 'verifying', 'installing', 'rebooting', 'validating'}


def boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def version():
    return Path('/etc/printserver-release').read_text().strip()


def boot_slot():
    for token in Path('/proc/cmdline').read_text().split():
        if token.startswith('rauc.slot='):
            value = token.partition('=')[2]
            return value if value in {'A','B'} else None
    return None


def boot_status():
    try:
        return json.loads(BOOT_STATUS.read_text())
    except (OSError, ValueError):
        return {'state':'starting'}


class UpdateManager:
    def __init__(self, private, upload):
        self.private, self.upload = Path(private), Path(upload)
        self.path = self.private/'update-state.json'
        self.lock = threading.RLock()
        self.working = False

    def load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def save(self, data):
        self.private.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.private/('update-' + secrets.token_hex(8) + '.tmp')
        with tmp.open('x') as stream:
            json.dump(data, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        tmp.replace(self.path)

    def change(self, **fields):
        with self.lock:
            data = self.load()
            data.update(fields, updated=time.time())
            self.save(data)
            return data

    def authorize(self, data, transaction, receipt):
        if (not data or data.get('id') != transaction or not isinstance(receipt, str)
                or not hmac.compare_digest(data.get('receipt_hash', ''), hashlib.sha256(receipt.encode()).hexdigest())):
            raise PermissionError('Недействительный идентификатор обновления')

    def recover(self):
        """Never claim that an interrupted root worker finished installing."""
        with self.lock:
            data = self.load()
            if data and data.get('boot_id') == boot_id() and data['phase'] in {'staging','verifying','installing'}:
                self.change(phase='error', detail='Служба обновления перезапустилась во время установки. Проверьте состояние устройства перед повтором.')
            elif data and data.get('boot_id') == boot_id() and data['phase'] == 'rebooting' and data.get('installed'):
                timer = threading.Timer(5, self.reboot); timer.daemon = True; timer.start()

    def reconcile(self, data):
        if not data:
            return data
        if data['phase'] == 'uploading' and time.time() - data['updated'] > 1800:
            return self.change(phase='error', detail='Время ожидания загрузки истекло')
        if data.get('installed') and data.get('boot_id') != boot_id() and data['phase'] in {'rebooting','validating'}:
            current = version()
            if current != data.get('target_version') or (data.get('target_slot') and boot_slot() != data['target_slot']):
                return self.change(phase='rollback', detail='Загружена другая версия. Устройство вернулось к предыдущему слоту.', running_version=current)
            health = boot_status()
            if health.get('boot_id') != boot_id():
                health = {'state':'starting'}
            if health.get('state') == 'confirmed':
                return self.change(phase='complete', percent=100, detail='Новая прошивка запущена и подтверждена', running_version=current)
            if health.get('state') == 'failed':
                return dict(data, phase='rebooting', detail='Новая прошивка не прошла проверку служб. Ожидается возврат к предыдущему слоту.')
            data = dict(data, phase='validating', percent=95, detail='Проверка служб после загрузки', running_version=current, validation=health)
        return data

    def status(self, transaction, receipt):
        with self.lock:
            data = self.load(); self.authorize(data, transaction, receipt)
            data = self.reconcile(data)
            return {k:v for k,v in data.items() if k not in {'receipt_hash','receipt'}}

    def current(self):
        with self.lock:
            data = self.reconcile(self.load())
            if not data:
                return {}
            return {'status':{k:v for k,v in data.items() if k not in {'receipt_hash','receipt'}},
                    'ticket':{'id':data['id'], 'receipt':data['receipt']}}

    def busy(self):
        with self.lock:
            return self.reconcile(self.load()).get('phase') in ACTIVE_PHASES

    def prepare(self, size):
        if type(size) is not int or not 1 <= size <= 3 * 1024**3:
            raise ValueError('Неверный размер обновления')
        with self.lock:
            if self.working or self.busy():
                raise ValueError('Другое обновление уже выполняется')
            receipt = secrets.token_urlsafe(32)
            data = {'id':secrets.token_hex(16), 'receipt':receipt, 'receipt_hash':hashlib.sha256(receipt.encode()).hexdigest(),
                    'phase':'uploading', 'percent':0, 'received':0, 'size':size,
                    'detail':'Загрузка файла на устройство', 'boot_id':boot_id(),
                    'previous_version':version(), 'started':time.time(), 'updated':time.time()}
            previous_slot = boot_slot()
            data.update(previous_slot=previous_slot, target_slot={'A':'B','B':'A'}.get(previous_slot))
            self.save(data)
            return {'id':data['id'], 'receipt':receipt, 'size':size}

    def received(self, transaction, receipt, count):
        with self.lock:
            data = self.load(); self.authorize(data, transaction, receipt)
            if data['phase'] != 'uploading' or type(count) is not int or not data['received'] <= count <= data['size']:
                raise ValueError('Неверное состояние загрузки')
            self.change(received=count, percent=round(30 * count / data['size']))

    def fail_upload(self, transaction, receipt):
        with self.lock:
            data = self.load(); self.authorize(data, transaction, receipt)
            if data['phase'] == 'uploading':
                self.change(phase='error', detail='Загрузка прервана. Установка не запускалась.')

    def begin(self, transaction, receipt):
        with self.lock:
            data = self.load(); self.authorize(data, transaction, receipt)
            if data['phase'] != 'uploading' or data['received'] != data['size'] or self.working:
                raise ValueError('Файл ещё не загружен или установка уже запущена')
            self.change(phase='staging', percent=30, detail='Сохранение и проверка загруженного файла')
            self.working = True
            worker = threading.Thread(target=self.worker, args=(data['id'],data['size']), daemon=True)
            worker.start()
        return {'started':True}

    def copy_upload(self, target, size):
        fd = os.open(self.upload, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                raise ValueError('Неверный или неполный файл обновления')
            copied = 0
            with target.open('xb') as dest:
                while copied < size:
                    block = source.read(min(1024**2, size-copied))
                    if not block:
                        raise ValueError('Загрузка обновления прервана')
                    dest.write(block); copied += len(block)
                    self.change(percent=30 + round(5 * copied / size))
                dest.flush(); os.fsync(dest.fileno())

    def verify(self, target, log):
        try:
            result = subprocess.run(['rauc','info','--output-format=shell',str(target)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=180, text=True)
        except subprocess.CalledProcessError as error:
            log.write(error.stderr or ''); log.flush()
            raise RuntimeError('Проверка прошивки не пройдена: ' + (error.stderr or str(error))[-1200:]) from error
        log.write(result.stdout); log.write(result.stderr); log.flush()
        fields = {}
        for line in result.stdout.splitlines():
            key, separator, value = line.partition('=')
            if separator and key == 'RAUC_MF_VERSION':
                parsed = shlex.split(value)
                if len(parsed) == 1:
                    fields[key] = parsed[0]
        target_version = fields.get('RAUC_MF_VERSION', '')
        if not re.fullmatch(r'[A-Za-z0-9._+\-]{1,128}', target_version):
            raise ValueError('В прошивке не указана допустимая версия')
        self.change(target_version=target_version)

    def install(self, target, log):
        process = subprocess.Popen(['rauc','install',str(target)], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, bufsize=1,
                                   env={**os.environ,'LC_ALL':'C'})
        errors = []
        def read_progress():
            for line in process.stdout:
                log.write(line); log.flush()
                match = re.match(r'^\s*(\d{1,3})%\s*(.*)', line)
                if match:
                    percent = min(100, max(0, int(match[1])))
                    self.change(percent=40 + round(percent/2), install_percent=percent)
                elif line.strip():
                    errors.append(line.strip()[:500]); errors[:] = errors[-8:]
        reader = threading.Thread(target=read_progress, daemon=True); reader.start()
        try:
            code = process.wait(timeout=3600)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()
            raise RuntimeError('Превышено время установки прошивки')
        finally:
            reader.join(timeout=10)
            process.stdout.close()
        if code:
            raise RuntimeError('Установка не выполнена: ' + (' '.join(errors[-2:]) or str(code)))

    def reboot(self):
        try:
            subprocess.run(['systemctl','--no-block','reboot'], check=True, timeout=10)
        except Exception as error:
            self.change(phase='error', detail='Установка завершена, но перезагрузка не запустилась: ' + str(error))

    def worker(self, transaction, size):
        target = self.private/(transaction + '.raucb')
        try:
            self.copy_upload(target, size)
            self.change(phase='verifying', percent=35, detail='Проверка подписи и версии прошивки')
            with (self.private/'update.log').open('w') as log:
                self.verify(target, log)
                self.change(phase='installing', percent=40, install_percent=0, detail='Установка в неактивный слот')
                self.install(target, log)
            self.change(phase='rebooting', percent=90, installed=True, detail='Установка завершена. Перезагрузка устройства…')
            timer = threading.Timer(5, self.reboot); timer.daemon = True; timer.start()
        except Exception as error:
            self.change(phase='error', detail=str(error)[:1500])
        finally:
            target.unlink(missing_ok=True)
            self.upload.unlink(missing_ok=True)
            self.working = False
