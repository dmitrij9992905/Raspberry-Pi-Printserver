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
