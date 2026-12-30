"""Default poses and framing. The standalone neck faces world axes, other joints use their parent."""
from .details import validate_details
from .models import DIGITS, KINDS, SIDES
from .space import Camera, preset
from .validation import keys

FRAMES = {
    "头像": ("头", [0, 0, 0], 1.45),
    "手部": ("掌", [0, -.168, 0], 1.04),
    "全身": ("骨盆", [0, -.05, 0], 9.45),
    "半身": ("骨盆", [0, 1.56, 0], 5.87),
}


def natural_pose(model):
    pose = {FRAMES[model][0]: {"position": [0, 0, 0], "rotation": [0, 0, 0]}}
    if model == "头像":
        pose["颈"] = {"rotation": [0, 0, 0]}
    if model in ("全身", "半身"):
        for side, sign in zip(SIDES, (-1, 1)):
            pose[side+"上臂"] = {"rotation": [2, 0, 10*sign]}
            pose[side+"前臂"] = {"rotation": [-12, 0, -5*sign]}
            pose[side+"掌"] = {"rotation": [5, -55*sign, -5*sign]}
            if model == "全身":
                pose[side+"大腿"] = {"rotation": [0, 0, 3*sign]}
                pose[side+"小腿"] = {"rotation": [3, 0, -3*sign]}
                pose[side+"足"] = {"rotation": [-3, 9*sign, 0]}
        pose["头"] = {"rotation": [0, -6, 0]}
    hands = SIDES if model in ("全身", "半身") else [""] if model == "手部" else []
    for side in hands:
        sign = -1 if side == "右" else 1
        for finger, angle in zip(DIGITS, (-39, -8, -1, 6, 16)):
            bend = -13 if finger == "拇指" else -4
            pose[side+finger+"近节"] = {"rotation": [bend, 0, sign*angle]}
            if finger == "拇指":
                pose[side+finger+"末节"] = {"rotation": [-12, 0, sign*8]}
            else:
                pose[side+finger+"中节"] = {"rotation": [-8, 0, 0]}
                pose[side+finger+"末节"] = {"rotation": [-6, 0, 0]}
    return pose


def make_scene(model, lens, width, height):
    if model not in KINDS:
        raise ValueError(f"请指定模型 {KINDS}")
    _, target, extent = FRAMES[model]
    if model in ("手部", "头像"):
        extent *= max(1., .92*height/width)
    elif model in ("全身", "半身"):
        extent *= max(1., (.58 if model == "全身" else .81)*height/width)
    return {"version": 1, "model": model, "pose": natural_pose(model),
            "camera": dict(lens=lens, target=list(target), extent=extent)}


def camera_settings(scene, config, lens=None):
    keys(scene, {"version", "model", "pose", "camera", "detail_marks", "expression", "gaze", "head_marks"})
    if "head_marks" in scene and (scene["model"] != "头像" or type(scene["head_marks"]) is not bool):
        raise ValueError("head_marks 只控制头像颏底与最低点读数")
    if "gaze" in scene:
        if scene["model"] == "手部":
            raise ValueError("独立手部没有眼球")
        keys(scene["gaze"], {"target"})
    validate_details(scene["model"], scene.get("detail_marks", []), scene.get("expression", {}))
    if scene.get("version") != 1:
        raise ValueError("scene.json 的版本应为 1")
    settings = scene["camera"].copy()
    if "lens" in settings:
        keys(settings, {"lens", "target", "extent", "yaw", "pitch", "roll", "fov", "distance"})
    else:
        keys(settings, {"eye", "target", "up", "near", "far", "center", "type", "focal_px", "fov_y", "px_per_unit"})
    if lens:
        if "lens" not in settings:
            raise ValueError("自定义相机请直接编辑 scene.json")
        settings = dict(lens=lens, target=settings["target"], extent=settings["extent"])
    if "lens" in settings:
        settings = preset(settings.pop("lens"), height=config["height"], **settings)
    Camera.create(settings, config["width"], config["height"])
    return settings
