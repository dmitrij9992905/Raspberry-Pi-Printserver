"""Persistent browser/device guest sessions; files are owned by session id."""
import json
import os
import secrets
import threading
import time


class GuestStore:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.devices = json.loads(path.read_text()) if path.exists() else {}

    def save(self):
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as stream:
            json.dump(self.devices, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        tmp.replace(self.path)

    def resolve(self, device, ttl, address='', agent='', seed=None, role='guest'):
        now = time.time()
        with self.lock:
            record = self.devices.get(device)
            changed = not record
            if not record:
                platform = next((name for name in ['Android', 'Windows', 'Linux', 'Macintosh', 'iPhone'] if name in agent), 'Компьютер')
                record = {'id': seed or secrets.token_urlsafe(24), 'created': now,
                          'last_seen': now, 'name': platform, 'address': address, 'role': role}
                self.devices[device] = record
            if record.get('ended') or (ttl and now - record['created'] >= ttl):
                record.update(id=secrets.token_urlsafe(24), created=now, last_seen=now, ended=False)
                changed = True
            if now - record['last_seen'] >= 60 or record.get('role') != role or record.get('address') != address:
                record.update(last_seen=now, address=address, role=role)
                changed = True
            if changed:
                self.save()
            return dict(record)

    def end(self, session_id):
        with self.lock:
            for record in self.devices.values():
                if record['id'] == session_id and not record.get('ended'):
                    record.update(ended=True)
                    self.save()
                    return True
        return False

    def rename(self, device, name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or any(ord(c) < 32 for c in name):
            raise ValueError('Название компьютера: от 1 до 64 символов')
        with self.lock:
            self.devices[device]['name'] = name.strip()
            self.save()

    def listing(self, ttl):
        with self.lock:
            return [dict(record, expires=record['created'] + ttl if ttl else None)
                    for record in sorted(self.devices.values(), key=lambda r:r['last_seen'], reverse=True)
                    if record.get('role', 'guest') == 'guest' and not record.get('ended')
                    and (not ttl or record['created'] + ttl > time.time())]
