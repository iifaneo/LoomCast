"""Default poses and framing. The standalone neck faces world axes, other joints use their parent."""
from . import identifiers
from .details import validate_details
from .models import DIGITS, KINDS, SIDES
from .space import Camera, preset
from .validation import keys

FRAMES = {
    "portrait": ("Head", [0, 0, 0], 1.45),
    "hand": ("Palm", [0, -.168, 0], 1.04),
    "full_body": ("Pelvis", [0, -.05, 0], 9.45),
    "half_body": ("Pelvis", [0, 1.56, 0], 5.87),
}


def natural_pose(model):
    pose = {FRAMES[model][0]: {"position": [0, 0, 0], "rotation": [0, 0, 0]}}
    if model == "portrait":
        pose["Neck"] = {"rotation": [0, 0, 0]}
    if model in ("full_body", "half_body"):
        for side, sign in zip(SIDES, (-1, 1)):
            pose[side+"UpperArm"] = {"rotation": [2, 0, 10*sign]}
            pose[side+"Forearm"] = {"rotation": [-12, 0, -5*sign]}
            pose[side+"Palm"] = {"rotation": [5, -55*sign, -5*sign]}
            if model == "full_body":
                pose[side+"Thigh"] = {"rotation": [0, 0, 3*sign]}
                pose[side+"Calf"] = {"rotation": [3, 0, -3*sign]}
                pose[side+"Foot"] = {"rotation": [-3, 9*sign, 0]}
        pose["Head"] = {"rotation": [0, -6, 0]}
    hands = SIDES if model in ("full_body", "half_body") else [""] if model == "hand" else []
    for side in hands:
        sign = -1 if side == "Right" else 1
        for finger, angle in zip(DIGITS, (-39, -8, -1, 6, 16)):
            bend = -13 if finger == "Thumb" else -4
            pose[side+finger+"Proximal"] = {"rotation": [bend, 0, sign*angle]}
            if finger == "Thumb":
                pose[side+finger+"Distal"] = {"rotation": [-12, 0, sign*8]}
            else:
                pose[side+finger+"Middle"] = {"rotation": [-8, 0, 0]}
                pose[side+finger+"Distal"] = {"rotation": [-6, 0, 0]}
    return pose


def make_scene(model, lens, width, height):
    model, lens = identifiers.identifier(model), identifiers.identifier(lens)
    if model not in KINDS:
        raise ValueError(f"Choose a model from {KINDS}")
    _, target, extent = FRAMES[model]
    if model in ("hand", "portrait"):
        extent *= max(1., .92*height/width)
    elif model in ("full_body", "half_body"):
        extent *= max(1., (.58 if model == "full_body" else .81)*height/width)
    return {"version": 1, "model": model, "pose": natural_pose(model),
            "camera": dict(lens=lens, target=list(target), extent=extent)}


def camera_settings(scene, config, lens=None):
    keys(scene, {"version", "model", "pose", "camera", "detail_marks", "expression", "gaze", "head_marks"})
    if "head_marks" in scene and (scene["model"] != "portrait" or type(scene["head_marks"]) is not bool):
        raise ValueError("head_marks controls only the chin bottom and lowest point in portrait mode")
    if "gaze" in scene:
        if scene["model"] == "hand":
            raise ValueError("The standalone hand model has no eyes")
        keys(scene["gaze"], {"target"})
    validate_details(scene["model"], scene.get("detail_marks", []), scene.get("expression", {}))
    if scene.get("version") != 1:
        raise ValueError("scene.json must use version 1")
    settings = scene["camera"].copy()
    if "lens" in settings:
        keys(settings, {"lens", "target", "extent", "yaw", "pitch", "roll", "fov", "distance"})
    else:
        keys(settings, {"eye", "target", "up", "near", "far", "center", "type", "focal_px", "fov_y", "px_per_unit"})
    if lens:
        if "lens" not in settings:
            raise ValueError("Edit scene.json directly for a custom camera")
        settings = dict(lens=lens, target=settings["target"], extent=settings["extent"])
    if "lens" in settings:
        settings = preset(settings.pop("lens"), height=config["height"], **settings)
    Camera.create(settings, config["width"], config["height"])
    return settings
