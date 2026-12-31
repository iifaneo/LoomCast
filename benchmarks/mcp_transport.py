"""Drive real stdio and authenticated localhost HTTP servers with the MCP SDK."""
import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from loomcast.stage.ipc import StageIPCClient
from loomcast.workspace import Workspace
from portable_ipc import find_window, post, wait_for
from windows import measure
from windows_session import Session


def process_memory(pid):
    return {key: round(float(value), 3) for key, value in measure(pid).items()}


async def exercise(streams, pid, workspace, live):
    async with ClientSession(*streams[:2]) as client:
        info = await client.initialize()
        report = {"protocol": info.protocolVersion, "ready_mib": process_memory(pid)}
        tools = (await client.list_tools()).tools
        resources = (await client.list_resources()).resources
        templates = (await client.list_resource_templates()).resourceTemplates
        prompts = (await client.list_prompts()).prompts
        report.update(tools=len(tools), resources=len(resources)+len(templates), prompts=len(prompts))
        assert (len(tools), len(resources)+len(templates), len(prompts)) == (23, 9, 4)
        for uri in [str(r.uri) for r in resources] + [t.uriTemplate.replace("{name}", "base_female") for t in templates]:
            result = await client.read_resource(uri)
            text = result.contents[0].text
            if uri.endswith("head-neck-spec"):
                assert len(text) > 100
            else:
                json.loads(text)
        assert (await client.get_prompt("nl_to_camera_stage", {"description": "low_angleportrait"})).messages

        async def call(name, error=False, **body):
            result = await client.call_tool(name, body)
            assert bool(result.isError) == error, (name, result)
            return json.loads(result.content[0].text)

        state = await call("stage_get")
        mode = "live_window" if live else "headless"
        assert state["stage_mode"] == mode
        adjusted = await call("stage_adjust", delta={"yaw": 13.75, "jaw_angle": 5.5}, expected_revision=state["revision"])
        assert adjusted["revision"] == state["revision"] + 1
        failure = await call("stage_adjust", error=True, delta={"yaw": 9}, expected_revision=state["revision"])
        assert failure["code"] == "CONFLICT_OR_EXISTS"
        result = await call("stage_get", include_landmarks=True)
        assert result["landmark_count"] > 5 and result["revision"] == adjusted["revision"]
        if live:
            direct = StageIPCClient(workspace, timeout=15).stage_get()
            assert direct["scene"] == result["scene"]
        start = time.perf_counter()
        for _ in range(20):
            answer = await call("stage_adjust", delta={"yaw": -.5})
        assert answer["revision"] == adjusted["revision"] + 20
        report["adjust_20_ms"] = round(1000*(time.perf_counter()-start), 3)
        report["controls_mib"] = process_memory(pid)
        export = await call("stage_export", out_name="Protocol check", formats=["png", "psd", "svg_layered"])
        assert export["stage_mode"] == mode
        for ext in ("png", "psd", "svg"):
            assert (workspace.projections_dir / "Protocol check" / ("guides." + ext)).stat().st_size > 500
        report["export_mib"] = process_memory(pid)
        report["stage_mode"] = mode
        return report


async def stdio(ws, env, live):
    marker = ws.root / "server.pid"
    # Record only the PID. This also works with the venv redirector on Windows.
    wrapper = ("import os,sys,runpy,pathlib; pathlib.Path(sys.argv.pop(1)).write_text(str(os.getpid()));"
               "runpy.run_module('loomcast.mcp_server',run_name='__main__')")
    params = StdioServerParameters(command=sys.executable, args=["-X", "utf8", "-c", wrapper, str(marker),
                                    "--workspace", str(ws.root)], env=env)
    with (ws.root / "stderr.log").open("w", encoding="utf-8") as err:
        async with stdio_client(params, errlog=err) as streams:
            await asyncio.to_thread(wait_for, lambda: marker.exists() and marker.stat().st_size, 30)
            return await exercise(streams, int(marker.read_text()), ws, live)


async def http(ws, env, live):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}/mcp"
    server = await asyncio.to_thread(subprocess.Popen, [sys.executable, "-X", "utf8", "-m", "loomcast.mcp_server", "--workspace", str(ws.root),
                               "--transport", "streamable-http", "--host", "127.0.0.1", "--port", str(port)],
                              env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    job = Session()
    try:
        job.start(server)
        discovery = ws.root / ".mcp_http.json"
        await asyncio.to_thread(wait_for, discovery.is_file, 35)
        params = json.loads(discovery.read_bytes())
        assert params["url"] == url and len(params["token"]) >= 20
        async with httpx.AsyncClient(trust_env=False, timeout=20) as conn:
            for _ in range(150):
                try:
                    first = await conn.post(url, json={})
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(.05)
            else:
                raise TimeoutError("Waiting for the HTTP test server")
            assert first.status_code == 401
            bad = await conn.post(url, headers={"Authorization": "Bearer incorrect"}, json={})
            assert bad.status_code == 401
            conn.headers["Authorization"] = "Bearer " + params["token"]
            async with streamable_http_client(url, http_client=conn) as streams:
                record = await exercise(streams, params["pid"], ws, live)
                record["unauthorized"] = [first.status_code, bad.status_code]
                return record
    finally:
        try:
            if job.running:
                # Include the venv redirector and its child, only in this test job.
                if not job.kernel.TerminateJobObject(job.job, 0):
                    raise OSError("Could not close the isolated MCP job")
            elif server.poll() is None:
                server.terminate()
            server.wait(timeout=10)
        finally:
            job.close()


@contextmanager
def desktop(ws, exe):
    if exe is None:
        yield
        return
    proc = subprocess.Popen([str(exe), "--workspace", str(ws.root), "--offscreen-stage"])
    try:
        hwnd = wait_for(lambda: find_window(proc.pid), 20)
        wait_for(StageIPCClient(ws).is_alive, 15)
        yield
        post(hwnd, 0x10)
        assert proc.wait(timeout=12) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


async def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, default=Path("src"))
    cli.add_argument("--exe", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    env = {"PYTHONPATH": str(args.source.resolve(strict=True)), "PYTHONUTF8": "1", "NO_PROXY": "localhost,127.0.0.1"}
    # The transport owns bearer discovery. Never reuse a developer's active session.
    allowed = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "WINDIR")
    env.update({key: os.environ[key] for key in allowed if key in os.environ})
    rows = {}
    for exe in ([None, args.exe.resolve(strict=True)] if args.exe else [None]):
        for name, run in (("stdio", stdio), ("http", http)):
            with tempfile.TemporaryDirectory(prefix="lc-transport-", dir=args.out.parent) as tmp:
                ws = Workspace(tmp)
                key = name + ("_live" if exe else "_headless")
                with desktop(ws, exe):
                    rows[key] = await asyncio.wait_for(run(ws, env, exe is not None), timeout=100)
                args.out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
                print(key, rows[key], flush=True)


if __name__ == "__main__":
    asyncio.run(main())
