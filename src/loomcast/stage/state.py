"""Thread-safe StageState manager shared by the PureRef floating window and MCP Server."""
from copy import deepcopy
from datetime import datetime, timezone
from math import radians, tan
import threading
from typing import Any, Callable

from ..core import identifiers
from ..core.details import available as available_details, validate_details
from ..core.dna import builtin_catalog
from ..core.guide_styles import (
    GUIDE_LAYERS,
    current_display_settings,
    VIEW_PROFILES,
    resolve_display_filters,
)
from ..core.projection import Projector, compile_projection
from ..core.models import Builder
from ..core.scene import camera_settings, make_scene
from ..core.space import ANGLES, focal_mm_to_fov, fov_to_focal_mm
from ..core.validation import number
from ..errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError
from ..services.dna_service import resolve_dna
from ..services.projection_service import _validate_size, project_guides
from ..workspace import Workspace
from .clipboard import copy_png_bytes

BACKGROUND_MODES = ("transparent", "white", "gray", "checker")
EXPORT_PRESETS = ("svg_layered", "svg_split", "psd", "png")
DEFAULT_FOV = {"fisheye": 118.0, "wide": 78.0, "telephoto": 16.0}
ALLOWED_DELTA_KEYS = frozenset((
    "dna", "model", "lock_subject_size", "lens",
    "yaw", "pitch", "roll", "fov", "focal_mm", "extent", "extent_scale", "distance", "target_delta",
    "jaw_angle", "head_rot", "neck_rot", "left_eye_open", "right_eye_open",
    "gaze_mode", "gaze_offset", "detail_marks",
    "show_layers", "hide_layers", "view_profile", "pen_visibility", "layer_opacity",
    "occlusion_mode", "stroke_scale", "background_mode",
))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wrap_angle(deg: float) -> float:
    v = (float(deg) + 180.0) % 360.0 - 180.0
    return 180.0 if v == -180.0 and deg > 0 else v


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _is_ortho_lens(lens: str | None) -> bool:
    return lens in ("orthographic", "isometric")


def _is_fisheye_lens(lens: str | None) -> bool:
    return lens == "fisheye"


def _default_fov(lens: str) -> float:
    return DEFAULT_FOV.get(lens, 34.0)


def _match_view_profile(pen_visibility: dict[str, bool]) -> str | None:
    active = {pen for pen, enabled in pen_visibility.items() if enabled}
    for name, pens in VIEW_PROFILES.items():
        if active == set(pens):
            return name
    return None


def normalize_orbit_camera(camera: dict, *, lock_subject_size: bool = True) -> dict:
    """Fill missing lens orbit defaults so sliders and deltas operate on explicit numbers."""
    cam = deepcopy(camera)
    if "lens" not in cam:
        return cam
    lens = cam["lens"]
    if lens not in ANGLES:
        raise LoomCastError(VALIDATION_ERROR, f"Unknown lens preset {lens!r}")
    yaw0, pitch0 = ANGLES[lens]
    cam["yaw"] = float(cam.get("yaw", yaw0))
    cam["pitch"] = float(cam.get("pitch", pitch0))
    cam["roll"] = float(cam.get("roll", 0.0))
    cam["extent"] = float(cam["extent"])
    cam["target"] = [float(v) for v in cam["target"]]
    if _is_ortho_lens(lens):
        cam.pop("fov", None)
        cam.pop("distance", None)
    else:
        cam["fov"] = float(cam.get("fov", _default_fov(lens)))
        if lock_subject_size:
            cam.pop("distance", None)
        elif "distance" not in cam:
            cam["distance"] = _compute_dolly_distance(lens, cam["extent"], cam["fov"])
    return cam


def _compute_dolly_distance(lens: str, extent: float, fov_deg: float) -> float:
    base = extent / (2.0 * tan(radians(fov_deg) / 2.0))
    if _is_fisheye_lens(lens):
        return max(0.64 * extent, base)
    return base


def get_focal_mm(camera: dict) -> float | None:
    """Return 35mm full-frame equivalent focal length for perspective cameras, else None."""
    lens = camera.get("lens")
    if lens is not None:
        if _is_ortho_lens(lens) or _is_fisheye_lens(lens):
            return None
        fov = float(camera.get("fov", _default_fov(lens)))
        return round(fov_to_focal_mm(fov), 2)
    if camera.get("type") == "perspective" and "fov_y" in camera:
        return round(fov_to_focal_mm(float(camera["fov_y"])), 2)
    return None


