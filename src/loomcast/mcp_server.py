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
        """读取当前 PureRef 悬浮窗（或无头会话）的精确镜头、姿态、图层与 revision 状态。"""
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
        """将精确场景、DNA 与显示设置实时推送到 PureRef 悬浮窗（支持 expected_revision 乐观锁）。"""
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
        """基于当前窗口状态叠加相对增量（角度/焦距/景别/表情/视线/图层/预设），适合连续微调对话。"""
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
        """按当前窗口精确状态（含图层显隐、12 笔开关、不透明度与遮挡模式）导出文件并可选写入剪贴板。"""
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
        """列出内置只读基准与工作区中的人物 DNA 档案摘要。"""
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
        """读取指定人物 DNA 的元数据与按 prefix/keys 筛选后的节点子集。"""
        try:
            return _ok(dna_get(workspace, name, prefix=prefix, keys=keys))
        except Exception as exc:
            return _err(exc)

    @mcp.tool(name="dna_validate")
    def tool_dna_validate(
        name: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> CallToolResult:
        """校验指定名称或内联 JSON 的 DNA 约束合法性及旧字段兼容迁移提醒。"""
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
        """从内置基准或工作区档案复制可写副本（calibration 重置为未校准）。"""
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
        """携带 expected_before 乐观锁并经全约束校验后，原子更新工作区 DNA 副本。"""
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
        """在完全一致的场景下对比两份 DNA 的节点差异与按 shift_px 排序的锚点偏移。"""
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
        """逐字段施加有效微扰，验证 DNA 无未响应或未读取字段。"""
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
        """生成指定模型与镜头预设的合法默认 scene.json。"""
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
        """无头编译三维辅助线并导出 IR / 分层 SVG / 拆分 SVG / 分层 RGBA PSD / 透明 PNG。"""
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
        """从已生成投影目录按部件/分组/画框过滤锚点坐标、深度与遮挡状态。"""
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
        """渲染辅助线预览或局部矢量放大图，可选内联返回 PNG ImageContent。"""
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
        """列出工作区已保存的镜头/姿态/完整预设列表。"""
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
        """保存镜头/姿态/完整预设至工作区 presets/ 目录（data 省略时从当前窗口抽取并自动生成缩略图）。"""
        try:
            if data is not None or source == "scene":
                if data is None:
                    raise LoomCastError(VALIDATION_ERROR, "source='scene' 时须提供 data 参数")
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
        """将工作区中指定预设应用到 PureRef 悬浮窗（或无头会话）并返回最新 revision。"""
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
        """删除工作区指定预设及其缩略图。"""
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
        """只读基准核查：忽略 adjust/fit_gaze，输出四组误差统计、遮挡排除与发厚检查。"""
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
        """执行 6 阶段防耦合多视角 DNA 拟合求解并输出报告与叠图（绝不自动改写 DNA）。"""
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
        """固定 DNA 眼球参数，逐图从实测虹膜心反解 scene.gaze.target 与虹膜法向。"""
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
        """生成离线单文件交互式 HTML 头颈定位图谱（默认对照基础女与基础男）。"""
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
            kind = "orthographic" if lens_name in ("平行", "等距") else "fisheye" if lens_name == "鱼眼" else "perspective"
            default_fov = {"鱼眼": 118, "广角": 78, "长焦": 16}.get(lens_name, 34)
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
        character: str = "基础女",
        preserve_current: bool = False,
    ) -> str:
        return (
            "请先读取资源 `loomcast://presets/camera-vocabulary` 与 `loomcast://presets/lenses`，"
            f"将以下口语化构图描述转换为精确镜头与姿态参数：\n\n「{description}」\n\n"
            f"- 角色 DNA：{character}\n"
            f"- 保留当前手动微调视角：{preserve_current}\n"
            "- 如 `preserve_current=True`，先调用 `stage_get` 读取当前窗口状态与 `revision`，"
            "再调用 `stage_adjust(delta=..., expected_revision=...)` 叠加相对增量。\n"
            "- 如需直接设定完整构图或应用用户预设，可调用 `stage_set` 或 `preset_apply`；"
            "无头批处理可改用 `scene_init` + `project_guides`。"
        )

    @mcp.prompt(name="calibrate_head_neck_workflow")
    def prompt_calibrate_head_neck_workflow(
        character: str,
        view_count: int = 3,
        has_side_view: bool = True,
    ) -> str:
        side_note = (
            "- 已具备侧视图：可结合正面与侧面分别约束宽度/高度与深度/经度（如 `头.下颌角[0/2]`、`头.鼻尖[2]`、`头.后颅深度比`、`眼.球心后退比`）。"
            if has_side_view
            else (
                "- **缺少侧视图（`has_side_view=False`）**：必须冻结深度与经度分量（例如 `头.下颌角[0]`、`头.鼻尖[2]`、`头.后颅深度比`、`眼.球心后退比`、`眼.外眦退深比`），"
                "保留模板原值并在结论中将未测方向明确标注为「推定 / 未观测」。"
            )
        )
        return (
            f"你正在为角色副本「{character}」执行多视角头颈 DNA 校准（{view_count} 个视图，"
            f"含正侧视图：{has_side_view}）。\n\n"
            "请先读取以下 5 份 LoomCast 方法论资源再开始量取与求解：\n"
            "- `loomcast://guides/fitting-workflow`（总流程与 7 条防耦合硬红线）\n"
            "- `loomcast://guides/head-neck-spec`（逐点定位表）\n"
            "- `loomcast://guides/fitting-methodology`（配准、去发厚、下颌角与验收规范）\n"
            "- `loomcast://guides/eye-fitting`（眼部六项分工、三维眦距 `W`、视线反解与睑部阶段）\n"
            "- `loomcast://guides/measurements-and-reports`（截面取样、`crown` 发厚区间、`report.json` 与叠图判读）\n\n"
            f"{side_note}\n\n"
            "执行顺序：\n"
            "1. 先用 `dna_copy` 从 `基础女` 或 `基础男` 复制工作区副本（必要时 `dna_validate` 辨认旧档），绝不修改内置只读模板。\n"
            "2. 首轮调用 `fit_check` 建立只读基准（提供参考图时设 `render_overlay=True` 并确认目录已授权），核对配准误差、遮挡排除与发厚检查。\n"
            "3. 分轮次调用 `fit_solve` / `fit_gaze`，严格遵守顺序：\n"
            "   - 裸头体块（有独立依据时配合 `crown` `basis` + `sigma_px` 软约束）→ 下颌角/鼻唇颏/耳颈（`头截面`/`颈截面` 须相对该体正交平视）\n"
            "   - 眼部六项：`头.内眦`/`头.外眦` → `眼.外眦退深比` → `头.眼窝` → `眼.球半径比`/`眼.球心后退比` → 视图级 `fit_gaze`（2/3-DoF）→ `眼.虹膜立体角` → `眼.闭合切面角` → `眼.上睑切面角`/`眼.下睑切面角` → `眼.上睑随动比`/`眼.下睑随动比` → `眼.睑褶`\n"
            "   - 裸头与五官确认后，再单独校准 `发.*`。\n"
            "4. 严格遵守 7 条防耦合红线：禁止混调裸头与 `发.*`；禁止 `crown` 试算同时改 `头.颅顶`；禁止 `头.眼窝` 与球体同轮放开；"
            "禁止 `眼.外眦退深比` 与两眦/眼窝/球体同轮放开；禁止随动比与对应中性睑角同轮放开；禁止 `眼.睑褶` 与上睑切面角/上睑随动比同轮放开；"
            "禁止 `fit_gaze` 视图参与眼窝/眼球求解。\n"
            "5. 写回前必须核查：`eye_calibration.width_changed`（`W` 变动）、`errors_px.check`（留出点误差）、`visibility_changed`、`limits_reached` 与 `view-*.png` 叠图。\n"
            "6. 仅通过携带 `expected_before` 的 `dna_patch`（对应 `suggested_patches`）写入获准副本；"
            "写回后换新 `out_name` 重跑 `fit_check` 复投，再完成 `dna_compare`、`dna_audit`（确认 `unverified` 为空）与可选 `generate_atlas`。"
        )

    @mcp.prompt(name="create_character_guides")
    def prompt_create_character_guides(
        character: str = "基础女",
        model: str = "头像",
        lens: str = "两点",
        purpose: str = "起稿参考",
    ) -> str:
        return (
            f"请为角色「{character}」生成「{model}」模型的「{lens}」镜头辅助线（用途：{purpose}）：\n"
            "1. 调用 `scene_init` 获取默认合法场景。\n"
            "2. 调用 `project_guides`，同时输出 `ir`, `svg_layered`, `svg_split`, `psd`, `png`。\n"
            "3. 使用 `render_guide_preview(inline_image=True, show_legend=True)` 复核构图与可读性。\n"
            "4. 提示用户：CSP 推荐全选拖入 `layers/*.svg` 得 4 个独立矢量层；Photoshop/Procreate/Krita 需 4 个可开关图层推荐直接打开 `guides.psd`；Illustrator/Affinity/Inkscape/Figma 推荐打开 `guides.svg`（实测 Krita 5.3.4.1 直接打开 `guides.svg` 仅生成 1 个矢量层）。"
        )

    @mcp.prompt(name="audit_dna_change")
    def prompt_audit_dna_change(
        before_dna: str,
        after_dna: str,
        focus_parts: str = "眼,鼻,颌",
    ) -> str:
        return (
            f"请对比角色 DNA 变更：`{before_dna}` → `{after_dna}`（重点部位：{focus_parts}）。\n"
            "1. 调用 `scene_init` 创建相同基准场景。\n"
            "2. 调用 `dna_compare` 输出差异节点与按 `shift_px` 排序的锚点位移。\n"
            f"3. 调用 `dna_audit(name='{after_dna}')` 确认 `unverified` 为空。"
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
        raise LoomCastError(VALIDATION_ERROR, "Streamable HTTP 服务需要非空 Bearer token")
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
            f"Streamable HTTP 仅允许绑定本机回环地址，拒绝 {host!r}",
            hint="请将 --host 设为 127.0.0.1、localhost 或 ::1。",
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
        help="可写工作区根目录（默认读取 LOOMCAST_WORKSPACE 或用户数据目录）",
    )
    parser.add_argument(
        "--allow-ref-dir",
        action="append",
        default=[],
        help="只读参考图白名单目录（可重复指定）",
    )
    parser.add_argument(
        "--stage-ipc",
        default=os.environ.get("LOOMCAST_STAGE_IPC"),
        help="已启动 PureRef 悬浮窗的本地 IPC 地址/发现文件路径（默认自动读取工作区 .stage_ipc.json）",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="传输协议（默认 stdio）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Streamable HTTP 绑定地址（仅限回环）")
    parser.add_argument("--port", type=int, default=8765, help="Streamable HTTP 监听端口")
    parser.add_argument("--token", default=os.environ.get("LOOMCAST_MCP_TOKEN"), help="Streamable HTTP Bearer token（省略则随机生成）")
    args = parser.parse_args(argv)
    ws = Workspace(args.workspace, allow_ref_dirs=args.allow_ref_dir)
    if args.transport == "streamable-http":
        return run_streamable_http(ws, host=args.host, port=args.port, token=args.token, stage_ipc=args.stage_ipc)
    server = create_server(ws, stage_ipc=args.stage_ipc)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
