"""LoomCast MCP Server (23 tools, 13 resources, 4 prompts, stdio + loopback Streamable HTTP)."""
import argparse
import base64
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
from typing import Any
from urllib.parse import unquote

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, ImageContent, TextContent

from .core.details import GROUPS as DETAIL_GROUPS, available as available_details
from .core.dna import FIELDS as NODE_FIELDS, builtin_catalog
from .core.guide_styles import GUIDE_LAYERS, OCCLUSION_MODES, VIEW_PROFILES, load_guide_styles
from .core.models import KINDS as MODEL_KINDS
from .core.scene import FRAMES
from .core.space import ANGLES
from .core.validation import read_json, write_json
from .errors import SANDBOX_VIOLATION, VALIDATION_ERROR, LoomCastError
from .services import (
    dna_audit,
    dna_compare,
    dna_copy,
    dna_get,
    dna_list,
    dna_patch,
    dna_validate,
    fit_check,
    fit_gaze,
    fit_solve,
    generate_atlas,
    preset_delete,
    preset_get,
    preset_list,
    preset_save,
    project_guides,
    query_landmarks,
    render_guide_preview,
    resolve_dna,
    scene_init,
)
from .stage import StageIPCClient, StageManager
from .workspace import Workspace, default_workspace

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
SKILL_DIR = ASSETS_DIR / "skills" / "fit-head-neck-dna"
LOOPBACK_HOSTS = frozenset(("127.0.0.1", "localhost", "::1"))


def _json_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _ok(payload: Any) -> CallToolResult:
    return CallToolResult(
        isError=False,
        content=[TextContent(type="text", text=_json_text(payload))],
    )


def _err(exc: Exception) -> CallToolResult:
    if isinstance(exc, LoomCastError):
        body = exc.to_dict()
    else:
        body = LoomCastError(VALIDATION_ERROR, str(exc)).to_dict()
    return CallToolResult(
        isError=True,
        content=[TextContent(type="text", text=_json_text(body))],
    )


