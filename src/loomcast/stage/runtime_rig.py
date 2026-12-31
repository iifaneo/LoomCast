"""Private geometry tables for a validated workspace character.

Use the same compilers and formats as the shipped rigs. Tables travel inside
the inherited, delete-on-close canvas packet. No executable or shared cache
files are ever taken from the character directory.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO

from ..core.dna import builtin_catalog
from ..core.validation import slug
from ..services.dna_service import resolve_dna
from .portable import MAX_META, canvas_geometry, write_packet
from .state import StageManager


class _Table:
    def __init__(self, tables, suffix):
        self.tables, self.suffix = tables, suffix

    def with_suffix(self, suffix):
        return _Table(self.tables, suffix)

    def write_bytes(self, data):
        if not 0 < len(data) <= MAX_META:
            raise ValueError("Canvas binding data exceeds the limit")
        self.tables[self.suffix] = data

    @contextmanager
    def open(self, mode):
        if mode != "wb":
            raise ValueError("Binding tables require a binary output stream")
        with BytesIO() as stream:
            yield stream
            self.write_bytes(stream.getvalue())


def _neutral(state):
    scene = deepcopy(state["scene"])
    rig = StageManager(dna=state["dna"], model=scene["model"], lens=scene["camera"]["lens"]).snapshot()
    neutral = rig["scene"]
    if scene["model"] != "hand":
        for key in ("expression", "gaze"):
            scene.pop(key, None)
        hinge = scene["pose"].pop("Jaw", {})
        if hinge:
            angle, y, z = hinge["rotation"]
            if len(hinge) != 1 or not 0 <= angle <= 45 or y or z:
                return None
        for key in ("Head", "Neck"):
            if key in scene["pose"] and key in neutral["pose"]:
                reference = neutral["pose"][key].get("rotation")
                if reference is None:
                    scene["pose"][key].pop("rotation", None)
                else:
                    scene["pose"][key]["rotation"] = reference
    scene.pop("detail_marks", None)
    scene["camera"] = neutral["camera"]
    return rig if scene == neutral else None


def compile_tables(state, dna):
    from .bindings import write_bindings

    rig = _neutral(state)
    if rig is None:
        return None
    cache = canvas_geometry(rig, dna)
    tables = {}
    write_bindings(_Table(tables, ".lcj"), rig, dna, cache)
    blobs = [tables[suffix] for suffix in (".lcd", ".lcv", ".lcp")]
    if cache.motion:
        blobs.append(tables[".lcj"])
    return cache, blobs


def _stamp(path):
    st = path.stat()
    # Windows FILETIME is measured in 100 ns ticks since 1601.
    return [st.st_mtime_ns // 100 + 116444736000000000, st.st_size]


def write_resident(stream, workspace, payload, preview=None):
    state = payload["state"]
    name = state["dna"]
    custom = name not in builtin_catalog()
    if custom:
        path = workspace.safe_under(workspace.dna_dir, slug(name) + ".json")
        initial = _stamp(path)
    dna, _ = resolve_dna(workspace, name)
    tables = ()
    geometry = None
    if custom:
        try:
            compiled = compile_tables(state, dna)
        except (ValueError, KeyError, TypeError, ArithmeticError, RuntimeError):
            # A legacy rig can still orbit with its exact world coordinates.
            compiled = None
        if compiled is not None:
            geometry, tables = compiled
            payload = {**payload, "tables": [len(v) for v in tables]}
        elif state["occlusion_mode"] != "full":
            raise ValueError("This occlusion mode requires the full editor")
        payload = {**payload, "stamp": initial}
    if geometry is None:
        geometry = canvas_geometry(state, dna)
    if custom and initial != _stamp(path):
        raise ValueError("The character changed during loading")
    stream.seek(0)
    write_packet(stream, payload, geometry)
    for data in tables:
        stream.write(data)
    if preview is not None:
        write_packet(stream, {}, preview)
    stream.truncate()
    stream.flush()
