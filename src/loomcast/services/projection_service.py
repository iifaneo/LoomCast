"""Headless scene initialization, projection export, landmark querying, and preview rendering."""
from pathlib import Path
import shutil
import uuid

from ..core import identifiers
from ..core.face_metrics import summary as face_summary
from ..core.guide_styles import OCCLUSION_MODES, current_display_settings, resolve_display_filters
from ..core.projection import compile_projection
from ..core.scene import camera_settings, make_scene
from ..core.validation import file_sha256, fingerprint, number, read_json, slug, write_bytes_atomic, write_json
from ..errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError
from .._backend import native
from ..workspace import Workspace
from .dna_service import resolve_dna

VALID_FORMATS = frozenset(("ir", "svg_layered", "svg_split", "psd", "png"))
RESERVED_PREVIEW_NAMES = frozenset(("guides",))


def _validate_size(size) -> tuple[int, int]:
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise LoomCastError(VALIDATION_ERROR, "Supply two integers for size [width, height]")
    try:
        w = int(number(size[0], 1, 16384, "width", integer=True))
        h = int(number(size[1], 1, 16384, "height", integer=True))
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
    if w * h > 40_000_000:
        raise LoomCastError(VALIDATION_ERROR, "The canvas cannot exceed 40 million pixels")
    return w, h


def scene_init(
    model: str,
    lens: str,
    *,
    width: int = 960,
    height: int = 1200,
    output_path: str | None = None,
    workspace: Workspace | None = None,
) -> dict:
    w, h = _validate_size([width, height])
    try:
        scene = make_scene(model, lens, w, h)
        camera_settings(scene, {"width": w, "height": h})
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
    result = {"scene": scene, "size": [w, h]}
    if output_path is not None:
        if workspace is None:
            raise LoomCastError(VALIDATION_ERROR, "Specify a workspace to write scene.json")
        raw = Path(output_path)
        target = raw.resolve() if raw.is_absolute() else workspace.safe_path(*raw.parts)
        if not target.is_relative_to(workspace.root):
            from ..errors import SANDBOX_VIOLATION
            raise LoomCastError(SANDBOX_VIOLATION, f"output_path is outside the workspace at {output_path}")
        write_json(target, scene)
        result["output_path"] = str(target)
    return result


