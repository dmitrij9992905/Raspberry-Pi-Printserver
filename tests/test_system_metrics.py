from system_metrics import SystemMetrics
from test_web import web


def test_cpu_uses_counter_differences_and_ignores_duplicate_guest_time(tmp_path):
    stat = tmp_path / 'stat'
    stat.write_text('cpu 100 0 100 700 100 0 0 0 50 0\n')
    (tmp_path / 'meminfo').write_text('MemTotal: 1024 kB\nMemAvailable: 256 kB\n')
    metrics = SystemMetrics(tmp_path)
    stat.write_text('cpu 150 0 100 730 120 0 0 0 100 0\n')
    sample = metrics.sample()
    assert sample['cpu_percent'] == 50
    assert sample['memory'] == {'total': 1048576, 'available': 262144, 'used': 786432, 'percent': 75}
    assert metrics.sample()['cpu_percent'] == 50


def test_memory_counts_reclaimable_cache_as_available(tmp_path):
    (tmp_path / 'meminfo').write_text('MemTotal: 1000 kB\nMemFree: 100 kB\nBuffers: 50 kB\nCached: 200 kB\nSReclaimable: 20 kB\nShmem: 10 kB\n')
    memory = SystemMetrics(tmp_path).sample()['memory']
    assert memory['used'] == 640 * 1024
    assert memory['percent'] == 64


def test_missing_proc_data_is_reported_as_unavailable(tmp_path):
    assert SystemMetrics(tmp_path).sample() == {'cpu_percent': None, 'memory': None}


def test_stale_cpu_sample_starts_a_new_interval(tmp_path, monkeypatch):
    (tmp_path / 'stat').write_text('cpu 100 0 100 700 100 0 0 0\n')
    clock = [0]
    monkeypatch.setattr('system_metrics.time.monotonic', lambda: clock[0])
    metrics = SystemMetrics(tmp_path)
    clock[0] = 60
    (tmp_path / 'stat').write_text('cpu 150 0 100 730 120 0 0 0\n')
    assert metrics.sample()['cpu_percent'] is None
    clock[0] += 5
    (tmp_path / 'stat').write_text('cpu 200 0 100 760 140 0 0 0\n')
    assert metrics.sample()['cpu_percent'] == 50


def test_resource_metrics_require_administrator_login(web):
    _, client, headers = web
    assert client.get('/api/admin/metrics').status_code == 403
    assert client.post('/api/admin/login', headers=headers, json={'password': 'separate-root-password'}).status_code == 200
    response = client.get('/api/admin/metrics')
    assert response.status_code == 200
    assert response.json['memory']['total'] > 0
    assert 0 <= response.json['memory']['percent'] <= 100
