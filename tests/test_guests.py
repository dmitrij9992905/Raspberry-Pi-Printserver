from guests import GuestStore


def test_device_survives_server_restart_and_manual_only_does_not_expire(tmp_path,monkeypatch):
    clock=[1000];monkeypatch.setattr('guests.time.time',lambda:clock[0])
    path=tmp_path/'guests.json';a=GuestStore(path).resolve('computer',0)
    clock[0]+=10**9
    assert GuestStore(path).resolve('computer',0)['id']==a['id']


def test_ttl_and_manual_end_rotate_guest_id_without_removing_archive(tmp_path,monkeypatch):
    clock=[1000];monkeypatch.setattr('guests.time.time',lambda:clock[0])
    store=GuestStore(tmp_path/'guests.json');a=store.resolve('computer',60)
    clock[0]+=61;b=store.resolve('computer',60)
    assert a['id']!=b['id']
    assert store.end(b['id'])
    assert store.resolve('computer',60)['id']!=b['id']


def test_active_count_excludes_expired_and_manually_ended_sessions(tmp_path,monkeypatch):
    clock=[1000];monkeypatch.setattr('guests.time.time',lambda:clock[0])
    store=GuestStore(tmp_path/'guests.json');a=store.resolve('first',60,address='192.0.2.1');store.resolve('second',60,address='192.0.2.2')
    assert len(store.listing(60))==2
    assert store.end(a['id']) and len(store.listing(60))==1
    clock[0]+=61
    assert store.listing(60)==[]
    assert len(store.listing(0))==1
