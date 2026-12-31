"""LoomCast command-line interface for headless projection, DNA management, presets, and MCP."""
import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__
from .core.validation import keys, read_json
from .errors import VALIDATION_ERROR, LoomCastError
from .services import (
    dna_audit,
    dna_compare,
    dna_copy,
    dna_list,
    dna_validate,
    fit_check,
    fit_gaze,
    fit_solve,
    generate_atlas,
    preset_delete,
    preset_list,
    preset_save,
    project_guides,
    scene_init,
)
from .workspace import Workspace, default_workspace


def _dump(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _ws(args) -> Workspace:
    return Workspace(args.workspace, allow_ref_dirs=getattr(args, "allow_ref_dir", ()))


def _add_ws_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--workspace",
        default=default_workspace(),
        help="Writable workspace root. Defaults to LOOMCAST_WORKSPACE or the user data directory",
    )


def _doctor_report(ws: Workspace) -> dict:
    from importlib.util import find_spec
    from ._backend import native
    from .desktop import configured_desktop
    from .stage.ipc import StageIPCClient

    exe_path = Path(sys.executable).resolve()
    is_frozen = bool(getattr(sys, "frozen", False))
    install_mode = "portable_windows" if is_frozen and sys.platform == "win32" else "python"

    desktop_exe = None
    desktop_error = None
    try:
        desktop_path = configured_desktop()
        desktop_exe = str(desktop_path) if desktop_path is not None else None
    except LoomCastError as exc:
        desktop_error = exc.message

    if desktop_exe:
        desktop_mode = "native_win32"
    elif find_spec("PySide6") is not None:
        desktop_mode = "qt"
    else:
        desktop_mode = "unavailable"

    workspace_writable = False
    try:
        ws.root.mkdir(parents=True, exist_ok=True)
        workspace_writable = os.access(ws.root, os.W_OK)
    except OSError:
        workspace_writable = False

    if is_frozen:
        mcp_command = str(exe_path)
        mcp_args: list[str] = ["mcp"]
    else:
        script_name = "loomcast-mcp.exe" if sys.platform == "win32" else "loomcast-mcp"
        sibling_script = exe_path.with_name(script_name)
        if sibling_script.is_file():
            mcp_command = str(sibling_script)
            mcp_args = []
        else:
            mcp_command = str(exe_path)
            mcp_args = ["-X", "utf8", "-m", "loomcast.mcp_server"]

    if ws.root != Path(default_workspace()).resolve():
        mcp_args.extend(["--workspace", str(ws.root)])

    live_stage_connected = False
    try:
        live_stage_connected = StageIPCClient(ws).is_alive()
    except Exception:
        live_stage_connected = False

    report = {
        "ok": bool(workspace_writable and desktop_mode != "unavailable" and desktop_error is None),
        "version": __version__,
        "install_mode": install_mode,
        "executable": str(exe_path),
        "desktop_exe": desktop_exe,
        "desktop_mode": desktop_mode,
        "native_acceleration": native is not None,
        "workspace": str(ws.root),
        "workspace_writable": workspace_writable,
        "live_stage_connected": live_stage_connected,
        "mcp_config": {
            "mcpServers": {
                "loomcast": {
                    "command": mcp_command,
                    "args": mcp_args,
                }
            }
        },
    }
    if desktop_error is not None:
        report["desktop_error"] = desktop_error
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loomcast", description="LoomCast 3D construction guides CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    # ui
    p_ui = sub.add_parser("ui", help="Open the single-view floating desktop stage")
    _add_ws_arg(p_ui)
    p_ui.add_argument("--dna", default="base_female")
    p_ui.add_argument("--model", default="portrait")
    p_ui.add_argument("--lens", default="two_point")
    p_ui.add_argument("--port", type=int, default=0, help="Local IPC port. Use 0 for an available port")
    p_ui.add_argument("--no-ipc", action="store_true", help="Disable the local stage IPC service")
    p_ui.add_argument("--smoke-test-exit", action="store_true", help="Exit after rendering the first frame for a smoke test")

    # mcp
    p_mcp = sub.add_parser("mcp", help="Start the MCP server over stdio or loopback Streamable HTTP")
    _add_ws_arg(p_mcp)
    p_mcp.add_argument("--allow-ref-dir", action="append", default=[])
    p_mcp.add_argument("--stage-ipc", default=os.environ.get("LOOMCAST_STAGE_IPC"))
    p_mcp.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    p_mcp.add_argument("--host", default="127.0.0.1")
    p_mcp.add_argument("--port", type=int, default=8765)
    p_mcp.add_argument("--token", default=os.environ.get("LOOMCAST_MCP_TOKEN"))

    # dna
    p_dna = sub.add_parser("dna", help="Manage and audit character DNA")
    dna_sub = p_dna.add_subparsers(dest="dna_cmd", required=True)

    p_dna_list = dna_sub.add_parser("list", help="List available DNA archives")
    _add_ws_arg(p_dna_list)
    p_dna_list.add_argument("--source", choices=("all", "builtin", "workspace"), default="all")

    p_dna_val = dna_sub.add_parser("validate", help="Validate a DNA archive")
    _add_ws_arg(p_dna_val)
    p_dna_val.add_argument("name")

    p_dna_copy = dna_sub.add_parser("copy", help="Create a writable workspace copy")
    _add_ws_arg(p_dna_copy)
    p_dna_copy.add_argument("source")
    p_dna_copy.add_argument("dest")
    p_dna_copy.add_argument("--description", default=None)

    p_dna_cmp = dna_sub.add_parser("compare", help="Compare two archives in the same scene")
    _add_ws_arg(p_dna_cmp)
    p_dna_cmp.add_argument("dna_a")
    p_dna_cmp.add_argument("dna_b")
    p_dna_cmp.add_argument("--scene", required=True, help="Path to scene.json")
    p_dna_cmp.add_argument("--size", type=int, nargs=2, default=[960, 1200], metavar=("W", "H"))
    p_dna_cmp.add_argument("--lens", default=None)

    p_dna_audit = dna_sub.add_parser("audit", help="Audit the sensitivity of each DNA field")
    _add_ws_arg(p_dna_audit)
    p_dna_audit.add_argument("name")
    p_dna_audit.add_argument("--details", action="store_true")

    # scene
    p_scene = sub.add_parser("scene", help="Manage scene settings")
    scene_sub = p_scene.add_subparsers(dest="scene_cmd", required=True)
    p_scene_init = scene_sub.add_parser("init", help="Generate a default scene.json")
    _add_ws_arg(p_scene_init)
    p_scene_init.add_argument("--model", required=True)
    p_scene_init.add_argument("--lens", required=True)
    p_scene_init.add_argument("--width", type=int, default=960)
    p_scene_init.add_argument("--height", type=int, default=1200)
    p_scene_init.add_argument("--out", default=None)

    # project
    p_proj = sub.add_parser("project", help="Project and export layered drawing guides")
    _add_ws_arg(p_proj)
    p_proj.add_argument("--dna", required=True)
    p_proj.add_argument("--scene", default=None, help="Path to an existing scene.json")
    p_proj.add_argument("--model", default="portrait")
    p_proj.add_argument("--lens", default="two_point")
    p_proj.add_argument("--size", type=int, nargs=2, default=[1200, 1500], metavar=("W", "H"))
    p_proj.add_argument("--name", required=True)
    p_proj.add_argument(
        "--formats",
        nargs="+",
        default=["ir", "svg_layered", "svg_split", "psd", "png"],
        choices=("ir", "svg_layered", "svg_split", "psd", "png"),
    )
    p_proj.add_argument("--view-profile", default=None)
    p_proj.add_argument("--occlusion-mode", default="full", choices=("full", "dim_occluded", "visible_only"))
    p_proj.add_argument("--scale", type=int, default=1)
    p_proj.add_argument("--paper", action="store_true", help="Use an opaque paper background")
    p_proj.add_argument("--measure-visibility", action="store_true")

    # preset
    p_pre = sub.add_parser("preset", help="Manage saved presets")
    pre_sub = p_pre.add_subparsers(dest="preset_cmd", required=True)

    p_pre_list = pre_sub.add_parser("list", help="List presets")
    _add_ws_arg(p_pre_list)
    p_pre_list.add_argument("--scope", default="all", choices=("all", "camera_only", "camera_and_pose", "full"))
    p_pre_list.add_argument("--pinned-only", action="store_true")

    p_pre_save = pre_sub.add_parser("save", help="Save a preset")
    _add_ws_arg(p_pre_save)
    p_pre_save.add_argument("name")
    p_pre_save.add_argument("--scope", required=True, choices=("camera_only", "camera_and_pose", "full"))
    p_pre_save.add_argument("--data-file", required=True, help="JSON file with preset data")
    p_pre_save.add_argument("--description", default=None)
    p_pre_save.add_argument("--overwrite", action="store_true")
    p_pre_save.add_argument("--pinned", action="store_true", default=None)

    p_pre_del = pre_sub.add_parser("delete", help="Delete a preset")
    _add_ws_arg(p_pre_del)
    p_pre_del.add_argument("name")

    # fit
    p_fit = sub.add_parser("fit", help="Fit head and neck DNA from multiple views or solve gaze")
    fit_sub = p_fit.add_subparsers(dest="fit_cmd", required=True)
    for fit_action, fit_help in (
        ("check", "Check the baseline without applying adjust or fit_gaze"),
        ("solve", "Fit DNA in six stages with safeguards against coupled parameters"),
        ("gaze", "Hold DNA fixed and solve gaze in each view"),
    ):
        pf = fit_sub.add_parser(fit_action, help=fit_help)
        _add_ws_arg(pf)
        pf.add_argument("measurements", help="JSON file containing views and optional adjust")
        pf.add_argument("--dna", required=True, help="DNA archive to check or fit")
        pf.add_argument("--out-name", required=True, help="New report directory under reports/")
        pf.add_argument("--render-overlay", action="store_true", help="Write diagnostic PNG overlays for views with an image")
        pf.add_argument("--allow-ref-dir", action="append", default=[], help="Directory allowed for read-only reference images")
        if fit_action == "gaze":
            pf.add_argument("--distance", type=float, default=None, help="Fixed positive fixation distance")
            pf.add_argument("--no-vergence", action="store_true", help="Disable binocular convergence distance fitting")

    # atlas
    p_atlas = sub.add_parser("atlas", help="Generate a self-contained offline HTML head and neck atlas")
    _add_ws_arg(p_atlas)
    p_atlas.add_argument("--dna", default=None, help="Primary DNA archive. Defaults to a comparison of base_female and base_male")
    p_atlas.add_argument("--compare", default=None, help="Optional second DNA archive")
    p_atlas.add_argument("--out-name", default="head_neck_atlas", help="Output file under atlas/")

    # doctor
    p_doc = sub.add_parser("doctor", help="Check installation, desktop stage and MCP readiness and print a standard MCP configuration")
    _add_ws_arg(p_doc)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "ui":
            from .desktop import launch_configured
            launched = launch_configured(args)
            if launched is not None:
                return launched
            try:
                from .ui.app import launch_app
            except (ImportError, ModuleNotFoundError) as exc:
                raise LoomCastError(
                    VALIDATION_ERROR,
                    "The desktop stage requires the optional PySide6-Essentials dependency.",
                    hint='Run pip install "loomcast[ui]" or pip install -e ".[ui]" and try again.',
                ) from exc
            return launch_app(
                args.workspace,
                dna=args.dna,
                model=args.model,
                lens=args.lens,
                port=args.port,
                enable_ipc=not args.no_ipc,
                smoke_test_exit=args.smoke_test_exit,
            )
        if args.command == "mcp":
            if args.transport == "streamable-http":
                from .mcp_server import run_streamable_http
                return run_streamable_http(
                    _ws(args),
                    host=args.host,
                    port=args.port,
                    token=args.token,
                    stage_ipc=args.stage_ipc,
                )
            from .mcp_server import create_server
            create_server(_ws(args), stage_ipc=args.stage_ipc).run(transport="stdio")
            return 0
        ws = _ws(args)
        if args.command == "dna":
            if args.dna_cmd == "list":
                _dump(dna_list(ws, source=args.source))
            elif args.dna_cmd == "validate":
                _dump(dna_validate(ws, name=args.name))
            elif args.dna_cmd == "copy":
                _dump(dna_copy(ws, args.source, args.dest, description=args.description))
            elif args.dna_cmd == "compare":
                scene = read_json(args.scene)
                _dump(dna_compare(ws, args.dna_a, args.dna_b, scene, args.size, lens=args.lens))
            elif args.dna_cmd == "audit":
                _dump(dna_audit(ws, args.name, include_details=args.details))
        elif args.command == "scene":
            _dump(
                scene_init(
                    args.model,
                    args.lens,
                    width=args.width,
                    height=args.height,
                    output_path=args.out,
                    workspace=ws if args.out else None,
                )
            )
        elif args.command == "project":
            if args.scene:
                scene = read_json(args.scene)
            else:
                scene = scene_init(args.model, args.lens, width=args.size[0], height=args.size[1])["scene"]
            _dump(
                project_guides(
                    ws,
                    args.dna,
                    scene,
                    args.size,
                    args.name,
                    formats=args.formats,
                    view_profile=args.view_profile,
                    occlusion_mode=args.occlusion_mode,
                    scale=args.scale,
                    transparent=not args.paper,
                    measure_visibility=args.measure_visibility,
                )
            )
        elif args.command == "preset":
            if args.preset_cmd == "list":
                _dump(preset_list(ws, scope=args.scope, pinned_only=args.pinned_only))
            elif args.preset_cmd == "save":
                data = read_json(args.data_file)
                _dump(
                    preset_save(
                        ws,
                        args.name,
                        args.scope,
                        data,
                        overwrite=args.overwrite,
                        description=args.description,
                        pinned=args.pinned,
                    )
                )
            elif args.preset_cmd == "delete":
                _dump(preset_delete(ws, args.name))
        elif args.command == "fit":
            m_path = Path(args.measurements).resolve()
            data = read_json(m_path)
            keys(data, {"views", "adjust"})
            base_dir = m_path.parent
            if args.fit_cmd == "check":
                _dump(
                    fit_check(
                        ws,
                        args.dna,
                        data["views"],
                        args.out_name,
                        render_overlay=args.render_overlay,
                        base_dir=base_dir,
                    )
                )
            elif args.fit_cmd == "solve":
                _dump(
                    fit_solve(
                        ws,
                        args.dna,
                        data["views"],
                        data.get("adjust", {}),
                        args.out_name,
                        render_overlay=args.render_overlay,
                        base_dir=base_dir,
                    )
                )
            elif args.fit_cmd == "gaze":
                _dump(
                    fit_gaze(
                        ws,
                        args.dna,
                        data["views"],
                        args.out_name,
                        distance=args.distance,
                        vergence=False if args.no_vergence else None,
                        render_overlay=args.render_overlay,
                        base_dir=base_dir,
                    )
                )
        elif args.command == "atlas":
            _dump(
                generate_atlas(
                    ws,
                    dna_primary=args.dna,
                    dna_compare=args.compare,
                    out_name=args.out_name,
                )
            )
        elif args.command == "doctor":
            _dump(_doctor_report(ws))
        return 0
    except LoomCastError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    except (json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps(LoomCastError(VALIDATION_ERROR, str(exc)).to_dict(), ensure_ascii=False, indent=2), file=sys.stderr)
        return 2
    except Exception as exc:
        print(json.dumps({"code": "ERROR", "message": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
