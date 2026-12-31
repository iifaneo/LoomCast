"""Shared wire and error contracts for workspace character handoff."""
from copy import deepcopy
from io import BytesIO
import json
import socket
from unittest.mock import patch

import pytest

from loomcast.errors import LoomCastError, SANDBOX_VIOLATION
from loomcast.services.dna_service import dna_copy, resolve_dna
from loomcast.stage import runtime_rig
from loomcast.stage.handoff import RETURN_TO_CANVAS, dispatch
from loomcast.stage.portable import HEADER, MAGIC, MAX_META, RECORD, read_request
from loomcast.stage.state import StageManager
from loomcast.workspace import Workspace


@pytest.fixture
def character(tmp_path):
    workspace = Workspace(tmp_path / "Workspace with spaces")
    name = "Custom character"
    dna_copy(workspace, "base_female", name)
    return workspace, name, workspace.dna_dir / (name + ".json")


def packet(stream):
    stream.seek(0)
    magic, length, records = HEADER.unpack(stream.read(HEADER.size))
    assert magic == MAGIC and 0 < length <= MAX_META and records > 0
    meta = json.loads(stream.read(length))
    for _ in range(records):
        n, layer, pen, kind, reserved = RECORD.unpack(stream.read(RECORD.size))
        assert layer < 4 and pen < len(meta["pens"]) and kind <= 4 and not reserved
        assert len(stream.read(n * 24)) == n * 24
    tables = []
    for length in meta.get("tables", ()):
        assert 0 < length <= MAX_META
        tables.append(stream.read(length))
        assert len(tables[-1]) == length
    assert not stream.read()
    return meta, tables


@pytest.mark.parametrize("model,changed", [("portrait", False), ("half_body", True), ("hand", True)])
def test_validated_tables_travel_with_frame(character, model, changed):
    ws, name, path = character
    data = json.loads(path.read_bytes())
    if changed:
        data["nodes"]["Head.SemiAxes"][0] *= 1.017
        path.write_text(json.dumps(data), encoding="utf-8")
    manager = StageManager(dna=name, model=model)
    if model != "hand":
        manager.adjust(ws, {"jaw_angle": 6, "left_eye_open": .4, "head_rot": [1, 2, 3]})
    payload = manager.session()
    before = deepcopy(payload)
    stream = BytesIO()
    runtime_rig.write_resident(stream, ws, payload)
    meta, tables = packet(stream)
    assert payload == before
    assert meta["state"] == before["state"]
    assert meta["stamp"] == runtime_rig._stamp(path)
    assert len(tables) == (3 if model == "hand" else 4)
    assert json.loads(tables[0]) and json.loads(tables[1])["bodies"]
    assert json.loads(tables[2])["dna"] == data
    if model != "hand":
        assert tables[3].startswith(b"LCJ2")
    assert list(ws.dna_dir.iterdir()) == [path]


def test_builtin_bootstrap_does_not_compile_custom_tables(tmp_path):
    stream = BytesIO()
    request = dict(command="bootstrap", model="portrait", lens="two_point", dna="base_female",
                   workspace=str(tmp_path), settings={"background_mode": "gray"})
    with patch.object(runtime_rig, "compile_tables", side_effect=AssertionError):
        assert dispatch(stream, request) == RETURN_TO_CANVAS
    frame, tables = packet(stream)
    assert not tables and "stamp" not in frame and frame["state"]["background_mode"] == "gray"


def test_unsupported_legacy_rig_preserves_world_curves(character):
    ws, name, _ = character
    payload = StageManager(dna=name).session()
    stream = BytesIO()
    with patch.object(runtime_rig, "compile_tables", side_effect=ValueError("legacy")):
        runtime_rig.write_resident(stream, ws, payload)
        frame, tables = packet(stream)
        assert not tables and frame["state"]["dna"] == name
        payload["state"]["occlusion_mode"] = "dim_occluded"
        with pytest.raises(ValueError, match="occlusion mode"):
            runtime_rig.write_resident(stream, ws, payload)


def test_replaced_during_compile_never_publishes_partial_packet(character):
    ws, name, path = character
    payload = StageManager(dna=name).session()
    stream = BytesIO(b"original request")

    def change_file(*unused):
        path.write_bytes(path.read_bytes() + b" ")
        return None

    with patch.object(runtime_rig, "compile_tables", side_effect=change_file):
        with pytest.raises(ValueError, match="changed"):
            runtime_rig.write_resident(stream, ws, payload)
    assert stream.getvalue() == b"original request"


def test_linked_dna_file_is_rejected(character, tmp_path):
    ws, name, path = character
    target = tmp_path / "external.json"
    path.rename(target)
    try:
        path.symlink_to(target)
    except OSError as exc:
        # Windows without Developer Mode lacks the create-symlinks privilege.
        # Model the same resolution, without ever requiring elevated rights.
        if getattr(exc, "winerror", None) != 1314:
            raise
        original = type(path).resolve
        with patch.object(type(path), "resolve", lambda p: target if p == path else original(p)):
            with pytest.raises(LoomCastError) as caught:
                runtime_rig.write_resident(BytesIO(), ws, StageManager(dna=name).session())
    else:
        with pytest.raises(LoomCastError) as caught:
            runtime_rig.write_resident(BytesIO(), ws, StageManager(dna=name).session())
    assert caught.value.code == SANDBOX_VIOLATION


@pytest.mark.parametrize("command", ["bootstrap", "reload", "quick", "controls", "preset", "trial", "drag"])
def test_invalid_dna_returns_framed_error_without_writing(character, command):
    ws, name, path = character
    data = resolve_dna(ws, name)[0]
    data["references"] = ["\u3000\u2002\t"]
    path.write_text(json.dumps(data), encoding="utf-8")
    stream = BytesIO(b"x" * 65536)
    request = dict(command=command, workspace=str(ws.root), model="portrait", lens="two_point",
                   dna=name, settings={"background_mode": "gray"}, **StageManager(dna=name).session())
    assert dispatch(stream, request) == 43
    stream.seek(0)
    assert "references" in read_request(stream)["error"]
    assert not ws.projections_dir.exists()


def test_failed_resume_replies_to_authenticated_peers_only(character):
    ws, name, path = character
    path.write_bytes(b"{")
    peers, clients = [], []
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(2)
        try:
            for token in ("wrong-token", "test-token"):
                conn = socket.create_connection(server.getsockname(), timeout=4)
                clients.append(conn)
                peers.append(server.accept()[0].detach())
                conn.sendall(("POST /stage/export HTTP/1.1\r\nHost: localhost\r\n"
                              f"Authorization: Bearer {token}\r\nContent-Length: 2\r\n\r\n{{}}").encode())
            stream = BytesIO()
            request = dict(command="ipc", token="test-token", listener=server.dup().detach(),
                           peers=peers, workspace=str(ws.root), **StageManager(dna=name).session())
            assert dispatch(stream, request) == 43
            stream.seek(0)
            error = read_request(stream)["error"]
            for conn, expected in zip(clients, (401, 400), strict=True):
                with conn.makefile("rb") as reader:
                    headers, body = reader.read().split(b"\r\n\r\n")
                assert int(headers.split()[1]) == expected
                if expected == 400:
                    assert json.loads(body)["error"]["message"] == error
                else:
                    assert error not in body.decode()
        finally:
            for conn in clients:
                conn.close()
    assert not ws.projections_dir.exists()