def create_server(
    workspace: Workspace,
    *,
    stage_ipc: str | None = None,
    stage_manager: StageManager | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> FastMCP:
    """Create a configured FastMCP server bound to the given Workspace sandbox."""
    mcp = FastMCP("LoomCast", host=host, port=port)
    ipc_client = StageIPCClient(workspace, ipc_spec=stage_ipc)
    fallback_stage = stage_manager if stage_manager is not None else StageManager()

    def _use_live_ipc(*, auto_launch: bool = False) -> bool:
        if ipc_client.is_alive():
            return True
        if auto_launch:
            return ipc_client.launch_ui()
        return False

    # ── Tools: Stage Live Link (4) ────────────────────────────────────────

    @mcp.tool(name="stage_get")
    def tool_stage_get(include_landmarks: bool = False) -> CallToolResult:
        """Read the current camera, pose, layers and revision from the floating stage or headless session."""
        try:
            if _use_live_ipc():
                res = ipc_client.stage_get(include_landmarks=include_landmarks)
                res["stage_mode"] = "live_window"
            else:
                res = fallback_stage.snapshot(workspace, include_landmarks=include_landmarks)
                res["stage_mode"] = "headless"
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="stage_set")
    def tool_stage_set(
        dna: str | None = None,
        scene: dict[str, Any] | None = None,
        size: list[int] | None = None,
        lock_subject_size: bool | None = None,
        view_profile: str | None = None,
        layer_visibility: dict[str, bool] | None = None,
        pen_visibility: dict[str, bool] | None = None,
        layer_opacity: dict[str, float] | None = None,
        occlusion_mode: str | None = None,
        stroke_scale: float | None = None,
        expected_revision: int | None = None,
        auto_launch: bool = False,
    ) -> CallToolResult:
        """Apply an exact scene, DNA archive and display settings to the live stage. Use expected_revision to detect concurrent changes."""
        try:
            kwargs = dict(
                dna=dna,
                scene=scene,
                size=size,
                lock_subject_size=lock_subject_size,
                view_profile=view_profile,
                layer_visibility=layer_visibility,
                pen_visibility=pen_visibility,
                layer_opacity=layer_opacity,
                occlusion_mode=occlusion_mode,
                stroke_scale=stroke_scale,
                expected_revision=expected_revision,
                source="mcp",
            )
            if _use_live_ipc(auto_launch=auto_launch):
                res = ipc_client.stage_set(**kwargs)
                res["stage_mode"] = "live_window"
            else:
                res = fallback_stage.set_state(workspace, **kwargs)
                res["stage_mode"] = "headless"
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="stage_adjust")
    def tool_stage_adjust(
        delta: dict[str, Any],
        expected_revision: int | None = None,
    ) -> CallToolResult:
        """Adjust the current camera, framing, expression, gaze, layers or profile by relative increments."""
        try:
            if _use_live_ipc():
                res = ipc_client.stage_adjust(delta, expected_revision=expected_revision, source="mcp")
                res["stage_mode"] = "live_window"
            else:
                res = fallback_stage.adjust(workspace, delta, expected_revision=expected_revision, source="mcp")
                res["stage_mode"] = "headless"
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="stage_export")
    def tool_stage_export(
        formats: list[str] = ["svg_layered", "svg_split", "psd", "png"],
        out_name: str = "stage_export",
        scale: int = 1,
        transparent: bool = True,
        copy_to_clipboard: bool = False,
    ) -> CallToolResult:
        """Export the current stage with its layer visibility, nine pen switches, opacity and occlusion mode. Optionally copy to the clipboard."""
        try:
            if _use_live_ipc():
                res = ipc_client.stage_export(
                    formats=formats,
                    out_name=out_name,
                    scale=scale,
                    transparent=transparent,
                    copy_to_clipboard=copy_to_clipboard,
                )
                res["stage_mode"] = "live_window"
            else:
                res = fallback_stage.export_current(
                    workspace,
                    formats=formats,
                    out_name=out_name,
                    scale=scale,
                    transparent=transparent,
                    copy_to_clipboard=copy_to_clipboard,
                )
                res["stage_mode"] = "headless"
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    # ── Tools: DNA (7) ────────────────────────────────────────────────────

    @mcp.tool(name="dna_list")
    def tool_dna_list(source: str = "all") -> CallToolResult:
        """List built-in read-only templates and workspace DNA archives."""
        try:
            return _ok({"items": dna_list(workspace, source=source)})
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_get")
    def tool_dna_get(
        name: str,
        prefix: str | None = None,
        keys: list[str] | None = None,
    ) -> CallToolResult:
        """Read character metadata and filter DNA nodes by prefix or keys."""
        try:
            return _ok(dna_get(workspace, name, prefix=prefix, keys=keys))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_validate")
    def tool_dna_validate(
        name: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> CallToolResult:
        """Validate a named or inline DNA archive and report any legacy conversions."""
        try:
            return _ok(dna_validate(workspace, name=name, data=data))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_copy")
    def tool_dna_copy(
        source: str,
        dest: str,
        description: str | None = None,
    ) -> CallToolResult:
        """Create a writable copy of a template or workspace archive with calibration reset to uncalibrated."""
        try:
            return _ok(dna_copy(workspace, source, dest, description=description))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_patch")
    def tool_dna_patch(
        name: str,
        changes: list[dict[str, Any]],
        calibration: str | None = None,
        references: list[str] | None = None,
        description: str | None = None,
    ) -> CallToolResult:
        """Validate all constraints and atomically patch workspace DNA using expected_before for conflict detection."""
        try:
            res = dna_patch(
                workspace,
                name,
                changes,
                calibration=calibration,
                references=references,
                description=description,
            )
            if _use_live_ipc():
                try:
                    cur = ipc_client.stage_get()
                    if cur.get("dna") == res["name"]:
                        ipc_client.stage_set(dna=res["name"], source="mcp")
                except Exception:
                    pass
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_compare")
    def tool_dna_compare(
        dna_a: str,
        dna_b: str,
        scene: dict[str, Any],
        size: list[int],
        parts: list[str] | None = None,
        lens: str | None = None,
    ) -> CallToolResult:
        """Compare two archives in an identical scene. Return node differences and anchor shifts ordered by shift_px."""
        try:
            return _ok(
                dna_compare(workspace, dna_a, dna_b, scene, size, parts=parts, lens=lens)
            )
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_audit")
    async def tool_dna_audit(
        name: str,
        include_details: bool = False,
        models: list[str] | None = None,
        ctx: Context | None = None,
    ) -> CallToolResult:
        """Perturb each DNA field within its valid range to find unread or unresponsive fields."""
        try:
            def _progress(done: int, total: int, key: str) -> None:
                if ctx is not None and hasattr(ctx, "info") and done % 40 == 0:
                    pass  # Keep synchronous core audit non-blocking.

            result = dna_audit(
                workspace,
                name,
                include_details=include_details,
                models=models,
                progress_callback=_progress,
            )
            if ctx is not None:
                try:
                    await ctx.report_progress(result["fields"], result["fields"])
                except Exception:
                    pass
            return _ok(result)
        except Exception as exc:
            return _err(exc)

    # ── Tools: Headless Projection (4) ────────────────────────────────────

    @mcp.tool(name="scene_init")
    def tool_scene_init(
        model: str,
        lens: str,
        width: int = 960,
        height: int = 1200,
        output_path: str | None = None,
    ) -> CallToolResult:
        """Create a valid default scene.json for a model and lens preset."""
        try:
            return _ok(
                scene_init(
                    model,
                    lens,
                    width=width,
                    height=height,
                    output_path=output_path,
                    workspace=workspace,
                )
            )
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="project_guides")
    def tool_project_guides(
        dna: str,
        scene: dict[str, Any],
        size: list[int],
        name: str,
        formats: list[str] = ["ir", "svg_layered", "svg_split", "psd", "png"],
        view_profile: str | None = None,
        pen_visibility: dict[str, bool] | None = None,
        layer_visibility: dict[str, bool] | None = None,
        layer_opacity: dict[str, float] | None = None,
        stroke_scale: float = 1.0,
        occlusion_mode: str = "full",
        measure_visibility: bool = False,
        lens_override: str | None = None,
        scale: int = 1,
        transparent: bool = True,
    ) -> CallToolResult:
        """Project 3D drawing guides without a UI. Export IR, layered or split SVG, layered RGBA PSD and transparent PNG."""
        try:
            return _ok(
                project_guides(
                    workspace,
                    dna,
                    scene,
                    size,
                    name,
                    formats=formats,
                    view_profile=view_profile,
                    pen_visibility=pen_visibility,
                    layer_visibility=layer_visibility,
                    layer_opacity=layer_opacity,
                    stroke_scale=stroke_scale,
                    occlusion_mode=occlusion_mode,
                    measure_visibility=measure_visibility,
                    lens_override=lens_override,
                    scale=scale,
                    transparent=transparent,
                )
            )
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="query_landmarks")
    def tool_query_landmarks(
        projection_dir: str,
        parts: list[str] | None = None,
        groups: list[str] | None = None,
        in_frame_only: bool = False,
        include_paths: bool = False,
    ) -> CallToolResult:
        """Read anchor coordinates, depth and occlusion from a projection. Filter by part, group or frame visibility."""
        try:
            return _ok(
                query_landmarks(
                    workspace,
                    projection_dir,
                    parts=parts,
                    groups=groups,
                    in_frame_only=in_frame_only,
                    include_paths=include_paths,
                )
            )
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="render_guide_preview")
    def tool_render_guide_preview(
        projection_dir: str,
        layers: list[str] | None = None,
        view_profile: str | None = None,
        pen_visibility: dict[str, bool] | None = None,
        transparent: bool = True,
        box: list[float] | None = None,
        zoom: float | None = None,
        show_labels: bool = False,
        show_legend: bool = False,
        inline_image: bool = False,
        out_name: str | None = None,
    ) -> CallToolResult:
        """Render a preview or vector close-up and optionally return inline PNG ImageContent."""
        try:
            res = render_guide_preview(
                workspace,
                projection_dir,
                layers=layers,
                view_profile=view_profile,
                pen_visibility=pen_visibility,
                transparent=transparent,
                box=box,
                zoom=zoom,
                show_labels=show_labels,
                show_legend=show_legend,
                inline_image=inline_image,
                out_name=out_name,
            )
            png_bytes = res.pop("_png_bytes", None)
            contents: list[TextContent | ImageContent] = [
                TextContent(type="text", text=_json_text(res))
            ]
            if png_bytes is not None:
                contents.append(
                    ImageContent(
                        type="image",
                        data=base64.b64encode(png_bytes).decode("ascii"),
                        mimeType="image/png",
                    )
                )
            return CallToolResult(isError=False, content=contents)
        except Exception as exc:
            return _err(exc)

    # ── Tools: User Presets (4 in v0.2) ───────────────────────────────────

    @mcp.tool(name="preset_list")
    def tool_preset_list(
        scope: str = "all",
        pinned_only: bool = False,
    ) -> CallToolResult:
        """List saved camera, pose and full presets in the workspace."""
        try:
            return _ok({"items": preset_list(workspace, scope=scope, pinned_only=pinned_only)})
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="preset_save")
    def tool_preset_save(
        name: str,
        scope: str,
        data: dict[str, Any] | None = None,
        overwrite: bool = False,
        description: str | None = None,
        pinned: bool | None = None,
        source: str = "stage",
    ) -> CallToolResult:
        """Save a camera, pose or full preset under presets/. Omit data to capture the stage and generate a thumbnail."""
        try:
            if data is not None or source == "scene":
                if data is None:
                    raise LoomCastError(VALIDATION_ERROR, "Supply data when source='scene'")
                res = preset_save(
                    workspace,
                    name,
                    scope,
                    data,
                    overwrite=overwrite,
                    description=description,
                    pinned=pinned,
                )
            elif _use_live_ipc():
                res = ipc_client.preset_save(
                    name=name,
                    scope=scope,
                    overwrite=overwrite,
                    description=description,
                    pinned=pinned,
                )
            else:
                extracted = fallback_stage.extract_preset_data(scope)
                thumb = fallback_stage.render_thumbnail_bytes(workspace)
                res = preset_save(
                    workspace,
                    name,
                    scope,
                    extracted,
                    overwrite=overwrite,
                    description=description,
                    pinned=pinned,
                    thumbnail_bytes=thumb,
                )
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="preset_apply")
    def tool_preset_apply(
        name: str,
        expected_revision: int | None = None,
    ) -> CallToolResult:
        """Apply a saved preset to the live stage or headless session and return the new revision."""
        try:
            if _use_live_ipc():
                res = ipc_client.preset_apply(name, expected_revision=expected_revision)
                res["stage_mode"] = "live_window"
            else:
                record = preset_get(workspace, name)
                res = fallback_stage.apply_preset(workspace, record, expected_revision=expected_revision, source="preset")
                res["stage_mode"] = "headless"
            return _ok(res)
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="preset_delete")
    def tool_preset_delete(name: str) -> CallToolResult:
        """Delete a workspace preset and its thumbnail."""
        try:
            return _ok(preset_delete(workspace, name))
        except Exception as exc:
            return _err(exc)

    # ── Tools: Multi-View Fitting & Atlas (4 in v0.3 -> 23 total) ─────────

    @mcp.tool(name="fit_check")
    def tool_fit_check(
        dna: str,
        views: list[dict[str, Any]],
        out_name: str,
        render_overlay: bool = False,
    ) -> CallToolResult:
        """Check baseline alignment, four error groups, occlusions and hair thickness. Ignore adjust and fit_gaze."""
        try:
            return _ok(fit_check(workspace, dna, views, out_name, render_overlay=render_overlay))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="fit_solve")
    def tool_fit_solve(
        dna: str,
        views: list[dict[str, Any]],
        adjust: dict[str, float],
        out_name: str,
        render_overlay: bool = False,
    ) -> CallToolResult:
        """Fit multiple views in six stages with coupling safeguards. Return a report and overlays without modifying DNA."""
        try:
            return _ok(fit_solve(workspace, dna, views, adjust, out_name, render_overlay=render_overlay))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="fit_gaze")
    def tool_fit_gaze(
        dna: str,
        views: list[dict[str, Any]],
        out_name: str,
        distance: float | None = None,
        vergence: bool | None = None,
        render_overlay: bool = False,
    ) -> CallToolResult:
        """Hold eye geometry fixed and infer scene.gaze.target and iris normals from measured iris centers in each view."""
        try:
            return _ok(
                fit_gaze(
                    workspace,
                    dna,
                    views,
                    out_name,
                    distance=distance,
                    vergence=vergence,
                    render_overlay=render_overlay,
                )
            )
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="generate_atlas")
    def tool_generate_atlas(
        dna_primary: str | None = None,
        dna_compare: str | None = None,
        out_name: str = "head_neck_atlas",
    ) -> CallToolResult:
        """Generate a self-contained offline HTML atlas. The default comparison uses base_female and base_male."""
        try:
            return _ok(
                generate_atlas(
                    workspace,
                    dna_primary=dna_primary,
                    dna_compare=dna_compare,
                    out_name=out_name,
                )
            )
        except Exception as exc:
            return _err(exc)

    # ── Resources (13) ────────────────────────────────────────────────────

    @mcp.resource("loomcast://presets/camera-vocabulary", mime_type="application/json")
    def res_camera_vocabulary() -> str:
        return _json_text(read_json(ASSETS_DIR / "schema" / "camera_vocabulary.json"))

    @mcp.resource("loomcast://presets/user", mime_type="application/json")
    def res_user_presets() -> str:
        return _json_text({"items": preset_list(workspace)})

    @mcp.resource("loomcast://dna/catalog", mime_type="application/json")
    def res_dna_catalog() -> str:
        return _json_text({"builtin": builtin_catalog(), "items": dna_list(workspace)})

    @mcp.resource("loomcast://dna/{name}", mime_type="application/json")
    def res_dna_detail(name: str) -> str:
        # Decode URI percent-encoding exactly once before slug/sandbox validation.
        decoded = unquote(name)
        data, _ = resolve_dna(workspace, decoded)
        return _json_text(data)

    @mcp.resource("loomcast://schema/node-fields", mime_type="application/json")
    def res_node_fields() -> str:
        return _json_text(NODE_FIELDS)

    @mcp.resource("loomcast://presets/lenses", mime_type="application/json")
    def res_lenses() -> str:
        lenses = {}
        for lens_name, (yaw, pitch) in ANGLES.items():
            kind = "orthographic" if lens_name in ("orthographic", "isometric") else "fisheye" if lens_name == "fisheye" else "perspective"
            default_fov = {"fisheye": 118, "wide": 78, "telephoto": 16}.get(lens_name, 34)
            lenses[lens_name] = {
                "type": kind,
                "yaw": yaw,
                "pitch": pitch,
                "fov_y": None if kind == "orthographic" else default_fov,
            }
        return _json_text(lenses)

    @mcp.resource("loomcast://presets/models", mime_type="application/json")
    def res_models() -> str:
        models = {}
        for kind in MODEL_KINDS:
            root_bone, target, extent = FRAMES[kind]
            models[kind] = {
                "root": root_bone,
                "default_target": target,
                "default_extent": extent,
                "detail_groups": available_details(kind),
            }
        return _json_text({"models": models, "all_detail_groups": list(DETAIL_GROUPS)})

    @mcp.resource("loomcast://presets/guide-styles", mime_type="application/json")
    def res_guide_styles() -> str:
        payload = load_guide_styles()
        payload["occlusion_modes"] = list(OCCLUSION_MODES)
        payload["layer_order"] = list(GUIDE_LAYERS)
        payload["view_profile_names"] = list(VIEW_PROFILES)
        return _json_text(payload)

    @mcp.resource("loomcast://guides/head-neck-spec", mime_type="text/markdown")
    def res_head_neck_spec() -> str:
        return (SKILL_DIR / "references" / "landmarks.md").read_text(encoding="utf-8")

    @mcp.resource("loomcast://guides/fitting-workflow", mime_type="text/markdown")
    def res_fitting_workflow() -> str:
        return (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")

    @mcp.resource("loomcast://guides/fitting-methodology", mime_type="text/markdown")
    def res_fitting_methodology() -> str:
        return (SKILL_DIR / "references" / "fitting.md").read_text(encoding="utf-8")

    @mcp.resource("loomcast://guides/eye-fitting", mime_type="text/markdown")
    def res_eye_fitting() -> str:
        return (SKILL_DIR / "references" / "eyes.md").read_text(encoding="utf-8")

    @mcp.resource("loomcast://guides/measurements-and-reports", mime_type="text/markdown")
    def res_measurements_and_reports() -> str:
        return (SKILL_DIR / "references" / "measurements.md").read_text(encoding="utf-8")

    # ── Prompts (4) ───────────────────────────────────────────────────────

    @mcp.prompt(name="nl_to_camera_stage")
    def prompt_nl_to_camera_stage(
        description: str,
        character: str = "base_female",
        preserve_current: bool = False,
    ) -> str:
        return (
            "Read `loomcast://presets/camera-vocabulary` and `loomcast://presets/lenses`. "
            f"Translate this composition request into camera and pose parameters.\n\n“{description}”\n\n"
            f"- Character DNA · {character}\n"
            f"- Preserve manual camera adjustments · {preserve_current}\n"
            "- If `preserve_current=True`, call `stage_get` for the current state and `revision`, "
            "then apply relative changes with `stage_adjust(delta=..., expected_revision=...)`.\n"
            "- Use `stage_set` for a complete composition or `preset_apply` for a saved preset. "
            "Use `scene_init` and `project_guides` for headless batches."
        )

    @mcp.prompt(name="calibrate_head_neck_workflow")
    def prompt_calibrate_head_neck_workflow(
        character: str,
        view_count: int = 3,
        has_side_view: bool = True,
    ) -> str:
        side_note = (
            "- Use the front view for width and height and the profile for depth and longitude. Check `Head.JawAngle[0/2]`, `Head.NoseTip[2]`, `Head.RearDepthRatio` and `Eye.RecessionRatio`."
            if has_side_view
            else (
                "- **No profile (`has_side_view=False`)**. Freeze depth and longitude, including `Head.JawAngle[0]`, `Head.NoseTip[2]`, `Head.RearDepthRatio`, `Eye.RecessionRatio` and `Eye.OuterCanthusDepthRatio`. "
                "Keep template values and mark unobserved directions as estimated or unobserved in the conclusions."
            )
        )
        return (
            f"Calibrate head and neck DNA for the workspace copy “{character}” using {view_count} views. "
            f"Profile available · {has_side_view}.\n\n"
            "Read all five LoomCast resources before measuring or solving.\n"
            "- `loomcast://guides/fitting-workflow` covers the workflow and seven coupling safeguards.\n"
            "- `loomcast://guides/head-neck-spec` identifies each landmark.\n"
            "- `loomcast://guides/fitting-methodology` covers registration, hair thickness, jaw angle and acceptance criteria.\n"
            "- `loomcast://guides/eye-fitting` covers eye controls, 3D canthus distance `W`, gaze and eyelid passes.\n"
            "- `loomcast://guides/measurements-and-reports` covers section samples, `crown` intervals, `report.json` and overlays.\n\n"
            f"{side_note}\n\n"
            "Follow this order.\n"
            "1. Use `dna_copy` to copy `base_female` or `base_male` into the workspace. Use `dna_validate` to identify legacy archives. Keep built-in templates read-only.\n"
            "2. Run `fit_check` for a read-only baseline. For reference images, allow the directory and set `render_overlay=True`. Check registration, occlusion exclusions and hair thickness.\n"
            "3. Use separate `fit_solve` and `fit_gaze` passes in this order.\n"
            "   - Fit the bare skull before jaw, nose, lips, chin, ears and neck. Use a soft `crown` constraint with `basis` and `sigma_px` only with independent evidence. Measure `HeadSection` and `NeckSection` in level orthographic views of the corresponding form.\n"
            "   - Fit `Head.InnerCanthus`/`Head.OuterCanthus` → `Eye.OuterCanthusDepthRatio` → `Head.EyeSocket` → `Eye.RadiusRatio`/`Eye.RecessionRatio` → per-view `fit_gaze` (2 or 3 degrees of freedom) → `Eye.IrisSolidAngle` → `Eye.ClosedPlaneAngle` → `Eye.UpperLidPlaneAngle`/`Eye.LowerLidPlaneAngle` → `Eye.UpperLidFollowRatio`/`Eye.LowerLidFollowRatio` → `Eye.LidCrease`.\n"
            "   - Fit `Hair.*` separately after confirming the bare skull and facial features.\n"
            "4. Observe all seven safeguards. Separate bare head and `Hair.*`. Freeze `Head.Crown` during a `crown` height trial. Separate `Head.EyeSocket` and globe geometry. "
            "Separate `Eye.OuterCanthusDepthRatio` from both canthi, socket and globe. Separate each follow ratio from its neutral lid angle. Separate `Eye.LidCrease` from the upper lid angle and follow ratio. "
            "Exclude `fit_gaze` views from socket and globe fitting.\n"
            "5. Review `eye_calibration.width_changed` (a change in `W`), `errors_px.check` (holdouts), `visibility_changed`, `limits_reached` and `view-*.png` overlays before writing.\n"
            "6. Apply `suggested_patches` only to the approved copy via `dna_patch` with `expected_before`. "
            "Repeat `fit_check` with a new `out_name`, then run `dna_compare` and `dna_audit`. Confirm `unverified` is empty. Optionally call `generate_atlas`."
        )

    @mcp.prompt(name="create_character_guides")
    def prompt_create_character_guides(
        character: str = "base_female",
        model: str = "portrait",
        lens: str = "two_point",
        purpose: str = "Sketch reference",
    ) -> str:
        return (
            f"Create guides for {character} using the {model} model and {lens} lens for {purpose}.\n"
            "1. Call `scene_init` for a valid default scene.\n"
            "2. Call `project_guides` to export `ir`, `svg_layered`, `svg_split`, `psd` and `png` together.\n"
            "3. Review framing and readability with `render_guide_preview(inline_image=True, show_legend=True)`.\n"
            "4. For three vector layers in Clip Studio Paint, drag all `layers/*.svg` files together. Open `guides.psd` for three switchable layers in Photoshop, Procreate or Krita. Open `guides.svg` in Illustrator, Affinity, Inkscape or Figma. Krita 5.3.4.1 opens the combined SVG as one vector layer."
        )

    @mcp.prompt(name="audit_dna_change")
    def prompt_audit_dna_change(
        before_dna: str,
        after_dna: str,
        focus_parts: str = "Eye,Nose,Jaw",
    ) -> str:
        return (
            f"Compare `{before_dna}` with `{after_dna}`. Focus on {focus_parts}.\n"
            "1. Call `scene_init` to establish an identical baseline scene.\n"
            "2. Call `dna_compare` for changed nodes and anchor displacements ordered by `shift_px`.\n"
            f"3. Call `dna_audit(name='{after_dna}')` and confirm that `unverified` is empty."
        )

    return mcp


class _BearerTokenASGIApp:
    """ASGI middleware requiring Authorization: Bearer <token> for HTTP requests."""

    def __init__(self, app, token: str):
        self._app = app
        self._expected = f"Bearer {token}"

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        auth = ""
        for k, v in scope.get("headers", ()):
            if k.lower() == b"authorization":
                auth = v.decode("latin-1")
                break
        if not hmac.compare_digest(auth, self._expected):
            body = json.dumps({"error": "Unauthorized"}).encode("utf-8")
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            })
            await send({"type": "http.response.body", "body": body})
            return
        await self._app(scope, receive, send)