def set_focal_mm(camera: dict, focal_mm: float, *, lock_subject_size: bool = True) -> dict:
    """Update camera fov from a 35mm equivalent focal length (12..200 mm)."""
    val = float(number(focal_mm, 5.0, 400.0, "focal_mm"))
    cam = deepcopy(camera)
    if "lens" not in cam:
        if cam.get("type") != "perspective":
            raise LoomCastError(VALIDATION_ERROR, "Orthographic and fisheye cameras do not support 35 mm equivalent focal length")
        cam["fov_y"] = float(_clamp(focal_mm_to_fov(val), 2.0, 178.0))
        return cam
    lens = cam["lens"]
    if _is_ortho_lens(lens):
        raise LoomCastError(
            VALIDATION_ERROR,
            "Switch to a perspective lens to set focal length. Orthographic and isometric views have no focal length",
            hint="Try stage_adjust(delta={'lens': 'two_point', 'focal_mm': 50})",
        )
    if _is_fisheye_lens(lens):
        raise LoomCastError(VALIDATION_ERROR, "Set fisheye fov directly between 20° and 180°")
    fov = float(_clamp(focal_mm_to_fov(val), 2.0, 178.0))
    if not lock_subject_size and "distance" not in cam:
        cam["distance"] = _compute_dolly_distance(lens, float(cam["extent"]), float(cam.get("fov", _default_fov(lens))))
    cam["fov"] = round(fov, 4)
    if lock_subject_size:
        cam.pop("distance", None)
    return cam