def project_guides(
    workspace: Workspace,
    dna: str,
    scene: dict,
    size: list[int] | tuple[int, int],
    name: str,
    formats: list[str] | tuple[str, ...] = ("ir", "svg_layered", "svg_split", "psd", "png"),
    *,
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
) -> dict:
    w, h = _validate_size(size)
    if not formats or not isinstance(formats, (list, tuple)):
        raise LoomCastError(VALIDATION_ERROR, "formats must be a nonempty array")
    unknown_fmt = set(formats) - VALID_FORMATS
    if unknown_fmt:
        raise LoomCastError(
            VALIDATION_ERROR,
            f"Unknown export formats {sorted(unknown_fmt)}",
            hint=f"Choose from {sorted(VALID_FORMATS)}",
        )
    if occlusion_mode not in OCCLUSION_MODES:
        raise LoomCastError(VALIDATION_ERROR, f"Choose an occlusion_mode from {OCCLUSION_MODES}")
    if type(transparent) is not bool:
        raise LoomCastError(VALIDATION_ERROR, "transparent must be a boolean")
    try:
        scale_i = int(number(scale, 1, 4, "scale", integer=True))
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
    if not isinstance(scene, dict):
        raise LoomCastError(VALIDATION_ERROR, "scene must be a JSON object")
    for req_key, expected_t in (("model", str), ("pose", dict), ("camera", dict)):
        if req_key not in scene or not isinstance(scene[req_key], expected_t):
            raise LoomCastError(VALIDATION_ERROR, f"scene requires a valid {req_key}")
    try:
        safe_name = slug(name)
    except ValueError as exc:
        raise LoomCastError(
            VALIDATION_ERROR,
            str(exc),
            hint="Use up to 60 English letters, Chinese characters, digits, spaces, underscores or hyphens for directory names.",
            details={"name": name},
        ) from exc
    final_dir = workspace.safe_under(workspace.projections_dir, safe_name)
    if final_dir.exists():
        raise LoomCastError(
            CONFLICT_OR_EXISTS,
            f"Output directory {safe_name} already exists",
            hint="Choose another output name to keep the existing projection.",
            details={"path": str(final_dir)},
        )

    try:
        scene = identifiers.settings(scene)
        dna = identifiers.character(dna)
        lens_override = identifiers.identifier(lens_override)
        filters = resolve_display_filters(
            view_profile=view_profile,
            layer_visibility=layer_visibility,
            pen_visibility=pen_visibility,
            layer_opacity=layer_opacity,
            stroke_scale=stroke_scale,
            occlusion_mode=occlusion_mode,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    dna_data, dna_source = resolve_dna(workspace, dna)
    try:
        ir, snap = compile_projection(
            w,
            h,
            scene,
            dna_data,
            lens=lens_override,
            measure_visibility=measure_visibility,
            occlusion_mode=occlusion_mode,
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    dna_fp = fingerprint(dna_data)
    workspace.projections_dir.mkdir(parents=True, exist_ok=True)
    staging_dir = workspace.safe_under(workspace.projections_dir, f".staging_{uuid.uuid4().hex}")
    staging_dir.mkdir(parents=True, exist_ok=False)

    export_kwargs = dict(
        view_profile=filters["view_profile"],
        layer_visibility=filters["layer_visibility"],
        pen_visibility=filters["pen_visibility"],
        layer_opacity=filters["layer_opacity"],
        stroke_scale=filters["stroke_scale"],
        occlusion_mode=filters["occlusion_mode"],
    )

    try:
        write_json(staging_dir / "scene.json", scene)
        positions_payload = {
            "dna": dna_data["character"],
            "dna_source": dna_source,
            "dna_fingerprint": dna_fp,
            "dna_snapshot": dna_data,
            "scene": scene,
            "size": [w, h],
            "camera": snap["camera"],
            "lens_override": lens_override,
            "projection_hash": snap["projection_hash"],
            "display_filters": filters,
            "projection": snap["projection"],
        }
        positions_path = write_json(staging_dir / "positions.json", positions_payload)

        artifacts: dict[str, dict] = {
            "positions": {"path": str(final_dir / "positions.json"), "sha256": file_sha256(positions_path)}
        }

        if "ir" in formats:
            ir_path = write_json(staging_dir / "guides_ir.json", ir)
            artifacts["ir"] = {"path": str(final_dir / "guides_ir.json"), "sha256": file_sha256(ir_path)}

        if "svg_layered" in formats:
            from ..render.svg_exporter import export_layered_svg
            svg_path = export_layered_svg(ir, staging_dir / "guides.svg", transparent=transparent, **export_kwargs)
            artifacts["svg_layered"] = {"path": str(final_dir / "guides.svg"), "sha256": file_sha256(svg_path)}

        if "svg_split" in formats:
            from ..render.svg_exporter import export_split_svgs
            split_paths = export_split_svgs(ir, staging_dir / "layers", transparent=transparent, **export_kwargs)
            artifacts["svg_split"] = {
                "dir": str(final_dir / "layers"),
                "files": [
                    {"path": str(final_dir / "layers" / p.name), "sha256": file_sha256(p)}
                    for p in split_paths
                ],
            }

        paired = native is not None and "psd" in formats and "png" in formats
        if paired:
            psd_path, png_path = staging_dir / "guides.psd", staging_dir / "guides.png"
            from ..render.psd_exporter import export_raster_pair
            export_raster_pair(ir, psd_path, png_path, scale=scale_i,
                               include_paper_bg=not transparent, **export_kwargs)
            artifacts["psd"] = {"path": str(final_dir / "guides.psd"), "sha256": file_sha256(psd_path)}
            artifacts["png"] = {"path": str(final_dir / "guides.png"), "sha256": file_sha256(png_path)}
        elif "psd" in formats:
            from ..render.psd_exporter import export_psd
            psd_path = export_psd(
                ir,
                staging_dir / "guides.psd",
                scale=scale_i,
                include_paper_bg=not transparent,
                **export_kwargs,
            )
            artifacts["psd"] = {"path": str(final_dir / "guides.psd"), "sha256": file_sha256(psd_path)}

        if not paired and "png" in formats:
            from ..render.png_renderer import export_png
            png_path = export_png(
                ir,
                staging_dir / "guides.png",
                scale=scale_i,
                transparent=transparent,
                **export_kwargs,
            )
            artifacts["png"] = {"path": str(final_dir / "guides.png"), "sha256": file_sha256(png_path)}

        if final_dir.exists():
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Output directory {safe_name} already exists",
                hint="Choose another output name to keep the existing projection.",
                details={"path": str(final_dir)},
            )
        staging_dir.rename(final_dir)
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    out_dir = final_dir

    face_info = None
    pins = snap["projection"]["anchors"]
    if "LeftUpperLidPeak" in pins and "RightUpperLidPeak" in pins and "LeftEarRoot" in pins and "RightEarRoot" in pins:
        try:
            face_info = face_summary(snap["projection"])
        except (KeyError, ValueError):
            face_info = None

    stroke_counts: dict[str, int] = {}
    for s in ir["strokes"]:
        stroke_counts[s["layer"]] = stroke_counts.get(s["layer"], 0) + 1

    return {
        "name": out_dir.name,
        "out_dir": str(out_dir),
        "dna": dna_data["character"],
        "size": [w, h],
        "projection_hash": snap["projection_hash"],
        "occlusion_mode": occlusion_mode,
        "view_profile": view_profile,
        "counts": {
            "strokes": len(ir["strokes"]),
            "by_layer": stroke_counts,
            "anchors": len(pins),
            "in_frame_anchors": sum(1 for a in pins.values() if a["in_frame"]),
        },
        "artifacts": artifacts,
        "face_summary": face_info,
    }


def query_landmarks(
    workspace: Workspace,
    projection_dir: str,
    *,
    parts: list[str] | None = None,
    groups: list[str] | None = None,
    in_frame_only: bool = False,
    include_paths: bool = False,
) -> dict:
    pdir = workspace.resolve_projection_dir(projection_dir)
    pos_path = pdir / "positions.json"
    if not pos_path.is_file():
        raise LoomCastError(VALIDATION_ERROR, f"Missing positions.json in {pdir}")
    data = identifiers.settings(read_json(pos_path))
    proj = data["projection"]
    raw_anchors = identifiers.anchors(proj["anchors"])
    if parts:
        parts = [identifiers.identifier(p) for p in parts]
    if groups:
        groups = [identifiers.identifier(g) for g in groups]
    selected: dict[str, dict] = {}
    for key, anchor in raw_anchors.items():
        if in_frame_only and not anchor.get("in_frame"):
            continue
        if parts and not any(p in key for p in parts):
            continue
        if groups and anchor.get("detail") not in groups:
            continue
        selected[key] = anchor
    result = {
        "projection_dir": str(pdir),
        "dna": data["dna"],
        "size": data["size"],
        "projection_hash": data["projection_hash"],
        "total_anchors": len(raw_anchors),
        "matched_anchors": len(selected),
        "anchors": selected,
    }
    if include_paths:
        result["paths"] = proj.get("paths", [])
    return result


def render_guide_preview(
    workspace: Workspace,
    projection_dir: str,
    *,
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
) -> dict:
    pdir = workspace.resolve_projection_dir(projection_dir)
    pos_path = pdir / "positions.json"
    if not pos_path.is_file():
        raise LoomCastError(VALIDATION_ERROR, f"Missing positions.json in {pdir}")
    data = identifiers.settings(read_json(pos_path))
    ir_path = pdir / "guides_ir.json"
    if ir_path.is_file():
        ir = identifiers.guide_ir(read_json(ir_path))
    else:
        dna_snapshot = data.get("dna_snapshot")
        if isinstance(dna_snapshot, dict):
            dna_data = dna_snapshot
        else:
            dna_data, _ = resolve_dna(workspace, data["dna"])
            recorded_fp = data.get("dna_fingerprint")
            if recorded_fp and fingerprint(dna_data) != recorded_fp:
                raise LoomCastError(
                    CONFLICT_OR_EXISTS,
                    "This projection lacks guides_ir.json and the DNA has changed. The original preview cannot be reconstructed.",
                    hint="Export again with the ir format before rendering a preview.",
                )
        w, h = data["size"]
        filters = data.get("display_filters", {})
        ir, _ = compile_projection(
            w,
            h,
            data["scene"],
            dna_data,
            lens=data.get("lens_override"),
            occlusion_mode=filters.get("occlusion_mode", "full"),
        )

    if zoom is not None:
        try:
            zoom = float(number(zoom, 2, 8, "zoom"))
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    saved_filters = current_display_settings(data.get("display_filters", {}))
    eff_view_profile = view_profile if view_profile is not None else saved_filters.get("view_profile")
    if pen_visibility is not None:
        eff_pen_vis = pen_visibility
    elif view_profile is not None:
        eff_pen_vis = None
    else:
        eff_pen_vis = saved_filters.get("pen_visibility")
    eff_layer_vis = None if layers is not None else saved_filters.get("layer_visibility")
    eff_layer_op = saved_filters.get("layer_opacity")
    eff_stroke_scale = saved_filters.get("stroke_scale", 1.0)

    if out_name is not None:
        try:
            safe_out = slug(out_name)
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        if safe_out.lower() in RESERVED_PREVIEW_NAMES:
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Preview name {safe_out!r} is reserved for guides.png",
                hint="Use another out_name or omit it to write preview.png.",
                details={"out_name": safe_out},
            )
        out_path = workspace.safe_under(pdir, safe_out + ".png")
    else:
        out_path = workspace.safe_under(pdir, "preview.png")

    try:
        options = dict(
            anchors=data["projection"]["anchors"],
            layers=layers,
            view_profile=eff_view_profile,
            layer_visibility=eff_layer_vis,
            pen_visibility=eff_pen_vis,
            layer_opacity=eff_layer_op,
            stroke_scale=eff_stroke_scale,
            occlusion_mode=saved_filters.get("occlusion_mode", "full"),
            transparent=transparent,
            box=box,
            zoom=zoom,
            show_labels=show_labels,
            show_legend=show_legend,
        )
        if inline_image:
            from ..render.png_renderer import render_png_bytes
            png_bytes = render_png_bytes(ir, **options)
            write_bytes_atomic(out_path, png_bytes)
        else:
            from ..render.png_renderer import export_png
            export_png(ir, out_path, **options)
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

    result = {
        "path": str(out_path),
        "sha256": file_sha256(out_path),
        "bytes": len(png_bytes) if inline_image else out_path.stat().st_size,
        "projection_dir": str(pdir),
    }
    if inline_image:
        result["_png_bytes"] = png_bytes
    return result
