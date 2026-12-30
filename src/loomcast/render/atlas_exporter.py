"""Offline single-file HTML landmark atlas exporter (zero Krita or Qt dependencies)."""
import json
from math import dist
from pathlib import Path

from ..core.construction import Construction
from ..core.eyes import SOLID_ANGLE
from ..core.lids import LID_ANGLES, LID_CONTROLS, LID_PINS, lid_controls
from ..core.models import Builder
from ..core.projection import compile_projection
from ..core.space import Camera
from ..core.validation import file_sha256, write_text_atomic
from ..errors import CONFLICT_OR_EXISTS, VALIDATION_ERROR, LoomCastError

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "atlas"
ATLAS_SIZE = (1000, 1200)
ATLAS_ANGLES = {"正面": 0, "斜面": 40, "侧面": 90, "后斜": 145}

GUIDES = {
    "头.颅球宽深": ["正中大圆", "额顶冠状截圈", "眉线赤道"],
    "头.侧削位置": ["左侧削圆", "右侧削圆"],
    "头.后颅深度比": ["后颅正中弧", "顶后横弧", "耳后横弧"],
    "头.耳根": ["两耳轴", "左耳块", "右耳块"],
    "头.下颌角": [side + k for side in "左右" for k in ("耳前分面", "颊侧")],
    "耳.半轴": ["左耳块", "右耳块"],
    "耳.耳屏": [side + k for side in "左右" for k in ("耳块", "耳前分面")],
    "头.内眦": [side + k + "内直线" for side in "左右" for k in ("上睑", "下睑")],
    "头.外眦": [side + k + "外球弧" for side in "左右" for k in ("上睑", "下睑")],
    "头.眼窝": [side + k for side in "左右" for k in ("眼球截圈", "眼球赤道", "眼球垂直中线")],
    "眼.球半径比": [side + k for side in "左右" for k in ("眼球截圈", "眼球赤道", "眼球垂直中线")],
    "眼.外眦退深比": [side + k + "外球弧" for side in "左右" for k in ("上睑", "下睑")],
    **{
        "眼." + k + s: [side + name for side in "左右" for name in (k + "定高弧", k + "内直线", k + "外球弧", "眼球垂直中线")]
        for k in ("上睑", "下睑")
        for s in ("随动比", "切面角")
    },
    "眼.闭合切面角": [side + k for side in "左右" for k in ("闭眼定高弧", "闭眼内直线", "闭眼外球弧", "眼球垂直中线")],
    SOLID_ANGLE: ["左虹膜截圈", "右虹膜截圈"],
    "颈.上截环": ["颈上截环"],
    "躯干.截面环": ["颈中截环"],
    **{"头." + k: ["头·头." + k] for k in ("中线", "眼环", "鼻底环")},
}

RELATED = {
    "头.半轴": "颅顶、双颞点、颏点、枕后点、颏底、头面最低点",
    "头.颅球宽深": "颅心",
    "头.后颅深度比": "顶后点、枕后点、枕底点、双耳后颅面、双顶侧点",
    "耳.半轴": "双耳上缘、双耳垂、双耳屏、双耳后缘",
    "中心": "双耳根",
    "颈.颅底": "头根",
    "颈.半轴": "头根、颈根、颈前、枕下",
    "颈.上截环": "双颈侧肌方向·颈上截环",
    "躯干.截面环": "双颈侧肌方向·颈中截环",
    "胸廓.半轴": "胸骨窝、颈根",
    "胸廓.颈窝": "颈根",
    "胸廓.胸骨窝": "胸骨窝",
    "眼.球半径比": "双眼球心、双虹膜心",
    "眼.外眦退深比": "双内眦、双外眦",
    "眼.上睑随动比": "双上睑峰、双睑褶",
    "眼.下睑随动比": "双下睑低点",
    SOLID_ANGLE: "双虹膜左、双虹膜右、双虹膜上、双虹膜下",
}


def _expand(names: str):
    for name in names.split("、"):
        if name.startswith("双"):
            yield "左" + name[1:]
            yield "右" + name[1:]
        else:
            yield name


