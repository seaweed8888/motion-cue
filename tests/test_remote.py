import json
import pytest
from types import SimpleNamespace
from unittest.mock import Mock

from monitoring.event_router import Router
from monitoring.remote import RemoteRouter, RequestConflict
from monitoring.mqtt_listener import Listener
from .test_event_routing import Keyboard


def test_backend_never_owns_control_and_expires_state():
    now = [10]
    remote = RemoteRouter('test', Keyboard(), clock=lambda: now[0])
    remote.connection(True)
    remote.receive('host-state', dict(v=1, device_id='test', lease='token',
                   state=dict(online=True, armed=True)))
    assert remote.pulse() is None
    assert remote.snapshot()['armed']
    now[0] += 2
    assert not remote.snapshot()['armed']
    remote.connection(False)
    assert remote.state is None


def test_request_is_single_use_and_rejects_stale_and_retained():
    now = [10]
    router = Router('test', Keyboard(), clock=lambda: now[0])
    listener = Listener({'broker': 'localhost'}, router)
    router.remap = Mock()
    def deliver(lease, retained=False):
        doc = dict(v=1, device_id='test', lease=lease, action='mappings', value={})
        listener.on_message(None, None, SimpleNamespace(topic='motioncue/test/host-request',
                            payload=json.dumps(doc).encode(), retain=retained))
    router.request_leases['fresh'] = 10
    deliver('fresh', True)
    router.remap.assert_not_called()
    deliver('fresh')
    deliver('fresh')
    router.remap.assert_called_once()
    router.request_leases['old'] = 8
    deliver('old')
    router.remap.assert_called_once()


def test_remote_mode_waits_for_matching_ack_and_rejects_token_reuse():
    now = [10.]
    remote = RemoteRouter("test", Keyboard(), clock=lambda: now[0])
    remote.connection(True)
    remote.publish = Mock(return_value=SimpleNamespace(rc=0))

    def update(lease, ack=None):
        remote.receive("host-state", dict(v=1, device_id="test", lease=lease,
                       state=dict(online=True, armed=True, mode_ack=ack)))

    update("first")
    remote.command(True)
    with pytest.raises(RequestConflict):
        remote.command(False)
    remote.publish.assert_called_once()
    update("second", "first")
    remote.command(False)
    update("third", "first")
    assert remote.snapshot()["pending"]["armed"] is False
    update("fourth", "second")
    assert not remote.snapshot().get("pending")
    remote.command(False)
    now[0] += 3.1
    assert "not confirmed" in remote.snapshot()["mode_error"]
