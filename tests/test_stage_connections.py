"""The IPC client can share one recent connection, never an in-flight request."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import threading
from unittest.mock import patch

import pytest

from loomcast.errors import LoomCastError
from loomcast import cli, desktop
from loomcast.stage.ipc import IPC_FILENAME, StageIPCClient
from loomcast.workspace import Workspace


def test_autolaunch_uses_python_by_default_even_with_exe_in_workspace(tmp_path, monkeypatch):
    (tmp_path / "LoomCast.exe").write_bytes(b"ignored")
    monkeypatch.delenv("LOOMCAST_DESKTOP_EXE", raising=False)
    client = StageIPCClient(Workspace(tmp_path))
    with patch.object(client, "is_alive", side_effect=(False, True)), patch("subprocess.Popen") as launch:
        assert client.launch_ui()
        assert launch.call_args.args[0][:5] == [sys.executable, "-X", "utf8", "-m", "loomcast.ui.app"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop path")
def test_autolaunch_portable_only_by_explicit_absolute_path(tmp_path, monkeypatch):
    exe = tmp_path / "Canvas program" / "LoomCast.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"mock")
    ws = Workspace(tmp_path / "Draft with spaces")
    client = StageIPCClient(ws)
    with patch.object(client, "is_alive", return_value=False), patch("subprocess.Popen") as launch:
        for bad in ("LoomCast.exe", str(exe.parent / "missing.exe"), str(exe) + ' --arg'):
            monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", bad)
            with pytest.raises(LoomCastError, match="absolute path"):
                client.launch_ui()
        launch.assert_not_called()
    monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", str(exe))
    with patch.object(client, "is_alive", side_effect=(False, True)), patch("subprocess.Popen") as launch:
        assert client.launch_ui()
        assert launch.call_args.args[0] == [str(exe), "--workspace", str(ws.root)]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop path")
def test_ui_entry_preserves_options_and_smoke_result(tmp_path, monkeypatch, capsys):
    exe = tmp_path / "LoomCast.exe"
    exe.write_bytes(b"mock")
    workspace = tmp_path / "Café draft"
    options = ["--workspace", str(workspace), "--dna", "base_male", "--model", "half_body",
               "--lens", "three_point", "--port", "5821", "--no-ipc"]
    monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", str(exe))
    with patch("subprocess.Popen") as launch, patch("subprocess.run") as smoke:
        smoke.return_value.returncode = 6
        assert cli.main(["ui", *options]) == 0
        assert launch.call_args.args[0] == [str(exe), *options]
        assert desktop.main([*options, "--smoke-test-exit"]) == 6
        smoke.assert_called_once_with([str(exe), *options, "--smoke-test-exit"], check=False)
        monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", "LoomCast.exe")
        assert desktop.main(options) == 2
        assert json.loads(capsys.readouterr().err)["code"] == "VALIDATION_ERROR"
        launch.assert_called_once()


def test_standalone_ui_delegates_to_qt_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("LOOMCAST_DESKTOP_EXE", raising=False)
    options = ["--workspace", str(tmp_path), "--no-ipc"]
    qt = pytest.importorskip("loomcast.ui.app")
    with patch.object(qt, "main", return_value=4) as launch:
        assert desktop.main(options) == 4
        launch.assert_called_once_with(options)


@pytest.fixture()
def session_server(tmp_path, monkeypatch):
    monkeypatch.delenv("LOOMCAST_STAGE_IPC", raising=False)
    calls = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def log_message(self, *args):
            pass

        def do_GET(self):
            self.answer(None)

        def do_POST(self):
            self.answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

        def answer(self, data):
            calls.append((self.client_address, self.headers["Authorization"], self.path, data))
            if self.path == "/stage/export":
                self.close_connection = True
                return
            if self.path == "/preset/save":
                self.send_response(307)
                self.send_header("Location", "/stage")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            raw = json.dumps({"ok": True, "result": data or self.path}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "keep-alive")
            self.send_header("Keep-Alive", "timeout=2")
            self.end_headers()
            self.wfile.write(raw)

    def publish(token):
        info = {"host": "127.0.0.1", "port": server.server_port, "token": token}
        (tmp_path / IPC_FILENAME).write_text(json.dumps(info), encoding="utf-8")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        publish("first")
        thread = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        client = StageIPCClient(Workspace(tmp_path), timeout=5)
        try:
            yield client, calls, publish
        finally:
            client.close()
            server.shutdown()
            thread.join(2)


def test_reuse_rechecks_discovery_and_retires_old_token(session_server):
    client, calls, publish = session_server
    assert client.stage_get() == "/stage"
    assert client.stage_adjust({"yaw": 3})["delta"]["yaw"] == 3
    assert calls[0][0] == calls[1][0]
    publish("second")
    client.stage_adjust({"model": "portrait"})
    assert calls[2][0] != calls[1][0]
    assert calls[2][1] == "Bearer second"
    assert calls[2][3]["delta"]["model"] == "portrait"
    client.close()
    assert client.is_alive()
    assert calls[3][0] != calls[2][0]


def test_no_redirect_or_mutation_retry_on_closed_connection(session_server):
    client, calls, _ = session_server
    assert client.is_alive()
    with pytest.raises(ConnectionError):
        client.stage_export(out_name="once")
    assert [r[2] for r in calls] == ["/health", "/stage/export"]
    with pytest.raises(LoomCastError):
        client.preset_save(name="no-redirect")
    assert [r[2] for r in calls] == ["/health", "/stage/export", "/preset/save"]
    assert client.is_alive()


def test_simultaneous_calls_are_not_mixed(session_server):
    client, calls, _ = session_server
    assert client.is_alive()
    with ThreadPoolExecutor(6) as pool:
        replies = list(pool.map(lambda value: client.stage_adjust({"yaw": value}), range(72)))
    assert [r["delta"]["yaw"] for r in replies] == list(range(72))
    assert len(calls) == 73


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop path")
def test_frozen_sibling_desktop_autodetection(tmp_path, monkeypatch):
    monkeypatch.delenv("LOOMCAST_DESKTOP_EXE", raising=False)
    bundle = tmp_path / "LoomCast"
    bundle.mkdir()
    cli_exe = bundle / "loomcast-cli.exe"
    desktop_exe = bundle / "LoomCast.exe"
    cli_exe.write_bytes(b"mock-cli")
    desktop_exe.write_bytes(b"mock-desktop")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(cli_exe))
    assert desktop.configured_desktop() == desktop_exe.resolve()

    override_exe = tmp_path / "custom" / "LoomCast.exe"
    override_exe.parent.mkdir()
    override_exe.write_bytes(b"mock-override")
    monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", str(override_exe))
    assert desktop.configured_desktop() == override_exe

    monkeypatch.setenv("LOOMCAST_DESKTOP_EXE", "LoomCast.exe")
    with pytest.raises(LoomCastError, match="absolute path"):
        desktop.configured_desktop()


def test_default_workspace_prefers_env_then_canonical_user_dir(tmp_path, monkeypatch):
    from loomcast.workspace import default_workspace

    custom = str(tmp_path / "custom_ws")
    monkeypatch.setenv("LOOMCAST_WORKSPACE", custom)
    assert default_workspace() == custom

    monkeypatch.delenv("LOOMCAST_WORKSPACE", raising=False)
    if sys.platform == "win32":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "LocalAppData"))
        assert default_workspace() == str(tmp_path / "LocalAppData" / "LoomCast" / "workspace")
    else:
        assert default_workspace().endswith("/.loomcast/workspace")


def test_cli_doctor_outputs_valid_json_without_importing_qt(tmp_path):
    import subprocess

    ws = tmp_path / "doctor_ws"
    res = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            (
                "import io, json, sys, contextlib; "
                "from loomcast import cli, __version__; "
                "buf = io.StringIO(); "
                "code = 0\n"
                "with contextlib.redirect_stdout(buf):\n"
                "    code = cli.main(['doctor', '--workspace', sys.argv[1]])\n"
                "assert code == 0, code\n"
                "assert 'PySide6' not in sys.modules, 'PySide6 leaked into doctor'\n"
                "data = json.loads(buf.getvalue())\n"
                "assert data['ok'] is True, data\n"
                "assert data['version'] == __version__, data\n"
                "assert 'loomcast' in data['mcp_config']['mcpServers'], data\n"
                "print('DOCTOR_OK', data['version'], data['desktop_mode'])\n"
            ),
            str(ws),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "DOCTOR_OK 0.4.4" in res.stdout