def create_streamable_http_app(mcp: FastMCP, *, token: str):
    """Wrap FastMCP's Streamable HTTP ASGI app with constant-time Bearer token authentication."""
    if not token:
        raise LoomCastError(VALIDATION_ERROR, "Streamable HTTP requires a nonempty Bearer token")
    return _BearerTokenASGIApp(mcp.streamable_http_app(), token)


def run_streamable_http(
    workspace: Workspace,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    token: str | None = None,
    stage_ipc: str | None = None,
) -> int:
    """Serve LoomCast MCP over loopback-only Streamable HTTP with Bearer token auth."""
    if host not in LOOPBACK_HOSTS:
        raise LoomCastError(
            SANDBOX_VIOLATION,
            f"Streamable HTTP requires a loopback address. Rejected {host!r}",
            hint="Use 127.0.0.1, localhost or ::1 for --host.",
        )
    import uvicorn

    auth_token = token.strip() if isinstance(token, str) and token.strip() else secrets.token_urlsafe(32)
    mcp = create_server(workspace, stage_ipc=stage_ipc, host=host, port=port)
    app = create_streamable_http_app(mcp, token=auth_token)
    url_host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    url = f"http://{url_host}:{port}/mcp"
    info_path = workspace.safe_path(".mcp_http.json")
    write_json(info_path, {"url": url, "token": auth_token, "pid": os.getpid()})
    print(f"LoomCast Streamable HTTP MCP ready: {url} (token saved to {info_path})", file=sys.stderr)
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        info_path.unlink(missing_ok=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LoomCast MCP Server (stdio / loopback Streamable HTTP)")
    parser.add_argument(
        "--workspace",
        default=default_workspace(),
        help="Writable workspace root. Defaults to LOOMCAST_WORKSPACE or the user data directory",
    )
    parser.add_argument(
        "--allow-ref-dir",
        action="append",
        default=[],
        help="Read-only reference directory. Repeat for multiple directories",
    )
    parser.add_argument(
        "--stage-ipc",
        default=os.environ.get("LOOMCAST_STAGE_IPC"),
        help="Local IPC URL or discovery file for a running stage. Defaults to .stage_ipc.json in the workspace",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="Transport protocol. Defaults to stdio",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Loopback address for Streamable HTTP")
    parser.add_argument("--port", type=int, default=8765, help="Listening port for Streamable HTTP")
    parser.add_argument("--token", default=os.environ.get("LOOMCAST_MCP_TOKEN"), help="Streamable HTTP Bearer token. A random token is generated if omitted")
    args = parser.parse_args(argv)
    ws = Workspace(args.workspace, allow_ref_dirs=args.allow_ref_dir)
    if args.transport == "streamable-http":
        return run_streamable_http(ws, host=args.host, port=args.port, token=args.token, stage_ipc=args.stage_ipc)
    server = create_server(ws, stage_ipc=args.stage_ipc)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
