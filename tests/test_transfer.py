"""Loopback discovery, partial requests during canvas changes and recovery."""
import http.client
import io
import json
import socket

import pytest

from loomcast.stage.handoff import process_batch
from loomcast.stage.ipc import IPC_FILENAME, StageIPCClient
from loomcast.stage.portable import HEADER
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace


@pytest.mark.parametrize("target", [
    "example.com:9111|token", "http://127.0.0.1:9111@invalid.test:8000|secret",
    "http://127.0.0.1:9111/a|token", "file://localhost:80|token",
    "127.0.0.1:9111|", "127.0.0.1:70000|token", "127.0.0.1:42|test\nheader",
    "http://[::1|token", "localhost:0|abc",
])
def test_only_local_discovery_is_accepted(tmp_path, target):
    client = StageIPCClient(Workspace(tmp_path), ipc_spec=target)
    assert client._resolve_target() is None
    with pytest.raises(ConnectionError):
        client.stage_get()


def test_local_discovery_forms(tmp_path, monkeypatch):
    monkeypatch.delenv("LOOMCAST_STAGE_IPC", raising=False)
    ws = Workspace(tmp_path)
    client = StageIPCClient(ws)
    assert client._resolve_target() is None
    for host, url in [("::1", "[::1]"), ("127.0.0.1", "127.0.0.1"), ("localhost", "127.0.0.1")]:
        (tmp_path / IPC_FILENAME).write_text(json.dumps(dict(host=host, port=9101, token="abc")))
        expected = (f"http://{url}:9101", "abc")
        assert client._resolve_target() == expected
        other = StageIPCClient(ws, ipc_spec=f"{expected[0]}/|abc")
        assert other._resolve_target() == expected
    (tmp_path / IPC_FILENAME).write_text(json.dumps(dict(host="server.example", port=9101, token="abc")))
    assert client._resolve_target() is None


def test_control_handoff_honors_already_accepted_request(tmp_path):
    ws = Workspace(tmp_path)
    manager = StageManager()
    expected = manager.snapshot()["revision"] + 2
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with socket.create_connection(listener.getsockname(), 5) as client:
            peer, _ = listener.accept()
            body = json.dumps({"delta": {"yaw": 2.5}}).encode()
            client.sendall(b"POST /stage/adjust HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer abc\r\n"
                           b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            packet = {**manager.session(), "command": "controls", "action": {"model": "full_body"},
                      "workspace": str(ws.root), "settings": {}, "listener": listener.dup().detach(),
                      "token": "abc", "peers": [peer.detach()]}
            stream = io.BytesIO()
            assert process_batch(stream, packet)
            with http.client.HTTPResponse(client) as response:
                response.begin()
                assert response.status == 200
                result = json.loads(response.read())["result"]
    assert result["revision"] == expected
    assert result["scene"]["model"] == "full_body"
    data = stream.getvalue()
    _, size, count = HEADER.unpack_from(data)
    assert count > 0
    assert json.loads(data[HEADER.size:HEADER.size+size])["state"] == result
    assert not (ws.root / IPC_FILENAME).exists()
