import io
import subprocess
import pytest
from updates import UpdateManager


@pytest.fixture
def manager(tmp_path,monkeypatch):
    monkeypatch.setattr('updates.boot_id',lambda:'boot-old')
    monkeypatch.setattr('updates.version',lambda:'1.1.0')
    return UpdateManager(tmp_path/'root-private',tmp_path/'update.raucb')


def test_receipt_is_required_and_only_one_update_can_be_reserved(manager):
    ticket=manager.prepare(3)
    with pytest.raises(PermissionError):manager.status(ticket['id'],'invented')
    with pytest.raises(ValueError):manager.prepare(4)
    state=manager.status(ticket['id'],ticket['receipt'])
    assert state['phase']=='uploading' and 'receipt_hash' not in state and 'receipt' not in state
    with pytest.raises(ValueError):manager.received(ticket['id'],ticket['receipt'],4)
    manager.fail_upload(ticket['id'],ticket['receipt'])
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='error'


def test_signed_install_progress_and_reboot_are_persistent(manager,monkeypatch):
    ticket=manager.prepare(3);manager.upload.write_bytes(b'abc');manager.received(ticket['id'],ticket['receipt'],3)
    commands=[];timers=[]
    def run(args,**kwargs):
        commands.append(args)
        return subprocess.CompletedProcess(args,0,"RAUC_MF_VERSION='1.2.0'\n",'')
    class Process:
        stdout=io.StringIO('  0% Preparing\n 50% Copying image\n100% Complete\n')
        def wait(self,timeout=None):return 0
    class Timer:
        daemon=False
        def __init__(self,delay,action):timers.append((delay,action))
        def start(self):pass
    monkeypatch.setattr('updates.subprocess.run',run);monkeypatch.setattr('updates.subprocess.Popen',lambda *a,**k:Process())
    monkeypatch.setattr('updates.threading.Timer',Timer)
    manager.worker(ticket['id'],3)
    state=manager.status(ticket['id'],ticket['receipt'])
    assert state['phase']=='rebooting' and state['install_percent']==100 and state['target_version']=='1.2.0'
    assert len(timers)==1 and timers[0][0]==5
    assert all(command[0]=='rauc' for command in commands)
    assert not manager.upload.exists() and not list(manager.private.glob('*.raucb'))
    restarted=UpdateManager(manager.private,manager.upload)
    assert restarted.status(ticket['id'],ticket['receipt'])['installed']


def test_invalid_signature_never_installs_or_reboots(manager,monkeypatch):
    ticket=manager.prepare(3);manager.upload.write_bytes(b'bad')
    def run(args,**kwargs):raise subprocess.CalledProcessError(1,args,stderr='Invalid signature')
    monkeypatch.setattr('updates.subprocess.run',run)
    monkeypatch.setattr('updates.subprocess.Popen',lambda *a,**k:pytest.fail('must not install'))
    monkeypatch.setattr('updates.threading.Timer',lambda *a,**k:pytest.fail('must not reboot'))
    manager.worker(ticket['id'],3)
    state=manager.status(ticket['id'],ticket['receipt'])
    assert state['phase']=='error' and 'Invalid signature' in state['detail']


def test_symlink_upload_cannot_be_copied_as_root(manager,tmp_path,monkeypatch):
    target=tmp_path/'secret';target.write_bytes(b'private')
    ticket=manager.prepare(7);manager.upload.symlink_to(target)
    monkeypatch.setattr(manager,'verify',lambda *a:pytest.fail('must not verify symlink'))
    manager.worker(ticket['id'],7)
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='error'
    assert target.read_bytes()==b'private'


def test_new_boot_requires_health_confirmation_before_completing(manager,monkeypatch):
    ticket=manager.prepare(3);manager.change(phase='rebooting',installed=True,target_version='1.2.0')
    monkeypatch.setattr('updates.boot_id',lambda:'boot-new');monkeypatch.setattr('updates.version',lambda:'1.2.0')
    monkeypatch.setattr('updates.boot_status',lambda:{'boot_id':'boot-new','state':'stabilizing','remaining':58})
    state=manager.status(ticket['id'],ticket['receipt'])
    assert state['phase']=='validating' and state['percent']<100 and state['validation']['remaining']==58
    monkeypatch.setattr('updates.boot_status',lambda:{'boot_id':'boot-old','state':'confirmed'})
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='validating'
    monkeypatch.setattr('updates.boot_status',lambda:{'boot_id':'boot-new','state':'confirmed'})
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='complete'


def test_old_version_after_reboot_is_reported_as_rollback(manager,monkeypatch):
    ticket=manager.prepare(3);manager.change(phase='rebooting',installed=True,target_version='1.2.0')
    monkeypatch.setattr('updates.boot_id',lambda:'boot-new')
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='rollback'


def test_interrupted_worker_does_not_claim_success(manager):
    ticket=manager.prepare(3);manager.change(phase='installing',percent=60)
    manager.recover()
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='error'


def test_completed_install_resumes_scheduled_reboot_after_broker_restart(manager,monkeypatch):
    manager.prepare(3);manager.change(phase='rebooting',installed=True,target_version='1.2.0')
    scheduled=[]
    class Timer:
        daemon=False
        def __init__(self,delay,action):scheduled.append(delay)
        def start(self):pass
    monkeypatch.setattr('updates.threading.Timer',Timer)
    manager.recover()
    assert scheduled==[5]


def test_rollback_is_detected_even_when_both_slots_have_the_same_version(manager,monkeypatch):
    monkeypatch.setattr('updates.boot_slot',lambda:'A')
    ticket=manager.prepare(3);manager.change(phase='rebooting',installed=True,target_version='1.1.0')
    monkeypatch.setattr('updates.boot_id',lambda:'boot-after-failed-update')
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='rollback'


def test_failed_health_keeps_tracking_until_rollback_boot(manager,monkeypatch):
    ticket=manager.prepare(3);manager.change(phase='rebooting',installed=True,target_version='1.2.0')
    monkeypatch.setattr('updates.boot_id',lambda:'boot-new');monkeypatch.setattr('updates.version',lambda:'1.2.0')
    monkeypatch.setattr('updates.boot_status',lambda:{'boot_id':'boot-new','state':'failed'})
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='rebooting'
    monkeypatch.setattr('updates.boot_id',lambda:'boot-rollback');monkeypatch.setattr('updates.version',lambda:'1.1.0')
    assert manager.status(ticket['id'],ticket['receipt'])['phase']=='rollback'