class StageManager:
    """Single source of truth for the floating viewport and MCP live-link tools."""

    def __init__(
        self,
        *,
        dna: str = "base_female",
        model: str = "portrait",
        lens: str = "two_point",
        size: tuple[int, int] | list[int] = (960, 1200),
        view_profile: str = "full_structure",
        background_mode: str = "transparent",
        export_preset: str = "svg_layered",
    ):
        self._lock = threading.RLock()
        self._builtin_names = frozenset(builtin_catalog())
        self._listeners: list[Callable[[dict], None]] = []
        w, h = _validate_size(list(size))
        scene = make_scene(model, lens, w, h)
        scene["camera"] = normalize_orbit_camera(scene["camera"], lock_subject_size=True)
        filters = resolve_display_filters(view_profile=view_profile)

        self._revision = 1
        self._source = "init"
        self._dna = identifiers.character(dna)
        self._scene = scene
        self._size = [w, h]
        self._lock_subject_size = True
        self._view_profile: str | None = filters["view_profile"]
        self._layer_visibility = dict(filters["layer_visibility"])
        self._pen_visibility = dict(filters["pen_visibility"])
        self._layer_opacity = dict(filters["layer_opacity"])
        self._stroke_scale = float(filters["stroke_scale"])
        self._occlusion_mode = str(filters["occlusion_mode"])
        self._background_mode = background_mode if background_mode in BACKGROUND_MODES else "transparent"
        self._export_preset = export_preset if export_preset in EXPORT_PRESETS else "svg_layered"
        self._updated_at = _now_iso()
        self._reset_anchor = self._capture_core_locked()

    @classmethod
    def resume(cls, workspace: Workspace, state: dict, anchor: dict) -> "StageManager":
        """Restore the exact last committed revision and its independent reset point."""
        manager = cls()
        state = current_display_settings(state)
        anchor = current_display_settings(anchor)
        keys = manager._capture_core_locked().keys()
        manager.set_state(workspace, **{key: state[key] for key in keys},
                          source=state["source"], update_anchor=False)
        manager._revision = int(state["revision"])
        manager._updated_at = state["updated_at"]
        manager._reset_anchor = {key: deepcopy(anchor[key]) for key in keys}
        return manager

    def session(self) -> dict:
        with self._lock:
            return dict(state=self._build_state_locked(), anchor=deepcopy(self._reset_anchor))

    def _capture_core_locked(self) -> dict:
        return {
            "dna": self._dna,
            "scene": deepcopy(self._scene),
            "size": list(self._size),
            "lock_subject_size": self._lock_subject_size,
            "view_profile": self._view_profile,
            "layer_visibility": dict(self._layer_visibility),
            "pen_visibility": dict(self._pen_visibility),
            "layer_opacity": dict(self._layer_opacity),
            "stroke_scale": self._stroke_scale,
            "occlusion_mode": self._occlusion_mode,
            "background_mode": self._background_mode,
            "export_preset": self._export_preset,
        }

    def _build_state_locked(self) -> dict:
        cam = self._scene.get("camera", {})
        focal_mm = get_focal_mm(cam)
        return {
            "revision": self._revision,
            "source": self._source,
            "dna": self._dna,
            "scene": deepcopy(self._scene),
            "size": list(self._size),
            "lock_subject_size": self._lock_subject_size,
            "view_profile": self._view_profile,
            "layer_visibility": dict(self._layer_visibility),
            "pen_visibility": dict(self._pen_visibility),
            "layer_opacity": dict(self._layer_opacity),
            "stroke_scale": self._stroke_scale,
            "occlusion_mode": self._occlusion_mode,
            "background_mode": self._background_mode,
            "export_preset": self._export_preset,
            "focal_mm": focal_mm,
            "camera_summary": {
                "lens": cam.get("lens"),
                "yaw": cam.get("yaw"),
                "pitch": cam.get("pitch"),
                "roll": cam.get("roll"),
                "fov": cam.get("fov", cam.get("fov_y")),
                "focal_mm": focal_mm,
                "extent": cam.get("extent"),
                "distance": cam.get("distance"),
                "lock_subject_size": self._lock_subject_size,
            },
            "updated_at": self._updated_at,
        }

    def subscribe(self, callback: Callable[[dict], None]) -> None:
        with self._lock:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def unsubscribe(self, callback: Callable[[dict], None]) -> None:
        with self._lock:
            self._listeners = [cb for cb in self._listeners if cb != callback]

    def _notify(self, state: dict) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for cb in listeners:
            try:
                cb(deepcopy(state))
            except Exception:
                pass

    def _check_revision_locked(self, expected_revision: int | None) -> None:
        if expected_revision is not None and int(expected_revision) != self._revision:
            raise LoomCastError(
                CONFLICT_OR_EXISTS,
                f"Stage revision conflict. Expected {expected_revision}, current revision {self._revision}",
                hint="The artist may have moved the camera. Call stage_get before updating the stage.",
                details={
                    "expected_revision": int(expected_revision),
                    "current_revision": self._revision,
                    "current_state": self._build_state_locked(),
                },
            )

    def snapshot(self, workspace: Workspace | None = None, *, include_landmarks: bool = False) -> dict:
        with self._lock:
            state = self._build_state_locked()
        if include_landmarks:
            if workspace is None:
                raise LoomCastError(VALIDATION_ERROR, "Supply a workspace to read anchors")
            dna_data, _ = resolve_dna(workspace, state["dna"])
            _, snap = compile_projection(
                state["size"][0],
                state["size"][1],
                state["scene"],
                dna_data,
                occlusion_mode=state["occlusion_mode"],
            )
            anchors = {}
            for key, item in snap["projection"]["anchors"].items():
                if item.get("in_frame"):
                    anchors[key] = {
                        "screen": [round(float(item["screen"][0]), 2), round(float(item["screen"][1]), 2)],
                        "depth": round(float(item["depth"]), 4),
                        "form": item.get("form"),
                        "detail": item.get("detail"),
                    }
            state["landmarks"] = anchors
            state["landmark_count"] = len(anchors)
        return state

    def _apply_lock_toggle(self, cam: dict, old_lock: bool, new_lock: bool) -> dict:
        if "lens" not in cam or _is_ortho_lens(cam["lens"]) or old_lock == new_lock:
            return cam
        cam = deepcopy(cam)
        lens = cam["lens"]
        fov = float(cam.get("fov", _default_fov(lens)))
        extent = float(cam["extent"])
        if old_lock and not new_lock:
            cam["distance"] = _compute_dolly_distance(lens, extent, fov)
        elif not old_lock and new_lock:
            dist = cam.pop("distance", None)
            if dist is not None:
                cam["extent"] = round(float(dist) * 2.0 * tan(radians(fov) / 2.0), 4)
        return cam

    def _validate_scene_constructible(self, dna_data: dict, scene: dict, size: list[int]) -> None:
        """Validate pose rotations, joint hierarchy, expression, detail marks, and gaze against the DNA."""
        try:
            cfg = {"width": int(size[0]), "height": int(size[1])}
            cam = camera_settings(scene, cfg)
            builder = Builder(dna_data, colored_guides=True)
            model, resolved = builder.build(
                scene["model"],
                portrait_neck="Neck" in scene["pose"],
                head_marks=scene.get("head_marks", scene["model"] == "portrait"),
            )
            Projector(
                cam,
                cfg,
                model,
                scene["pose"],
                resolved,
                detail_marks=scene.get("detail_marks", []),
                expression=scene.get("expression", {}),
                gaze=scene.get("gaze"),
                compact_preview=True,
            )
        except LoomCastError:
            raise
        except (ValueError, KeyError, TypeError) as exc:
            raise LoomCastError(VALIDATION_ERROR, f"Invalid scene parameters. {exc}") from exc

    def _set_state_locked(
        self,
        workspace: Workspace,
        *,
        dna: str | None = None,
        scene: dict | None = None,
        size: list[int] | tuple[int, int] | None = None,
        lock_subject_size: bool | None = None,
        view_profile: str | None = None,
        layer_visibility: dict[str, bool] | None = None,
        pen_visibility: dict[str, bool] | None = None,
        layer_opacity: dict[str, float] | None = None,
        occlusion_mode: str | None = None,
        stroke_scale: float | None = None,
        background_mode: str | None = None,
        export_preset: str | None = None,
        expected_revision: int | None = None,
        source: str = "mcp",
        update_anchor: bool | None = None,
    ) -> dict:
        self._check_revision_locked(expected_revision)

        try:
            scene = identifiers.settings(scene)
            layer_visibility = identifiers.keyed(layer_visibility)
            layer_opacity = identifiers.keyed(layer_opacity)
            pen_visibility = identifiers.keyed(pen_visibility)
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        new_dna = self._dna if dna is None else identifiers.character(str(dna))

        new_size = list(self._size) if size is None else list(_validate_size(size))
        new_lock = self._lock_subject_size if lock_subject_size is None else bool(lock_subject_size)
        new_scene = deepcopy(self._scene) if scene is None else deepcopy(scene)

        if "lens" in new_scene.get("camera", {}):
            if scene is None and lock_subject_size is not None:
                new_scene["camera"] = self._apply_lock_toggle(
                    new_scene["camera"], self._lock_subject_size, new_lock
                )
            new_scene["camera"] = normalize_orbit_camera(
                new_scene["camera"], lock_subject_size=new_lock
            )

        try:
            camera_settings(new_scene, {"width": new_size[0], "height": new_size[1]})
        except (ValueError, KeyError, TypeError) as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

        geom_fields_changed = (
            new_dna != self._dna
            or new_scene.get("model") != self._scene.get("model")
            or new_scene.get("pose") != self._scene.get("pose")
            or new_scene.get("expression") != self._scene.get("expression")
            or new_scene.get("gaze") != self._scene.get("gaze")
            or new_scene.get("detail_marks") != self._scene.get("detail_marks")
            or new_scene.get("head_marks") != self._scene.get("head_marks")
        )
        if geom_fields_changed or (scene is not None and source != "ui"):
            dna_data, _ = resolve_dna(workspace, new_dna)
            self._validate_scene_constructible(dna_data, new_scene, new_size)
        elif dna is not None or new_dna not in self._builtin_names:
            resolve_dna(workspace, new_dna)

        new_layer_vis = dict(self._layer_visibility)
        new_pen_vis = dict(self._pen_visibility)
        new_layer_op = dict(self._layer_opacity)
        new_profile = self._view_profile
        new_occ = self._occlusion_mode if occlusion_mode is None else str(occlusion_mode)
        new_stroke_scale = self._stroke_scale if stroke_scale is None else float(stroke_scale)

        try:
            if layer_visibility is not None:
                checked = resolve_display_filters(layer_visibility=layer_visibility)
                for k in layer_visibility:
                    new_layer_vis[k] = checked["layer_visibility"][k]
            if layer_opacity is not None:
                checked = resolve_display_filters(layer_opacity=layer_opacity)
                for k in layer_opacity:
                    new_layer_op[k] = checked["layer_opacity"][k]
            if view_profile is not None:
                checked = resolve_display_filters(view_profile=view_profile)
                new_pen_vis = dict(checked["pen_visibility"])
                new_profile = view_profile
            if pen_visibility is not None:
                checked = resolve_display_filters(pen_visibility=pen_visibility)
                for k in pen_visibility:
                    new_pen_vis[k] = checked["pen_visibility"][k]
                new_profile = _match_view_profile(new_pen_vis)
            resolve_display_filters(
                view_profile=new_profile,
                layer_visibility=new_layer_vis,
                pen_visibility=new_pen_vis,
                layer_opacity=new_layer_op,
                stroke_scale=new_stroke_scale,
                occlusion_mode=new_occ,
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc

        new_bg = self._background_mode if background_mode is None else str(background_mode)
        if new_bg not in BACKGROUND_MODES:
            raise LoomCastError(VALIDATION_ERROR, f"Choose a background_mode from {BACKGROUND_MODES}")
        new_exp = self._export_preset if export_preset is None else str(export_preset)
        if new_exp not in EXPORT_PRESETS:
            raise LoomCastError(VALIDATION_ERROR, f"Choose an export_preset from {EXPORT_PRESETS}")

        self._dna = new_dna
        self._scene = new_scene
        self._size = new_size
        self._lock_subject_size = new_lock
        self._view_profile = new_profile
        self._layer_visibility = new_layer_vis
        self._pen_visibility = new_pen_vis
        self._layer_opacity = new_layer_op
        self._stroke_scale = new_stroke_scale
        self._occlusion_mode = new_occ
        self._background_mode = new_bg
        self._export_preset = new_exp
        self._source = source
        self._revision += 1
        self._updated_at = _now_iso()
        should_anchor = (source in ("mcp", "preset", "init")) if update_anchor is None else bool(update_anchor)
        if should_anchor:
            self._reset_anchor = self._capture_core_locked()
        return self._build_state_locked()

    def set_state(
        self,
        workspace: Workspace,
        *,
        dna: str | None = None,
        scene: dict | None = None,
        size: list[int] | tuple[int, int] | None = None,
        lock_subject_size: bool | None = None,
        view_profile: str | None = None,
        layer_visibility: dict[str, bool] | None = None,
        pen_visibility: dict[str, bool] | None = None,
        layer_opacity: dict[str, float] | None = None,
        occlusion_mode: str | None = None,
        stroke_scale: float | None = None,
        background_mode: str | None = None,
        export_preset: str | None = None,
        expected_revision: int | None = None,
        source: str = "mcp",
        update_anchor: bool | None = None,
    ) -> dict:
        with self._lock:
            state = self._set_state_locked(
                workspace,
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
                background_mode=background_mode,
                export_preset=export_preset,
                expected_revision=expected_revision,
                source=source,
                update_anchor=update_anchor,
            )
        self._notify(state)
        return state

    def _apply_delta_to_scene_locked(
        self,
        workspace: Workspace,
        delta: dict[str, Any],
    ) -> dict[str, Any]:
        unknown = set(delta) - ALLOWED_DELTA_KEYS
        if unknown:
            raise LoomCastError(
                VALIDATION_ERROR,
                f"Unknown adjustment fields {', '.join(sorted(unknown))}",
                hint="Check field names in the stage_adjust tool description.",
                details={"unknown_keys": sorted(unknown)},
            )

        scene = deepcopy(self._scene)
        new_dna = self._dna
        new_lock = self._lock_subject_size
        cam = scene.get("camera", {})
        if "lens" in cam:
            cam = normalize_orbit_camera(cam, lock_subject_size=new_lock)

        if "dna" in delta and delta["dna"] is not None:
            new_dna = str(delta["dna"])
            resolve_dna(workspace, new_dna)

        if "model" in delta and delta["model"] is not None:
            model_name = str(delta["model"])
            if model_name != scene["model"]:
                cur_lens = cam.get("lens", "two_point")
                fresh = make_scene(model_name, cur_lens, self._size[0], self._size[1])
                if "lens" in cam:
                    fresh["camera"] = normalize_orbit_camera(fresh["camera"], lock_subject_size=new_lock)
                    for k in ("yaw", "pitch", "roll"):
                        if k in cam:
                            fresh["camera"][k] = cam[k]
                scene = fresh
                cam = scene["camera"]

        if "lock_subject_size" in delta and delta["lock_subject_size"] is not None:
            target_lock = bool(delta["lock_subject_size"])
            cam = self._apply_lock_toggle(cam, new_lock, target_lock)
            new_lock = target_lock

        if "lens" in delta and delta["lens"] is not None:
            new_lens = str(delta["lens"])
            if new_lens not in ANGLES:
                raise LoomCastError(VALIDATION_ERROR, f"Unknown lens preset {new_lens!r}")
            if "lens" not in cam:
                fresh_cam = make_scene(scene["model"], new_lens, self._size[0], self._size[1])["camera"]
                cam = normalize_orbit_camera(fresh_cam, lock_subject_size=new_lock)
            else:
                yaw0, pitch0 = ANGLES[new_lens]
                cam = {
                    "lens": new_lens,
                    "target": cam["target"],
                    "extent": cam["extent"],
                    "yaw": float(yaw0),
                    "pitch": float(pitch0),
                    "roll": 0.0,
                }
                cam = normalize_orbit_camera(cam, lock_subject_size=new_lock)

        if "lens" in cam:
            if delta.get("yaw") is not None:
                cam["yaw"] = round(_wrap_angle(float(cam["yaw"]) + float(delta["yaw"])), 4)
            if delta.get("pitch") is not None:
                cam["pitch"] = round(_clamp(float(cam["pitch"]) + float(delta["pitch"]), -90.0, 90.0), 4)
            if delta.get("roll") is not None:
                cam["roll"] = round(_wrap_angle(float(cam["roll"]) + float(delta["roll"])), 4)
            if delta.get("fov") is not None:
                lens = cam["lens"]
                if _is_ortho_lens(lens):
                    raise LoomCastError(VALIDATION_ERROR, "Switch to a perspective lens to set fov")
                hi = 180.0 if _is_fisheye_lens(lens) else 178.0
                lo = 20.0 if _is_fisheye_lens(lens) else 2.0
                cam["fov"] = round(_clamp(float(cam.get("fov", _default_fov(lens))) + float(delta["fov"]), lo, hi), 4)
            if delta.get("focal_mm") is not None:
                cam = set_focal_mm(cam, float(delta["focal_mm"]), lock_subject_size=new_lock)
            if delta.get("extent") is not None:
                cam["extent"] = round(max(0.1, float(cam["extent"]) + float(delta["extent"])), 4)
            if delta.get("extent_scale") is not None:
                scale_f = float(number(delta["extent_scale"], 0.1, 10.0, "extent_scale"))
                cam["extent"] = round(max(0.1, float(cam["extent"]) * scale_f), 4)
            if delta.get("distance") is not None:
                lens = cam["lens"]
                if _is_ortho_lens(lens):
                    raise LoomCastError(VALIDATION_ERROR, "Orthographic lenses have no distance control")
                if "distance" not in cam:
                    cam["distance"] = _compute_dolly_distance(lens, float(cam["extent"]), float(cam["fov"]))
                cam["distance"] = round(max(0.1, float(cam["distance"]) + float(delta["distance"])), 4)
                new_lock = False
            if delta.get("target_delta") is not None:
                td = delta["target_delta"]
                if not isinstance(td, (list, tuple)) or len(td) != 3:
                    raise LoomCastError(VALIDATION_ERROR, "Supply target_delta as [dx, dy, dz]")
                cam["target"] = [round(float(cam["target"][i]) + float(td[i]), 5) for i in range(3)]
        elif any(k in delta for k in ("yaw", "pitch", "roll", "fov", "extent", "distance")):
            raise LoomCastError(VALIDATION_ERROR, "Relative orbit adjustments are unavailable for a custom camera")

        scene["camera"] = cam

        # Pose & expression deltas
        pose = scene["pose"]
        if delta.get("jaw_angle") is not None:
            if scene["model"] == "hand":
                raise LoomCastError(VALIDATION_ERROR, "The hand model has no jaw")
            jaw = pose.setdefault("Jaw", {"rotation": [0.0, 0.0, 0.0]})
            rot = list(jaw.get("rotation", [0.0, 0.0, 0.0]))
            rot[0] = round(_clamp(float(rot[0]) + float(delta["jaw_angle"]), 0.0, 45.0), 3)
            jaw["rotation"] = rot

        if delta.get("head_rot") is not None:
            hr = delta["head_rot"]
            if not isinstance(hr, (list, tuple)) or len(hr) != 3 or "Head" not in pose:
                raise LoomCastError(VALIDATION_ERROR, "head_rot requires [dx, dy, dz] and a head in the scene")
            rot = list(pose["Head"].get("rotation", [0.0, 0.0, 0.0]))
            pose["Head"]["rotation"] = [round(float(rot[i]) + float(hr[i]), 3) for i in range(3)]

        if delta.get("neck_rot") is not None:
            nr = delta["neck_rot"]
            if not isinstance(nr, (list, tuple)) or len(nr) != 3 or "Neck" not in pose:
                raise LoomCastError(VALIDATION_ERROR, "neck_rot requires [dx, dy, dz] and a neck in the scene")
            rot = list(pose["Neck"].get("rotation", [0.0, 0.0, 0.0]))
            pose["Neck"]["rotation"] = [round(float(rot[i]) + float(nr[i]), 3) for i in range(3)]

        if delta.get("left_eye_open") is not None or delta.get("right_eye_open") is not None:
            if scene["model"] == "hand":
                raise LoomCastError(VALIDATION_ERROR, "The hand model has no eye openness control")
            expr = scene.setdefault("expression", {})
            if delta.get("left_eye_open") is not None:
                expr["LeftEyeOpenness"] = round(_clamp(float(delta["left_eye_open"]), 0.0, 1.0), 4)
            if delta.get("right_eye_open") is not None:
                expr["RightEyeOpenness"] = round(_clamp(float(delta["right_eye_open"]), 0.0, 1.0), 4)

        if delta.get("gaze_mode") is not None:
            if scene["model"] == "hand":
                raise LoomCastError(VALIDATION_ERROR, "The hand model has no eyes")
            gm = str(delta["gaze_mode"])
            if gm == "straight":
                scene.pop("gaze", None)
            elif gm == "camera":
                scene["gaze"] = {}
            elif gm == "target":
                cur = scene.get("gaze")
                if not isinstance(cur, dict) or "target" not in cur:
                    t = cam["target"]
                    scene["gaze"] = {"target": [float(t[0]), float(t[1]), float(t[2]) + 2.5]}
            else:
                raise LoomCastError(VALIDATION_ERROR, f"Unknown gaze_mode {gm!r}. Choose straight, camera or target")

        if delta.get("gaze_offset") is not None:
            if scene["model"] == "hand":
                raise LoomCastError(VALIDATION_ERROR, "The hand model has no eyes")
            go = delta["gaze_offset"]
            if not isinstance(go, (list, tuple)) or len(go) != 3:
                raise LoomCastError(VALIDATION_ERROR, "Supply gaze_offset as [dx, dy, dz]")
            existing = scene.get("gaze")
            if isinstance(existing, dict) and "target" in existing:
                base = existing["target"]
            else:
                base = cam["target"]
            scene["gaze"] = {"target": [round(float(base[i]) + float(go[i]), 4) for i in range(3)]}

        if "detail_marks" in delta and delta["detail_marks"] is not None:
            allowed = set(available_details(scene["model"]))
            marks = [str(m) for m in delta["detail_marks"] if str(m) in allowed]
            try:
                validate_details(scene["model"], marks, scene.get("expression", {}))
            except ValueError as exc:
                raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
            if marks:
                scene["detail_marks"] = marks
            else:
                scene.pop("detail_marks", None)

        # Display filter updates
        layer_vis = dict(self._layer_visibility)
        if delta.get("show_layers"):
            for layer in delta["show_layers"]:
                if layer not in GUIDE_LAYERS:
                    raise LoomCastError(VALIDATION_ERROR, f"Unknown layer {layer!r}")
                layer_vis[layer] = True
        if delta.get("hide_layers"):
            for layer in delta["hide_layers"]:
                if layer not in GUIDE_LAYERS:
                    raise LoomCastError(VALIDATION_ERROR, f"Unknown layer {layer!r}")
                layer_vis[layer] = False

        return dict(
            dna=new_dna,
            scene=scene,
            lock_subject_size=new_lock,
            view_profile=delta.get("view_profile", None),
            layer_visibility=layer_vis,
            pen_visibility=delta.get("pen_visibility", None),
            layer_opacity=delta.get("layer_opacity", None),
            occlusion_mode=delta.get("occlusion_mode", None),
            stroke_scale=delta.get("stroke_scale", None),
            background_mode=delta.get("background_mode", None),
        )

    def adjust(
        self,
        workspace: Workspace,
        delta: dict[str, Any],
        *,
        expected_revision: int | None = None,
        source: str = "mcp",
    ) -> dict:
        if not isinstance(delta, dict):
            raise LoomCastError(VALIDATION_ERROR, "delta must be a JSON object")
        with self._lock:
            self._check_revision_locked(expected_revision)
            try:
                delta = identifiers.settings(delta)
            except ValueError as exc:
                raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
            kwargs = self._apply_delta_to_scene_locked(workspace, delta)
            state = self._set_state_locked(
                workspace,
                expected_revision=expected_revision,
                source=source,
                update_anchor=(source == "mcp"),
                **kwargs,
            )
        self._notify(state)
        return state

    def extract_preset_data(self, scope: str) -> dict:
        with self._lock:
            if scope == "camera_only":
                return {
                    "camera": deepcopy(self._scene["camera"]),
                    "lock_subject_size": self._lock_subject_size,
                }
            if scope == "camera_and_pose":
                return {
                    "model": self._scene["model"],
                    "scene": deepcopy(self._scene),
                    "camera": deepcopy(self._scene["camera"]),
                    "lock_subject_size": self._lock_subject_size,
                }
            if scope == "full":
                return {
                    "dna": self._dna,
                    "size": list(self._size),
                    "scene": deepcopy(self._scene),
                    "lock_subject_size": self._lock_subject_size,
                    "view_profile": self._view_profile,
                    "layer_visibility": dict(self._layer_visibility),
                    "pen_visibility": dict(self._pen_visibility),
                    "layer_opacity": dict(self._layer_opacity),
                    "stroke_scale": self._stroke_scale,
                    "occlusion_mode": self._occlusion_mode,
                }
            raise LoomCastError(VALIDATION_ERROR, f"Unknown preset scope {scope!r}")

    def apply_preset(
        self,
        workspace: Workspace,
        preset_record: dict,
        *,
        expected_revision: int | None = None,
        source: str = "preset",
    ) -> dict:
        scope = preset_record.get("scope")
        try:
            data = identifiers.settings(preset_record.get("data", {}))
        except ValueError as exc:
            raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
        with self._lock:
            self._check_revision_locked(expected_revision)
            cur_scene = deepcopy(self._scene)
            cur_lock = self._lock_subject_size
            if scope == "camera_only":
                cam = data.get("camera")
                if not isinstance(cam, dict):
                    raise LoomCastError(VALIDATION_ERROR, "Missing camera in camera_only preset")
                cur_scene["camera"] = deepcopy(cam)
                state = self._set_state_locked(
                    workspace,
                    scene=cur_scene,
                    lock_subject_size=data.get("lock_subject_size", cur_lock),
                    expected_revision=expected_revision,
                    source=source,
                    update_anchor=True,
                )
            elif scope == "camera_and_pose":
                if isinstance(data.get("scene"), dict):
                    next_scene = deepcopy(data["scene"])
                else:
                    next_scene = cur_scene
                    if isinstance(data.get("camera"), dict):
                        next_scene["camera"] = deepcopy(data["camera"])
                    if isinstance(data.get("pose"), dict):
                        next_scene["pose"] = deepcopy(data["pose"])
                state = self._set_state_locked(
                    workspace,
                    scene=next_scene,
                    lock_subject_size=data.get("lock_subject_size", cur_lock),
                    expected_revision=expected_revision,
                    source=source,
                    update_anchor=True,
                )
            elif scope == "full":
                data = current_display_settings(data)
                if not isinstance(data.get("scene"), dict):
                    raise LoomCastError(VALIDATION_ERROR, "Missing scene in full preset")
                state = self._set_state_locked(
                    workspace,
                    dna=data.get("dna"),
                    scene=data["scene"],
                    size=data.get("size"),
                    lock_subject_size=data.get("lock_subject_size", cur_lock),
                    view_profile=data.get("view_profile"),
                    layer_visibility=data.get("layer_visibility"),
                    pen_visibility=data.get("pen_visibility"),
                    layer_opacity=data.get("layer_opacity"),
                    stroke_scale=data.get("stroke_scale"),
                    occlusion_mode=data.get("occlusion_mode"),
                    expected_revision=expected_revision,
                    source=source,
                    update_anchor=True,
                )
            else:
                raise LoomCastError(VALIDATION_ERROR, f"Unknown preset scope {scope!r}")
        self._notify(state)
        return state

    def reset_to_anchor(self, workspace: Workspace) -> dict:
        with self._lock:
            anchor = deepcopy(self._reset_anchor)
            state = self._set_state_locked(
                workspace,
                dna=anchor["dna"],
                scene=anchor["scene"],
                size=anchor["size"],
                lock_subject_size=anchor["lock_subject_size"],
                view_profile=anchor["view_profile"],
                layer_visibility=anchor["layer_visibility"],
                pen_visibility=anchor["pen_visibility"],
                layer_opacity=anchor["layer_opacity"],
                stroke_scale=anchor["stroke_scale"],
                occlusion_mode=anchor["occlusion_mode"],
                background_mode=anchor["background_mode"],
                export_preset=anchor["export_preset"],
                source="ui",
                update_anchor=False,
            )
        self._notify(state)
        return state

    def export_current(
        self,
        workspace: Workspace,
        *,
        formats: list[str] | tuple[str, ...] = ("svg_layered", "svg_split", "psd", "png"),
        out_name: str = "stage_export",
        scale: int = 1,
        transparent: bool = True,
        copy_to_clipboard: bool = False,
    ) -> dict:
        state = self.snapshot(workspace)
        measure_vis = state["occlusion_mode"] != "full"
        result = project_guides(
            workspace,
            state["dna"],
            state["scene"],
            state["size"],
            out_name,
            formats=list(formats),
            view_profile=state["view_profile"],
            pen_visibility=state["pen_visibility"],
            layer_visibility=state["layer_visibility"],
            layer_opacity=state["layer_opacity"],
            stroke_scale=state["stroke_scale"],
            occlusion_mode=state["occlusion_mode"],
            measure_visibility=measure_vis,
            scale=scale,
            transparent=transparent,
        )
        result["revision"] = state["revision"]
        if copy_to_clipboard:
            dna_data, _ = resolve_dna(workspace, state["dna"])
            ir, _ = compile_projection(
                state["size"][0],
                state["size"][1],
                state["scene"],
                dna_data,
                measure_visibility=measure_vis,
                occlusion_mode=state["occlusion_mode"],
            )
            from ..render.png_renderer import render_png_bytes
            png_bytes = render_png_bytes(
                ir,
                view_profile=state["view_profile"],
                layer_visibility=state["layer_visibility"],
                pen_visibility=state["pen_visibility"],
                layer_opacity=state["layer_opacity"],
                stroke_scale=state["stroke_scale"],
                occlusion_mode=state["occlusion_mode"],
                scale=scale,
                transparent=transparent,
            )
            result["clipboard"] = copy_png_bytes(png_bytes)
        return result

    def render_thumbnail_bytes(self, workspace: Workspace, *, max_dim: int = 240) -> bytes:
        state = self.snapshot(workspace)
        w, h = state["size"]
        ratio = min(max_dim / max(1, w), max_dim / max(1, h), 1.0)
        tw = max(64, int(round(w * ratio)))
        th = max(64, int(round(h * ratio)))
        dna_data, _ = resolve_dna(workspace, state["dna"])
        ir, _ = compile_projection(
            tw,
            th,
            state["scene"],
            dna_data,
            interactive=True,
            occlusion_mode="full",
        )
        from ..render.png_renderer import render_png_bytes
        return render_png_bytes(
            ir,
            view_profile=state["view_profile"],
            layer_visibility=state["layer_visibility"],
            pen_visibility=state["pen_visibility"],
            layer_opacity=state["layer_opacity"],
            stroke_scale=max(1.0, state["stroke_scale"]),
            occlusion_mode="full",
            scale=1,
            transparent=False,
        )


__all__ = [
    "BACKGROUND_MODES",
    "EXPORT_PRESETS",
    "StageManager",
    "get_focal_mm",
    "normalize_orbit_camera",
    "set_focal_mm",
]
