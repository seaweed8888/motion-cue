import json
import threading
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
import pytest
from monitoring.app import main, make_handler
from monitoring.event_router import Router
from monitoring.remote import RequestConflict
from .test_event_routing import Keyboard


def test_local_dashboard_and_mutation_token():
    router=Router("test",Keyboard())
    server=ThreadingHTTPServer(("127.0.0.1",0),make_handler(router))
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    base=f"http://127.0.0.1:{server.server_port}"
    try:
        with urlopen(base) as response:
            assert b"<h1>Motion Cue</h1>" in response.read()
        with urlopen(base+"/api/state") as response:
            state=json.load(response)
        with urlopen(base+"/api/stream", timeout=2) as response:
            assert json.loads(response.readline().removeprefix(b"data: "))["token"] == state["token"]
            assert response.readline() == b"\n"
            assert "token" not in json.loads(response.readline().removeprefix(b"data: "))
        data=json.dumps({"swipe_left":"PageUp","swipe_right":"Space"}).encode()
        with pytest.raises(HTTPError) as error:
            urlopen(Request(base+"/api/mappings",data=data))
        assert error.value.code==403
        def wait_for_lease(armed):
            raise RequestConflict("Wait for the next agent update")

        router.command = wait_for_lease
        with pytest.raises(HTTPError) as error:
            urlopen(Request(base + "/api/mode", data=b'{"armed":false}',
                            headers={"X-MotionCue-Token": state["token"]}))
        assert error.value.code == 409
        router.connection(False, error="MQTT worker stopped: startup failed")
        with urlopen(base+"/api/state") as response:
            assert json.load(response)["error"] == "MQTT worker stopped: startup failed"
        request=Request(base+"/api/mappings",data=data,headers={"X-MotionCue-Token":state["token"]})
        with urlopen(request) as response:
            assert json.load(response)["mappings"]["swipe_right"]=="Space"
        with pytest.raises(HTTPError) as error:
            urlopen(Request(base+"/api/state",headers={"Host":"attacker.example"}))
        assert error.value.code==403
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("role", ["agent", "backend"])
def test_dashboard_rejects_non_loopback_http(tmp_path, monkeypatch, capsys, role):
    config = tmp_path / "backend.json"
    config.write_text(json.dumps({"role": role, "web_bind": "0.0.0.0"}))
    monkeypatch.setattr(sys, "argv", ["monitoring.app", "--config", str(config)])
    with pytest.raises(SystemExit):
        main()
    assert "Dashboard HTTP must bind to 127.0.0.1" in capsys.readouterr().err
