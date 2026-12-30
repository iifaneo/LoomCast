"""Digital Node Archives. One self-contained, pose-independent JSON per person."""
from math import asin, pi, sin
from pathlib import Path

from .validation import child, keys, read_json, slug
from .eyes import SOLID_ANGLE, eye_dimensions
from .lids import LID_ANGLES, LID_PINS, lid_controls
from .solids import Profile
from .space import scalar, vector

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
BUILTIN_DNA_DIR = ASSETS_DIR / "dna"
NODE_FIELDS_PATH = ASSETS_DIR / "schema" / "node_fields.json"

FIELDS = read_json(NODE_FIELDS_PATH)
OPTIONAL_NODES = frozenset(
    name for kind, group in FIELDS.items() if kind.startswith("optional_")
    for name in group
)
NODE_NAMES = frozenset(name for group in FIELDS.values() for name in group) - OPTIONAL_NODES
ANGULAR_FIELDS = frozenset((*LID_ANGLES, SOLID_ANGLE))
LEGACY_EYES = frozenset("眼."+k for k in LID_PINS)
FORMAT = "Digital Node Archive"


def required_fields(nodes):
    """Legacy eyelid controls are read as one group."""
    if nodes.keys().isdisjoint(LID_ANGLES) and not LEGACY_EYES.isdisjoint(nodes):
        return (NODE_NAMES - set(LID_ANGLES)) | LEGACY_EYES
    return NODE_NAMES


def validate_dna(data, name):
    keys(data, {"format", "version", "character", "description", "references",
                "calibration", "detail_version", "nodes"})
    if data.get("format") != FORMAT or any(type(data.get(k)) is not int or data[k] != 1
                                           for k in ("version", "detail_version")):
        raise ValueError("需要版本 1 的 Digital Node Archive 和细节定位数据")
    if data.get("character") != slug(name):
        raise ValueError(f"DNA 的 character 应为 {name}")
    if data.get("calibration") not in ("未校准", "已校准"):
        raise ValueError("DNA 校准状态应为未校准或已校准")
    if "description" in data and not isinstance(data["description"], str):
        raise ValueError("DNA description 应为文字")
    refs = data.get("references")
    if not isinstance(refs, list) or any(not isinstance(r, str) or not r.strip() for r in refs):
        raise ValueError("DNA references 应为参考来源列表")
    if data["calibration"] == "已校准" and not refs:
        raise ValueError("已校准 DNA 需要在 references 记录量取依据")
    nodes = data.get("nodes")
    if not isinstance(nodes, dict):
        raise ValueError("DNA nodes 应为字段表")
    required = required_fields(nodes)
    allowed = required | OPTIONAL_NODES
    keys(nodes, allowed)
    missing = required - nodes.keys()
    if missing:
        raise ValueError("DNA 缺少节点 " + "、".join(sorted(missing)))
    for field_type, names in FIELDS.items():
        kind = field_type.removeprefix("optional_")
        for key in names:
            if key not in nodes:
                continue
            value = nodes[key]
            try:
                if kind == "scalar":
                    scalar(value)
                elif kind in ("vector2", "vector3"):
                    v = vector(value, int(kind[-1]))
                    if (key.endswith(".半轴") or key == "头.颅球宽深") and min(v) <= 0:
                        raise ValueError("半轴须为正")
                    if key == "头.下颌角" and not -1 <= v[1] <= 1:
                        raise ValueError("下颌角的截面高度须在 [-1,1] 内")
                elif not isinstance(value, list) or len(value) < 2:
                    raise ValueError("需要截面或路径点数组")
                elif kind == "profile":
                    Profile(value)
                else:
                    for row in value:
                        vector(row)
            except ValueError as error:
                raise ValueError(f"DNA 节点 {key} 无效。{error}") from error
    if nodes["头.后颅深度比"] <= 0 or not 0 < nodes["头.侧削位置"] < 1:
        raise ValueError("DNA 后颅深度比须为正，侧削位置应在 (0,1) 内")
    if any(not -1 < nodes[k] < 1 for k in ("指.节面高度", "指.末节面高度")):
        raise ValueError("DNA 指节面应位于两个端面之间")
    eye_dimensions(nodes.__getitem__)
    lid_controls(nodes.__getitem__, nodes)
    return data


def import_nodes(nodes) -> list[str]:
    """Convert retired fields in the working copy only. Return list of migrated/dropped keys."""
    migrated: list[str] = []
    for retired in ("头.颌角", "头.颌底"):
        if retired in nodes:
            nodes.pop(retired)
            migrated.append(f"removed:{retired}")
    if "眼.虹膜半径比" in nodes and SOLID_ANGLE not in nodes:
        r = scalar(nodes.get("眼.球半径比"))
        iris = scalar(nodes.pop("眼.虹膜半径比"))
        if not 0 < iris < r:
            raise ValueError("旧档虹膜半径须大于零且小于眼球半径")
        nodes[SOLID_ANGLE] = 4*pi*sin(.5*asin(iris/r))**2
        migrated.append("converted:眼.虹膜半径比->眼.虹膜立体角")
        for old in ("眼.瞳孔立体角", "眼.瞳孔半径比", "眼.瞳孔纵半径比"):
            if old in nodes:
                nodes.pop(old)
                migrated.append(f"removed:{old}")
    return migrated


def load_dna_file(path: Path | str, name: str | None = None) -> dict:
    data = read_json(path)
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if isinstance(nodes, dict):
        import_nodes(nodes)
    if name is None and isinstance(data, dict):
        name = data.get("character")
    return validate_dna(data, name)


def builtin_catalog() -> list[str]:
    return [p.stem for p in sorted(BUILTIN_DNA_DIR.glob("*.json")) if p.is_file()]


def load_builtin_dna(name: str) -> dict:
    path = child(BUILTIN_DNA_DIR, slug(name) + ".json")
    if not path.is_file():
        raise ValueError(f"找不到内置人物 DNA {name}")
    return load_dna_file(path, name)


class Nodes:
    """A model's scratch table, with derived mirror points and usage tracking."""
    def __init__(self, dna):
        self.values = dna["nodes"].copy()
        self.details = dna.get("detail_version") == 1
        self.used = set()

    def value(self, name):
        if name not in self.values:
            raise ValueError(f"DNA 缺少节点 {name}，无法投影")
        self.used.add(name)
        return self.values[name]

    def point(self, key):
        return vector(self.value(key))
