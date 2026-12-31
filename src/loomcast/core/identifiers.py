"""Read pre-English v1 identifiers without modifying user content or source files.

Only known schema slots accept aliases. Character names other than the two
reserved templates, paths, notes, references and arbitrary JSON stay untouched.
"""
from functools import lru_cache
import json
from pathlib import Path
import re

NAMES_FILE = Path(__file__).resolve().parents[1] / "assets" / "i18n" / "zh_names.json"
_SECTION = re.compile(r"(.+)\[([0-9]+)\](.+)")
_ENDPOINTS = ("Left", "Right", "Front", "Back")


@lru_cache(maxsize=1)
def localized_names() -> dict[str, str]:
    return json.loads(NAMES_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    names = localized_names()
    result = {label: key for key, label in names.items()}
    if len(result) != len(names):
        raise ValueError("Duplicate legacy identifier in the translation catalog")
    return result


def identifier(value):
    """Translate exact identifiers, indexed controls and section endpoints."""
    if not isinstance(value, str) or value.isascii():
        return value
    aliases = _aliases()
    if value in aliases:
        return aliases[value]
    base, bracket, suffix = value.partition("[")
    if bracket and base in aliases and re.fullmatch(r"\d+\](?:\[\d+\])*", suffix):
        return aliases[base] + bracket + suffix
    match = _SECTION.fullmatch(value)
    if match:
        part, index, end = match.groups()
        names = localized_names()
        for form in ("Head", "Neck"):
            if part == names[form] + names["Section"]:
                for side in _ENDPOINTS:
                    direction = side + "End"
                    if end == names[direction]:
                        return f"{form}Section[{index}]{direction}"
    return value


def character(value):
    name = identifier(value)
    return name if name in ("base_female", "base_male") else value


def keyed(values):
    """Reject mixed-language duplicates instead of losing one value."""
    if not isinstance(values, dict):
        return values
    result = {}
    for key, value in values.items():
        translated = identifier(key)
        if translated in result:
            raise ValueError(f"Duplicate identifier after conversion: {translated}")
        result[translated] = value
    return result


def archive(data):
    if not isinstance(data, dict):
        return data
    result = data.copy()
    if "character" in result:
        result["character"] = character(result["character"])
    if "calibration" in result:
        result["calibration"] = identifier(result["calibration"])
    if "nodes" in result:
        result["nodes"] = keyed(result["nodes"])
    return result


def settings(data):
    """Normalize scenes, stage deltas, preset data and measurement views."""
    if not isinstance(data, dict):
        return data
    result = data.copy()
    if "dna" in result:
        result["dna"] = character(result["dna"])
    for key in ("model", "lens", "lens_override"):
        if key in result:
            result[key] = identifier(result[key])
    for key in ("pose", "expression", "layer_visibility", "layer_opacity", "pen_visibility",
                "observed", "register", "check", "adjust"):
        if key in result:
            result[key] = keyed(result[key])
    for key in ("detail_marks", "show_layers", "hide_layers"):
        if isinstance(result.get(key), list):
            result[key] = [identifier(item) for item in result[key]]
    for key in ("camera", "scene", "display_filters"):
        if isinstance(result.get(key), dict):
            result[key] = settings(result[key])
    if isinstance(result.get("views"), list):
        result["views"] = [settings(v) for v in result["views"]]
    return result


def preset(record):
    if isinstance(record, dict) and "data" in record:
        return dict(record, data=settings(record["data"]))
    return record


def anchors(values):
    result = {}
    for key, original in keyed(values).items():
        pin = original.copy()
        for attr in ("form", "detail", "attachment", "param", "side"):
            if attr in pin:
                pin[attr] = identifier(pin[attr])
        for attr in ("blocked_by", "chord"):
            if isinstance(pin.get(attr), list):
                pin[attr] = [identifier(v) for v in pin[attr]]
        result[key] = pin
    return result


def guide_ir(ir):
    """Read the three active layers of a previously saved guide snapshot."""
    result = ir.copy()
    result["layers"] = [identifier(k) for k in ir["layers"] if identifier(k) != "Markers"]
    strokes = []
    for original in ir["strokes"]:
        if identifier(original["layer"]) == "Markers":
            continue
        stroke = original.copy()
        for key in ("layer", "pen", "part"):
            if key in stroke:
                stroke[key] = identifier(stroke[key])
        strokes.append(stroke)
    result["strokes"] = strokes
    return result
