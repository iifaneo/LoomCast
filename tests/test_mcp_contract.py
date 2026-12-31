"""End-to-end MCP contract tests (23 v0.3 tools, 13 resources, 4 prompts, live IPC, Streamable HTTP) and CLI smoke."""
import asyncio
import json
import subprocess
import sys

from mcp.types import ImageContent
import pytest

from loomcast.errors import (
    CONFLICT_OR_EXISTS,
    COUPLING_VIOLATION,
    ILL_CONDITIONED_FIT,
    READONLY_BUILTIN,
    SANDBOX_VIOLATION,
    VALIDATION_ERROR,
    LoomCastError,
)
from loomcast.mcp_server import create_server, create_streamable_http_app, run_streamable_http
from loomcast.stage import StageIPCServer, StageManager
from loomcast.workspace import Workspace


def _parse_tool_result(result):
    """Extract (content_list, is_error) from FastMCP call_tool return shape."""
    # In mcp 1.x, FastMCP.call_tool may return CallToolResult or list[ContentBlock]
    if hasattr(result, "isError") and hasattr(result, "content"):
        return result.content, bool(result.isError)
    if isinstance(result, tuple) and len(result) == 2:
        return result[0], False
    return result, False


def _run_mcp_contract(tmp_path):
    async def scenario():
        ws = Workspace(tmp_path / "ws")
        mcp = create_server(ws)

        tools = await mcp.list_tools()
        tool_names = {t.name for t in tools}
        expected_tools = {
            "stage_get", "stage_set", "stage_adjust", "stage_export",
            "dna_list", "dna_get", "dna_validate", "dna_copy", "dna_patch", "dna_compare", "dna_audit",
            "scene_init", "project_guides", "query_landmarks", "render_guide_preview",
            "preset_list", "preset_save", "preset_apply", "preset_delete",
            "fit_check", "fit_solve", "fit_gaze", "generate_atlas",
        }
        assert tool_names == expected_tools

        resources = await mcp.list_resources()
        templates = await mcp.list_resource_templates()
        res_uris = {str(r.uri) for r in resources} | {str(t.uriTemplate) for t in templates}
        expected_uris = {
            "loomcast://presets/camera-vocabulary",
            "loomcast://presets/user",
            "loomcast://dna/catalog",
            "loomcast://dna/{name}",
            "loomcast://schema/node-fields",
            "loomcast://presets/lenses",
            "loomcast://presets/models",
            "loomcast://presets/guide-styles",
            "loomcast://guides/head-neck-spec",
            "loomcast://guides/fitting-workflow",
            "loomcast://guides/fitting-methodology",
            "loomcast://guides/eye-fitting",
            "loomcast://guides/measurements-and-reports",
        }
        assert res_uris == expected_uris

        guide_uris = {
            "loomcast://guides/head-neck-spec",
            "loomcast://guides/fitting-workflow",
            "loomcast://guides/fitting-methodology",
            "loomcast://guides/eye-fitting",
            "loomcast://guides/measurements-and-reports",
        }
        forbidden_tokens = (
            "paint.ps1", "projects/", "project.json", "dna_local", "Krita", "bridge/",
            "library/README", "books read", "books plate", "Head and hand sketches", "Jaw angle and cheek planes.png",
            "drawing/dna.py", "drawing/lids.py", "drawing/eyes.py", "drawing/aperture.py",
            "drawing/guides/", "drawing/models.py", "drawing/neck.py", "drawing/node_fields.json",
            r"D:\AI-painting", "codex-primary-runtime",
        )
        for uri in expected_uris:
            actual_uri = uri.replace("{name}", "base_female")
            contents = await mcp.read_resource(actual_uri)
            assert contents
            text = contents[0].content
            if uri in guide_uris:
                assert len(text) > 100
                for tok in forbidden_tokens:
                    assert tok not in text, f"Forbidden token {tok!r} found in {uri}"
            else:
                json.loads(text)

        prompts = await mcp.list_prompts()
        prompt_names = {p.name for p in prompts}
        assert prompt_names == {
            "nl_to_camera_stage",
            "calibrate_head_neck_workflow",
            "create_character_guides",
            "audit_dna_change",
        }
        rendered = await mcp.get_prompt("nl_to_camera_stage", {"description": "Low three-quarter view"})
        assert rendered.messages
        cal_prompt = await mcp.get_prompt(
            "calibrate_head_neck_workflow",
            {"character": "StarMist", "view_count": 2, "has_side_view": False},
        )
        assert cal_prompt.messages
        cal_text = cal_prompt.messages[0].content.text
        for uri in guide_uris:
            assert uri in cal_text
        assert "has_side_view=False" in cal_text
        assert "Freeze depth and longitude" in cal_text

        # Tool flow: dna_list -> dna_copy -> dna_patch -> scene_init -> project_guides -> query -> preview
        async def call(name, args=None):
            res = await mcp.call_tool(name, args or {})
            blocks, is_err = _parse_tool_result(res)
            payload = json.loads(blocks[0].text)
            return payload, blocks, is_err

        data, _, err = await call("dna_list")
        assert not err and len(data["items"]) >= 2

        copied, _, err = await call("dna_copy", {"source": "base_female", "dest": "Test character"})
        assert not err and copied["name"] == "Test character"

        got, _, err = await call("dna_get", {"name": "Test character", "keys": ["Head.SideCut"]})
        assert not err
        old_cut = got["nodes"]["Head.SideCut"]

        _, _, err = await call("dna_patch", {
            "name": "Test character",
            "changes": [{"key": "Head.SideCut", "expected_before": old_cut, "after": old_cut * 0.96}],
        })
        assert not err

        scene_res, _, err = await call("scene_init", {"model": "portrait", "lens": "two_point", "width": 800, "height": 1000})
        assert not err
        scene = scene_res["scene"]
        scene["detail_marks"] = ["Eyelids", "Lips"]
        scene["gaze"] = {}

        proj, _, err = await call("project_guides", {
            "dna": "Test character",
            "scene": scene,
            "size": [800, 1000],
            "name": "mcp_demo",
            "formats": ["ir", "svg_layered", "svg_split", "psd", "png"],
        })
        assert not err
        assert set(proj["artifacts"]) >= {"positions", "ir", "svg_layered", "svg_split", "psd", "png"}

        lm, _, err = await call("query_landmarks", {
            "projection_dir": "mcp_demo",
            "parts": ["InnerCanthus", "OuterCanthus"],
            "in_frame_only": True,
        })
        assert not err and lm["matched_anchors"] == 4

        prev, blocks, err = await call("render_guide_preview", {
            "projection_dir": "mcp_demo",
            "inline_image": True,
            "show_legend": True,
        })
        assert not err and prev["bytes"] > 0
        assert any(isinstance(b, ImageContent) and b.mimeType == "image/png" for b in blocks)

        cmp, _, err = await call("dna_compare", {
            "dna_a": "base_female",
            "dna_b": "Test character",
            "scene": scene,
            "size": [800, 1000],
        })
        assert not err and cmp["node_changes"] == ["Head.SideCut"]

        # Presets CRUD
        _, _, err = await call("preset_save", {
            "name": "Low angle test",
            "scope": "camera_only",
            "data": {"camera": {"lens": "low_angle", "yaw": 20}},
            "pinned": True,
        })
        assert not err
        pl, _, err = await call("preset_list", {"pinned_only": True})
        assert not err and len(pl["items"]) == 1
        _, _, err = await call("preset_delete", {"name": "Low angle test"})
        assert not err

        # Structured error verification
        err_ro, _, is_err = await call("dna_patch", {
            "name": "base_female",
            "changes": [{"key": "Head.SideCut", "expected_before": 0.7, "after": 0.72}],
        })
        assert is_err and err_ro["code"] == READONLY_BUILTIN

        err_cf, _, is_err = await call("dna_patch", {
            "name": "Test character",
            "changes": [{"key": "Head.SideCut", "expected_before": 0.123, "after": 0.72}],
        })
        assert is_err and err_cf["code"] == CONFLICT_OR_EXISTS

        err_val, _, is_err = await call("project_guides", {
            "dna": "base_female",
            "scene": scene,
            "size": [800, 1000],
            "name": "bad_fmt",
            "formats": ["unknown_fmt"],
        })
        assert is_err and err_val["code"] == VALIDATION_ERROR

        err_sb, _, is_err = await call("query_landmarks", {"projection_dir": "../outside"})
        assert is_err and err_sb["code"] == SANDBOX_VIOLATION

        # v0.3 Fitting & Atlas tools via MCP
        sample_view = {
            "size": [960, 1200],
            "scene": {
                "version": 1, "model": "portrait", "gaze": {},
                "pose": {"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
                "camera": {"lens": "orthographic", "target": [0, -0.1, 0], "extent": 1.5},
            },
            "observed": {"Glabella": [480, 491, 1.0]},
        }
        fc, _, is_err = await call("fit_check", {"dna": "base_female", "views": [sample_view], "out_name": "mcp_fc"})
        assert not is_err and fc["errors_px"]["observed"]["comparable"] == 1

        err_cp, _, is_err = await call("fit_solve", {
            "dna": "base_female",
            "views": [sample_view],
            "adjust": {"Head.NoseTip[2]": 0.05, "Hair.CrownVolume[1]": 0.04},
            "out_name": "mcp_cp",
        })
        assert is_err and err_cp["code"] == COUPLING_VIOLATION

        err_ill, _, is_err = await call("fit_solve", {
            "dna": "base_female",
            "views": [{**sample_view, "observed": {"NoseTip": [480, 660, 0.5]}}],
            "adjust": {"Head.NoseTip[2]": 0.08},
            "out_name": "mcp_ill",
        })
        assert is_err and err_ill["code"] == ILL_CONDITIONED_FIT

        at, _, is_err = await call("generate_atlas", {"out_name": "mcp_atlas"})
        assert not is_err and at["field_count"] == 95

    asyncio.run(scenario())


def test_mcp_server_full_contract(tmp_path):
    _run_mcp_contract(tmp_path)


def test_mcp_live_ipc_stage_loop(tmp_path):
    ws = Workspace(tmp_path / "live_ws")
    mgr = StageManager()
    ipc = StageIPCServer(ws, mgr).start()

    async def scenario():
        mcp = create_server(ws)

        async def call(name, args=None):
            res = await mcp.call_tool(name, args or {})
            blocks, is_err = _parse_tool_result(res)
            return json.loads(blocks[0].text), is_err

        s0, err = await call("stage_get", {"include_landmarks": True})
        assert not err and s0["stage_mode"] == "live_window"
        assert s0["landmark_count"] > 0

        s1, err = await call("stage_set", {
            "dna": "base_female",
            "view_profile": "eye_study",
            "occlusion_mode": "dim_occluded",
            "expected_revision": s0["revision"],
        })
        assert not err and s1["stage_mode"] == "live_window"
        assert s1["view_profile"] == "eye_study"

        s2, err = await call("stage_adjust", {
            "delta": {"pitch": -12.0, "jaw_angle": 9.0, "focal_mm": 50.0},
            "expected_revision": s1["revision"],
        })
        assert not err and s2["scene"]["camera"]["pitch"] == pytest.approx(-12.0, abs=0.05)

        # Revision conflict check
        bad, is_err = await call("stage_adjust", {
            "delta": {"yaw": 5.0},
            "expected_revision": s0["revision"],
        })
        assert is_err and bad["code"] == CONFLICT_OR_EXISTS

        # Save preset directly from live stage (with auto thumbnail)
        saved, err = await call("preset_save", {"name": "Live preset", "scope": "full", "source": "stage"})
        assert not err and saved["thumbnail_path"] is not None

        # Mutate & apply preset back via MCP
        await call("stage_adjust", {"delta": {"yaw": 30.0}})
        applied, err = await call("preset_apply", {"name": "Live preset"})
        assert not err and applied["scene"]["camera"]["yaw"] == pytest.approx(s2["scene"]["camera"]["yaw"], abs=0.05)

        # Export current live stage
        exp, err = await call("stage_export", {
            "formats": ["svg_layered", "svg_split", "psd", "png"],
            "out_name": "mcp_stage_out",
        })
        assert not err and exp["stage_mode"] == "live_window"
        assert set(exp["artifacts"]) >= {"svg_layered", "svg_split", "psd", "png"}

    try:
        asyncio.run(scenario())
    finally:
        ipc.stop()


def test_cli_smoke(tmp_path):
    ws = tmp_path / "cli_ws"
    r1 = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "loomcast.cli", "dna", "list", "--workspace", str(ws)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    items = json.loads(r1.stdout)
    assert {i["name"] for i in items} >= {"base_female", "base_male"}

    r2 = subprocess.run(
        [
            sys.executable, "-X", "utf8", "-m", "loomcast.cli", "project",
            "--dna", "base_female", "--model", "portrait", "--lens", "two_point",
            "--size", "600", "750", "--name", "cli_demo",
            "--formats", "svg_layered", "svg_split", "psd", "png",
            "--workspace", str(ws),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    proj = json.loads(r2.stdout)
    assert proj["name"] == "cli_demo"
    assert proj["counts"]["strokes"] > 0

    r3 = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "loomcast.cli", "atlas", "--out-name", "cli_atlas", "--workspace", str(ws)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    at = json.loads(r3.stdout)
    assert at["field_count"] == 95

    m_file = tmp_path / "meas.json"
    m_file.write_text(json.dumps({
        "views": [{
            "size": [960, 1200],
            "scene": {
                "version": 1, "model": "portrait", "gaze": {},
                "pose": {"Head": {"position": [0, 0, 0]}, "Neck": {"rotation": [0, 0, 0]}},
                "camera": {"lens": "orthographic", "target": [0, -0.1, 0], "extent": 1.5},
            },
            "observed": {"Glabella": [480, 491, 1.0]},
        }],
    }, ensure_ascii=False), encoding="utf-8")
    r4 = subprocess.run(
        [
            sys.executable, "-X", "utf8", "-m", "loomcast.cli", "fit", "check",
            str(m_file), "--dna", "base_female", "--out-name", "cli_fc", "--workspace", str(ws),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    fc = json.loads(r4.stdout)
    assert fc["errors_px"]["observed"]["comparable"] == 1


def test_streamable_http_loopback_and_auth(tmp_path):
    ws = Workspace(tmp_path / "http_ws")
    with pytest.raises(LoomCastError) as exc:
        run_streamable_http(ws, host="0.0.0.0", port=8765)
    assert exc.value.code == SANDBOX_VIOLATION

    async def asgi_call(app, headers, body_dict=None):
        raw_body = json.dumps(body_dict).encode("utf-8") if body_dict is not None else b""
        sent_status = None
        sent_body = bytearray()
        body_delivered = False
        done = asyncio.Event()

        async def receive():
            nonlocal body_delivered
            if not body_delivered:
                body_delivered = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(msg):
            nonlocal sent_status
            if msg["type"] == "http.response.start":
                sent_status = msg["status"]
            elif msg["type"] == "http.response.body":
                sent_body.extend(msg.get("body", b""))
                if not msg.get("more_body", False):
                    done.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/mcp",
            "raw_path": b"/mcp",
            "query_string": b"",
            "headers": headers,
            "server": ("127.0.0.1", 8765),
            "client": ("127.0.0.1", 55555),
        }
        await app(scope, receive, send)
        return sent_status, bytes(sent_body)

    async def run_check():
        mcp = create_server(ws, host="127.0.0.1", port=8765)
        app = create_streamable_http_app(mcp, token="secret-test-token")

        # Missing token -> 401
        st, _ = await asgi_call(app, [(b"content-type", b"application/json")])
        assert st == 401

        # Wrong token -> 401
        st, _ = await asgi_call(app, [(b"authorization", b"Bearer wrong")])
        assert st == 401

        # Valid token passes Bearer middleware inside Starlette lifespan
        init_payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0.1"},
            },
        }
        async with mcp.session_manager.run():
            st, data = await asgi_call(
                app,
                [
                    (b"authorization", b"Bearer secret-test-token"),
                    (b"host", b"127.0.0.1:8765"),
                    (b"content-type", b"application/json"),
                    (b"accept", b"application/json, text/event-stream"),
                ],
                init_payload,
            )
        assert st == 200
        assert b"LoomCast" in data

    asyncio.run(run_check())


def test_mcp_chinese_uri_decode_and_ipv6_discovery(tmp_path):
    from urllib.parse import quote
    from loomcast.services import dna_copy

    ws = Workspace(tmp_path / "uri_ws")
    dna_copy(ws, "base_female", "StarMist test")
    mcp = create_server(ws)

    # LC-18: percent-encoded Chinese DNA URI decodes once cleanly
    async def check_uri():
        for name in ("base_female", "StarMist test"):
            uri = f"loomcast://dna/{quote(name, safe='')}"
            contents = await mcp.read_resource(uri)
            assert contents
            payload = json.loads(contents[0].content)
            assert payload["character"] == name

    asyncio.run(check_uri())

    # LC-27: IPv6 host formatted with brackets in .mcp_http.json
    from unittest.mock import patch
    captured = {}

    def fake_run(app, host, port, log_level):
        captured["info"] = json.loads((ws.root / ".mcp_http.json").read_text(encoding="utf-8"))

    with patch("uvicorn.run", side_effect=fake_run):
        run_streamable_http(ws, host="::1", port=9876, token="tok")
    assert captured["info"]["url"] == "http://[::1]:9876/mcp"
