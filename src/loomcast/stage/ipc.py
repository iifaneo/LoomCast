"""Localhost token-authenticated HTTP IPC bridging the PureRef window and MCP Server."""
from datetime import datetime, timezone
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..core.validation import read_json, write_json
from ..errors import CONFLICT_OR_EXISTS, ERROR_CODES, VALIDATION_ERROR, LoomCastError
from ..services.presets_service import preset_get, preset_save
from ..workspace import Workspace
from .state import StageManager

IPC_FILENAME = ".stage_ipc.json"
MAX_BODY = 4 * 1024 * 1024


def _parse_ipc_error(payload: dict, status: int) -> LoomCastError:
    err = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(err, dict) and err.get("code") in ERROR_CODES:
        return LoomCastError(
            err["code"],
            str(err.get("message", "IPC request failed")),
            hint=str(err.get("hint", "")),
            details=err.get("details") if isinstance(err.get("details"), dict) else {},
        )
    code = CONFLICT_OR_EXISTS if status == 409 else VALIDATION_ERROR
    return LoomCastError(code, str(payload.get("error", f"IPC HTTP {status}")))


class StageIPCServer:
    """Loopback-only HTTP server protected by a per-session random bearer token."""

    def __init__(
        self,
        workspace: Workspace,
        manager: StageManager,
        *,
        port: int = 0,
        token: str | None = None,
        write_discovery: bool = True,
    ):
        self.workspace = workspace
        self.manager = manager
        self.requested_port = int(port)
        self.token = token or secrets.token_hex(32)
        self.write_discovery = write_discovery
        self.discovery_path = workspace.safe_path(IPC_FILENAME)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._activity = threading.Condition()
        self._pending = 0
        self._completed = 0.

    def wait_for_batch(self, *, grace=.08, limit=.4):
        """Coalesce immediate IPC follow-ups. stop() joins any remaining writes."""
        deadline = time.monotonic() + limit
        with self._activity:
            while True:
                remaining = deadline - time.monotonic()
                if not self._pending:
                    remaining = min(remaining, self._completed + grace - time.monotonic())
                if remaining <= 0:
                    return
                self._activity.wait(remaining)

    @property
    def port(self) -> int:
        if self._server is None:
            return 0
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def spec(self) -> str:
        return str(self.discovery_path)

    def start(self, *, listener: int | None = None, peers=(), idle_peers=(),
              unavailable: LoomCastError | None = None) -> "StageIPCServer":
        """Adopt a portable canvas's listening socket without rebinding its port."""
        server_self = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def log_message(self, format, *args):
                return  # Keep stdout/stderr clean for stdio MCP hosts.

            def _send(self, status: int, body: dict) -> None:
                raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                if listener is not None or status != 200:
                    self.close_connection = True
                    self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def _authorized(self) -> bool:
                auth = self.headers.get("Authorization", "")
                expected = f"Bearer {server_self.token}"
                return (len(self.headers.get_all("Authorization", [])) == 1 and
                        auth.isascii() and hmac.compare_digest(auth, expected))

            def _available(self) -> bool:
                if not self._authorized():
                    self._send(401, {"ok": False, "error": "Unauthorized"})
                    return False
                if unavailable is not None:
                    self._send(400, {"ok": False, "error": unavailable.to_dict()})
                    return False
                return True

            def _read_body(self) -> dict:
                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError as exc:
                    raise LoomCastError(VALIDATION_ERROR, "Invalid IPC request length") from exc
                if (length < 0 or "Transfer-Encoding" in self.headers
                        or len(self.headers.get_all("Content-Length", [])) > 1):
                    raise LoomCastError(VALIDATION_ERROR, "Invalid IPC request length")
                if length == 0:
                    return {}
                if length > MAX_BODY:
                    raise LoomCastError(VALIDATION_ERROR, "IPC request body is too large")
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise LoomCastError(VALIDATION_ERROR, "Incomplete IPC request body")
                try:
                    data = json.loads(raw.decode("utf-8"))
                    json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
                except (ValueError, RecursionError) as exc:
                    raise LoomCastError(VALIDATION_ERROR, "IPC request body must be a JSON object") from exc
                if not isinstance(data, dict):
                    raise LoomCastError(VALIDATION_ERROR, "IPC request body must be a JSON object")
                return data

            def do_GET(self) -> None:
                if not self._available():
                    return
                parsed = urlparse(self.path)
                try:
                    if parsed.path == "/health":
                        state = server_self.manager.snapshot(server_self.workspace)
                        self._send(200, {
                            "ok": True,
                            "pid": os.getpid(),
                            "revision": state["revision"],
                            "workspace": str(server_self.workspace.root),
                        })
                        return
                    if parsed.path == "/stage":
                        qs = parse_qs(parsed.query)
                        inc = qs.get("include_landmarks", ["0"])[0] in ("1", "true", "True")
                        state = server_self.manager.snapshot(server_self.workspace, include_landmarks=inc)
                        self._send(200, {"ok": True, "result": state})
                        return
                    self._send(404, {"ok": False, "error": f"Unknown endpoint: {parsed.path}"})
                except LoomCastError as exc:
                    status = 409 if exc.code == CONFLICT_OR_EXISTS else 400
                    self._send(status, {"ok": False, "error": exc.to_dict()})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": {"code": VALIDATION_ERROR, "message": str(exc), "hint": "", "details": {}}})

            def do_POST(self) -> None:
                if not self._available():
                    return
                parsed = urlparse(self.path)
                try:
                    body = self._read_body()
                    if parsed.path == "/stage/set":
                        res = server_self.manager.set_state(
                            server_self.workspace,
                            dna=body.get("dna"),
                            scene=body.get("scene"),
                            size=body.get("size"),
                            lock_subject_size=body.get("lock_subject_size"),
                            view_profile=body.get("view_profile"),
                            layer_visibility=body.get("layer_visibility"),
                            pen_visibility=body.get("pen_visibility"),
                            layer_opacity=body.get("layer_opacity"),
                            occlusion_mode=body.get("occlusion_mode"),
                            stroke_scale=body.get("stroke_scale"),
                            background_mode=body.get("background_mode"),
                            export_preset=body.get("export_preset"),
                            expected_revision=body.get("expected_revision"),
                            source=str(body.get("source", "mcp")),
                        )
                        self._send(200, {"ok": True, "result": res})
                        return
                    if parsed.path == "/stage/adjust":
                        res = server_self.manager.adjust(
                            server_self.workspace,
                            body.get("delta", {}),
                            expected_revision=body.get("expected_revision"),
                            source=str(body.get("source", "mcp")),
                        )
                        self._send(200, {"ok": True, "result": res})
                        return
                    if parsed.path == "/stage/export":
                        res = server_self.manager.export_current(
                            server_self.workspace,
                            formats=body.get("formats", ["svg_layered", "svg_split", "psd", "png"]),
                            out_name=str(body.get("out_name", "stage_export")),
                            scale=int(body.get("scale", 1)),
                            transparent=bool(body.get("transparent", True)),
                            copy_to_clipboard=bool(body.get("copy_to_clipboard", False)),
                        )
                        self._send(200, {"ok": True, "result": res})
                        return
                    if parsed.path == "/preset/apply":
                        record = preset_get(server_self.workspace, str(body["name"]))
                        res = server_self.manager.apply_preset(
                            server_self.workspace,
                            record,
                            expected_revision=body.get("expected_revision"),
                            source="preset",
                        )
                        self._send(200, {"ok": True, "result": res})
                        return
                    if parsed.path == "/preset/save":
                        name = str(body["name"])
                        scope = str(body["scope"])
                        data = body.get("data")
                        thumb = None
                        if data is None:
                            data = server_self.manager.extract_preset_data(scope)
                            thumb = server_self.manager.render_thumbnail_bytes(server_self.workspace)
                        res = preset_save(
                            server_self.workspace,
                            name,
                            scope,
                            data,
                            overwrite=bool(body.get("overwrite", False)),
                            description=body.get("description"),
                            pinned=body.get("pinned"),
                            thumbnail_bytes=thumb,
                        )
                        self._send(200, {"ok": True, "result": res})
                        return
                    self._send(404, {"ok": False, "error": f"Unknown endpoint: {parsed.path}"})
                except LoomCastError as exc:
                    status = 409 if exc.code == CONFLICT_OR_EXISTS else 400
                    self._send(status, {"ok": False, "error": exc.to_dict()})
                except KeyError as exc:
                    self._send(400, {"ok": False, "error": {"code": VALIDATION_ERROR, "message": f"Missing parameter {exc}", "hint": "", "details": {}}})
                except Exception as exc:
                    self._send(500, {"ok": False, "error": {"code": VALIDATION_ERROR, "message": str(exc), "hint": "", "details": {}}})

        class Server(ThreadingHTTPServer):
            def process_request(self, request, client_address):
                with server_self._activity:
                    server_self._pending += 1
                try:
                    super().process_request(request, client_address)
                except BaseException:
                    self.finish_activity()
                    raise

            def finish_activity(self):
                with server_self._activity:
                    server_self._pending -= 1
                    server_self._completed = time.monotonic()
                    server_self._activity.notify_all()

            def process_request_thread(self, request, client_address):
                try:
                    super().process_request_thread(request, client_address)
                finally:
                    self.finish_activity()

            def get_request(self):
                conn, address = super().get_request()
                conn.settimeout(10)
                return conn, address

        server = self._server = Server(("127.0.0.1", self.requested_port), Handler,
                                       bind_and_activate=listener is None)
        if listener is not None:
            server.socket.close()
            server.socket = socket.socket(fileno=listener)
            server.socket.setblocking(True)
            server.server_address = server.socket.getsockname()
            if server.server_address[0] != "127.0.0.1":
                server.server_close()
                raise ValueError("IPC accepts only loopback addresses")
            # Join in-flight writes before transferring this revision back to
            # the resident stage. Both processes share the same listener.
            server.daemon_threads = False
            server.server_name, server.server_port = server.server_address
            for fd in peers:
                conn = socket.socket(fileno=fd)
                try:
                    # A recent keep-alive connection can arrive between two
                    # calls. Let its owner finish the burst, but don't hold up
                    # a handoff for the entire normal request timeout.
                    conn.settimeout(1.2 if fd in idle_peers else 10)
                    peer = conn.getpeername()
                except OSError:
                    conn.close()
                    continue
                server.process_request(conn, peer)
        self._thread = threading.Thread(target=server.serve_forever, args=(.05,),
                                        daemon=True, name="loomcast-ipc")
        self._thread.start()

        if self.write_discovery:
            write_json(self.discovery_path, {
                "host": "127.0.0.1",
                "port": self.port,
                "token": self.token,
                "pid": os.getpid(),
                "workspace": str(self.workspace.root),
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self.write_discovery and self.discovery_path.is_file():
            try:
                info = read_json(self.discovery_path)
                if info.get("token") == self.token:
                    self.discovery_path.unlink(missing_ok=True)
            except Exception:
                pass


class _LoopbackConnection(http.client.HTTPConnection):
    """Submit small deltas in one write so the event loop sees a whole request."""

    _batch = None

    def request(self, method, url, body=None, headers=None, *, encode_chunked=False):
        if isinstance(body, bytes) and len(body) <= 16384 and not encode_chunked:
            self._batch = bytearray()
        try:
            super().request(method, url, body, headers or {}, encode_chunked=encode_chunked)
            if self._batch is not None:
                super().send(self._batch)
        finally:
            self._batch = None

    def send(self, data):
        if self._batch is None:
            super().send(data)
        else:
            self._batch.extend(data)


class StageIPCClient:
    """HTTP client talking directly to 127.0.0.1 (bypassing system proxies)."""

    def __init__(self, workspace: Workspace, *, ipc_spec: str | None = None, timeout: float = 10.0):
        self.workspace = workspace
        self.ipc_spec = ipc_spec or os.environ.get("LOOMCAST_STAGE_IPC") or None
        self.timeout = float(timeout)
        self._lock = threading.Lock()
        self._idle = None

    def close(self) -> None:
        with self._lock:
            cached, self._idle = self._idle, None
        if cached:
            cached[0].close()

    def __del__(self):
        if getattr(self, "_idle", None):
            self.close()

    def _connection(self, target, timeout):
        # One socket per active call. Never share an in-flight connection
        # between simultaneous MCP handlers or across discovery/token changes.
        with self._lock:
            cached, self._idle = self._idle, None
        if cached:
            conn, previous, expiry = cached
            if target == previous and time.monotonic() < expiry and conn.sock is not None:
                try:
                    if not select.select([conn.sock], [], [], 0)[0]:
                        conn.sock.settimeout(timeout)
                        return conn
                except OSError:
                    pass
            conn.close()
        url = urlparse(target[0])
        cls = http.client.HTTPSConnection if url.scheme == "https" else _LoopbackConnection
        return cls(url.hostname, url.port, timeout=timeout)

    def _release(self, conn, target):
        with self._lock:
            cached = self._idle
            self._idle = (conn, target, time.monotonic() + .5)
        if cached:
            cached[0].close()

    @staticmethod
    def _local_target(addr, token):
        if not isinstance(addr, str) or not isinstance(token, str) or not token or not token.isascii():
            return None
        if any(ord(c) <= 32 or ord(c) == 127 for c in addr+token):
            return None
        try:
            parsed = urlparse(addr if "://" in addr else f"http://{addr}")
            host, port = parsed.hostname, parsed.port
        except ValueError:
            return None
        if (parsed.scheme not in ("http", "https") or host not in ("127.0.0.1", "localhost", "::1")
                or not port or parsed.username is not None or parsed.password is not None
                or parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment):
            return None
        literal = "[::1]" if host == "::1" else "127.0.0.1"
        return f"{parsed.scheme}://{literal}:{port}", token

    def _resolve_target(self) -> tuple[str, str] | None:
        spec = self.ipc_spec
        if spec and "|" in spec:
            return self._local_target(*spec.split("|", 1))
        try:
            info = read_json(Path(spec) if spec else self.workspace.root / IPC_FILENAME)
            host = "[::1]" if info["host"] == "::1" else info["host"]
            return self._local_target(f"{host}:{info['port']}", info["token"])
        except (LoomCastError, OSError, ValueError, TypeError, KeyError):
            return None

    def _request(self, method: str, path: str, body: dict | None = None, *, timeout: float | None = None) -> dict:
        target = self._resolve_target()
        if target is None:
            raise ConnectionError("No running LoomCast stage IPC endpoint was found")
        base_url, token = target
        url = base_url + path
        data = None
        headers = {"Authorization": f"Bearer {token}", "Connection": "keep-alive", "X-LoomCast-Session": "1"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        # http.client uses the validated loopback address directly. It neither
        # consults system proxies nor follows redirects with our session token.
        conn = None
        try:
            conn = self._connection(target, self.timeout if timeout is None else timeout)
            conn.request(method, path, body=data, headers=headers)
            with conn.getresponse() as response:
                raw = response.read()
                if response.status != 200:
                    try:
                        payload = json.loads(raw)
                    except ValueError:
                        payload = {"error": raw.decode("utf-8", errors="replace")}
                    raise _parse_ipc_error(payload, response.status)
                payload = json.loads(raw)
                if (not response.will_close and response.getheader("Keep-Alive") and
                        response.getheader("Connection", "").lower() == "keep-alive"):
                    self._release(conn, target)
                    conn = None
                return payload
        except (http.client.HTTPException, OSError) as exc:
            # Never replay a POST after an ambiguous write or a lost response.
            raise ConnectionError(f"Cannot connect to the LoomCast stage at {url}. {exc}") from exc
        finally:
            if conn is not None:
                conn.close()

    def is_alive(self) -> bool:
        try:
            resp = self._request("GET", "/health", timeout=0.6)
            return bool(resp.get("ok"))
        except Exception:
            return False

    def stage_get(self, *, include_landmarks: bool = False) -> dict:
        q = "?include_landmarks=1" if include_landmarks else ""
        return self._request("GET", "/stage" + q)["result"]

    def stage_set(self, **kwargs: Any) -> dict:
        return self._request("POST", "/stage/set", kwargs)["result"]

    def stage_adjust(self, delta: dict, *, expected_revision: int | None = None, source: str = "mcp") -> dict:
        return self._request(
            "POST",
            "/stage/adjust",
            {"delta": delta, "expected_revision": expected_revision, "source": source},
        )["result"]

    def stage_export(self, **kwargs: Any) -> dict:
        return self._request("POST", "/stage/export", kwargs, timeout=20.0)["result"]

    def preset_apply(self, name: str, *, expected_revision: int | None = None) -> dict:
        return self._request(
            "POST",
            "/preset/apply",
            {"name": name, "expected_revision": expected_revision},
        )["result"]

    def preset_save(self, **kwargs: Any) -> dict:
        return self._request("POST", "/preset/save", kwargs, timeout=15.0)["result"]

    def launch_ui(self, *, wait_seconds: float = 6.0) -> bool:
        if self.is_alive():
            return True
        from ..desktop import configured_desktop
        exe = configured_desktop()
        if exe is not None:
            cmd = [str(exe)]
        else:
            cmd = [sys.executable, "-X", "utf8", "-m", "loomcast.ui.app"]
        cmd.extend(["--workspace", str(self.workspace.root)])
        kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(cmd, **kwargs)
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if self.is_alive():
                return True
            time.sleep(0.15)
        return False


__all__ = ["IPC_FILENAME", "StageIPCClient", "StageIPCServer"]
