import time
import pytest
from privileged import Broker, valid_password


def test_forged_or_expired_root_token_cannot_run_system_actions(monkeypatch):
    broker = Broker()
    commands = []
    monkeypatch.setattr('privileged.subprocess.run', lambda *args, **kwargs: commands.append(args))
    broker.tokens['expired'] = time.monotonic() - 1
    for operation in ['root_password', 'update', 'reboot', 'reset']:
        for token in ['', 'invented', 'expired']:
            with pytest.raises(PermissionError):
                broker.dispatch({'operation': operation, 'token': token, 'password':'long-enough-password'})
    assert commands == []


def test_regular_user_password_operation_cannot_select_root_account(monkeypatch):
    broker = Broker(); changes = []
    monkeypatch.setattr(broker, 'set_password', lambda account, value: changes.append((account, value)))
    broker.dispatch({'operation':'user_password', 'account':'root', 'password':'ordinary-password'})
    assert changes == [('printserver', 'ordinary-password')]


def test_root_setup_cannot_replace_existing_root_password(monkeypatch):
    broker = Broker(); changes = []
    monkeypatch.setattr('privileged.root_locked', lambda: False)
    monkeypatch.setattr(broker, 'set_password', lambda *args: changes.append(args))
    with pytest.raises(PermissionError):
        broker.dispatch({'operation':'root_setup','password':'replacement-root-password'})
    assert changes == []


def test_password_newlines_cannot_inject_another_account():
    with pytest.raises(ValueError):
        valid_password('password-long\nroot:replacement')


def test_guest_policy_is_root_only_and_accepts_manual_lifetime(tmp_path,monkeypatch):
    monkeypatch.setattr('privileged.PRIVATE',tmp_path)
    broker=Broker()
    with pytest.raises(PermissionError):broker.dispatch({'operation':'set_policy','guest_ttl_seconds':0})
    broker.tokens['root-token']=time.monotonic()+60
    assert broker.dispatch({'operation':'set_policy','token':'root-token','guest_ttl_seconds':0})=={'guest_ttl_seconds':0}
    assert broker.dispatch({'operation':'policy'})=={'guest_ttl_seconds':0}
    with pytest.raises(ValueError):broker.dispatch({'operation':'set_policy','token':'root-token','guest_ttl_seconds':-1})


def test_deliberately_locked_root_cannot_be_reinitialized_by_regular_user(tmp_path,monkeypatch):
    monkeypatch.setattr('privileged.PRIVATE',tmp_path)
    monkeypatch.setattr('privileged.root_locked',lambda:True)
    (tmp_path/'root-configured').touch()
    with pytest.raises(PermissionError):Broker().dispatch({'operation':'root_setup','password':'replacement-root-password'})