def glossary() -> tuple[dict, dict, dict]:
    fields: dict = {}
    units: dict = {}
    levels: dict = {"头": {}, "颈": {}}
    notes: dict = {}
    group = ""
    text = (ASSETS_DIR / "landmarks.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("## "):
            group = line[3:]
        if not line.startswith("| "):
            continue
        cells = [c.strip().replace("`", "").replace("**", "") for c in line.strip("|").split("|")]
        label = cells[0]
        if len(cells) == 4 and line.startswith("| `"):
            _, name, kind, body = cells
            if label in fields:
                raise ValueError(f"重复的字段 {label}")
            unit = kind.split(" · ")[0].removesuffix("路径")
            is_path = label in GUIDES and label not in RELATED and name in GUIDES[label]
            pins = [] if label.endswith(".截面") or is_path else list(_expand(RELATED.get(label, name)))
            fields[label] = dict(
                group=group,
                key=label,
                name=name,
                kind=kind,
                body=body,
                unit=units.get("盒" if unit.endswith("盒") else unit, ""),
                paths=GUIDES.get(label, []),
                related=label in RELATED,
                pins=pins,
            )
        elif group == "坐标与读数" and len(cells) == 2:
            units[label] = cells[1]
        elif group == "只在投影里找的点" and label not in ("派生点", "---") and "…" not in label:
            notes.update({pin: cells[1] for pin in _expand(label)})
        elif label[0] in "−0123456789":
            levels["头" if group.startswith("头体") else "颈"][float(label.replace("−", "-"))] = cells[1]
    return fields, levels, notes


def archive_fields(fields: dict, nodes: dict) -> dict:
    """Keep the actual stored keys on a legacy archive, without converting any values."""
    if LID_ANGLES[0] in nodes:
        return fields
    pins = dict(zip(LID_ANGLES, LID_PINS, strict=True))
    result = {}
    for key, item in fields.items():
        if key in pins:
            key = "眼." + pins[key]
            item = dict(
                item,
                key=key,
                kind="旧档 · 只读",
                unit="[弦位置, 高度比, 前突比]",
                body="兼容投影用高度比与球半径比推导切面角。原三元组只供核对，不写成新版节点。",
            )
        result[key] = item
    return result


def view_for(dna: dict, angle: float, used: set, *, closed: bool = False) -> tuple[dict, dict]:
    w, h = ATLAS_SIZE
    scene = dict(
        version=1,
        model="头像",
        pose={"头": {"position": [0, 0, 0]}, "颈": {"rotation": [0, 0, 0]}},
        camera=dict(lens="平行", yaw=angle, target=[0, -0.205, 0], extent=1.78),
    )
    model, nodes = Builder(dna).build("头像", portrait_neck=True)
    tree = Construction(model["forms"], scene["pose"], nodes)
    # A finite target at socket height keeps the neutral lid pitch exactly zero.
    scene["gaze"] = {"target": [0, tree.anchors["右眼窝"]["world"][1], 25]}
    if closed:
        scene["expression"] = {side + "眼开度": 0 for side in "左右"}
    ir, snap = compile_projection(w, h, scene, dna, used_nodes=used)
    p = snap["projection"]
    paths = [
        [
            st["part"],
            st["layer"],
            [[round(x, 1), round(y, 1)] for x, y in st["points"]],
            st["color"],
            st["opacity"],
            st["width"],
        ]
        for st in ir["strokes"]
        if st["layer"] in ("结构", "切面")
    ]
    pins = {
        k: [round(t, 2) for t in v["screen"]]
        for k, v in p["anchors"].items()
        if v["screen"] and v.get("detail") != "切面取样"
    }
    for name in ("左侧削心", "右侧削心"):
        pins[name] = p["cranium"][name]["screen"]
    cam = Camera.create(snap["camera"], w, h)
    profiles = {}
    for part in ("头", "颈"):
        form = tree.forms[part]
        profiles[part] = []
        for y, *_ in dna["nodes"][part + ".截面"]:
            points = [cam.screen(cam.camera(form.world((lon, y, 0), "surface"))) for lon in (-90, 90, 0, 180)]
            profiles[part].append([[round(px, 2), round(py, 2)] for px, py in points])
    eyes = {}
    for side, eye in p["face"]["openings"].items():
        eyes[side] = {key: eye[key] for key in ("equator_heights", "openness", "pitch_deg")}
        a, b = (p["anchors"][name]["world"] for name in eye["corners"])
        eyes[side]["width"] = dist(a, b)
        eyes[side]["iris"] = p["eyes"]["spheres"][side]["iris"]
    roots = {k: v["root"] for k, v in p["cranium"]["hair"].items()}
    return dict(pins=pins, paths=paths, profiles=profiles, eyes=eyes), roots


def portrait(dna: dict, fields: dict, levels: dict) -> dict:
    used: set[str] = set()
    views, closed = {}, {}
    roots = {}
    for name, angle in ATLAS_ANGLES.items():
        views[name], roots = view_for(dna, angle, used)
        closed[name], _ = view_for(dna, angle, used, closed=True)
    nodes = dna["nodes"]
    fields = archive_fields(fields, nodes)
    expected = used | (set(LID_CONTROLS) - nodes.keys())
    if fields.keys() != expected:
        raise ValueError(f"实际读取的节点与定位表不匹配，请核对 {fields.keys() ^ expected}")
    indexed = set(roots.values())
    for key, entry in fields.items():
        if not entry["pins"] and not entry["paths"] and not key.endswith(".截面"):
            raise ValueError(f"找不到 {key} 的定位点")
        indexed.update(entry["pins"])
    for group in (views, closed):
        for name, view in group.items():
            if view["pins"].keys() != indexed:
                raise ValueError(f"{name} 定位点与逐点表不一致 {view['pins'].keys() ^ indexed}")
    values = {k: nodes.get(k) for k in fields}
    defaults = {
        k: v
        for k, v in zip(LID_CONTROLS, lid_controls(nodes.__getitem__, nodes), strict=True)
        if k not in nodes
    }
    rows = {
        part: [levels[part].get(y, "按本档案的高度判断") for y, *_ in values[part + ".截面"]]
        for part in ("头", "颈")
    }
    return dict(
        values=values,
        defaults=defaults,
        views=views,
        closed=closed,
        roots=roots,
        rows=rows,
        legacy=LID_ANGLES[0] not in nodes,
        calibration=dna["calibration"],
    )


def build_atlas_html(dnas: list[dict]) -> tuple[str, dict]:
    """Compile one or more head/neck DNA archives into a standalone offline HTML atlas."""
    if not dnas:
        raise LoomCastError(VALIDATION_ERROR, "生成图谱至少需要一份 DNA")
    try:
        base_fields, levels, notes = glossary()
        fields = archive_fields(base_fields, dnas[0]["nodes"])
        people = {d["character"]: portrait(d, base_fields, levels) for d in dnas}
    except ValueError as exc:
        raise LoomCastError(VALIDATION_ERROR, str(exc)) from exc
    data = json.dumps(
        dict(fields=list(fields.values()), people=people, notes=notes),
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).replace("<", "\\u003c")
    template = (ASSETS_DIR / "atlas.html").read_text(encoding="utf-8")
    html = template.replace("<!--projection-data-->", data)
    pin_count = len(next(iter(people.values()))["views"]["正面"]["pins"])
    meta = {
        "characters": list(people.keys()),
        "field_count": len(fields),
        "angles": list(ATLAS_ANGLES.keys()),
        "coverage": {
            "fields": len(fields),
            "pins_per_view": pin_count,
            "angles": len(ATLAS_ANGLES),
            "legacy": any(p["legacy"] for p in people.values()),
        },
    }
    return html, meta


def export_atlas_html(dnas: list[dict], out_path: Path | str) -> dict:
    """Write a new standalone offline HTML atlas without overwriting existing files."""
    target = Path(out_path)
    if target.exists():
        raise LoomCastError(
            CONFLICT_OR_EXISTS,
            f"图谱文件已存在: {target.name}",
            hint="请更换 out_name 以避免覆盖已有图谱。",
            details={"path": str(target)},
        )
    html, meta = build_atlas_html(dnas)
    write_text_atomic(target, html, encoding="utf-8")
    return {
        "path": str(target),
        "sha256": file_sha256(target),
        "bytes": target.stat().st_size,
        **meta,
    }
