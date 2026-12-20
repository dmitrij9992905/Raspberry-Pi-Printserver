"""Small Linux resource sampler; no subprocesses or optional dependencies."""
import threading
import time
from pathlib import Path


class SystemMetrics:
    def __init__(self, proc=Path('/proc')):
        self.proc = proc
        self.lock = threading.Lock()
        self.previous = self.cpu_times()
        self.checked = time.monotonic()
        self.cpu_percent = None

    def cpu_times(self):
        try:
            fields = (self.proc / 'stat').read_text().splitlines()[0].split()
            if fields[0] != 'cpu' or len(fields) < 5:
                return None
            # guest and guest_nice are already included in user and nice.
            values = [int(value) for value in fields[1:9]]
            return sum(values), values[3] + (values[4] if len(values) > 4 else 0)
        except (OSError, ValueError, IndexError):
            return None

    def memory(self):
        try:
            fields = {}
            for line in (self.proc / 'meminfo').read_text().splitlines():
                key, value = line.split(':', 1)
                fields[key] = int(value.split()[0]) * 1024
            total = fields['MemTotal']
            available = fields.get('MemAvailable')
            if available is None:
                available = sum(fields.get(key, 0) for key in ['MemFree', 'Buffers', 'Cached', 'SReclaimable']) - fields.get('Shmem', 0)
            available = min(total, max(0, available))
            used = total - available
            return {'total': total, 'used': used, 'available': available, 'percent': round(100 * used / total, 1)}
        except (OSError, ValueError, KeyError, ZeroDivisionError):
            return None

    def sample(self):
        with self.lock:
            now = time.monotonic()
            current = self.cpu_times()
            if current is None:
                self.cpu_percent = None
            elif now - self.checked > 15:
                self.cpu_percent = None
            elif self.previous:
                total = current[0] - self.previous[0]
                idle = current[1] - self.previous[1]
                if total > 0 and idle >= 0:
                    self.cpu_percent = round(min(100, max(0, 100 * (total - idle) / total)), 1)
                elif total < 0 or idle < 0:
                    self.cpu_percent = None
            self.previous = current
            self.checked = now
            return {'cpu_percent': self.cpu_percent, 'memory': self.memory()}
