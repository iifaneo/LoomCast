"""Signed zero on a clip edge is part of the IR digest.

The three-layer v0.4.4 fixtures were checked vertex by vertex against the original
snapshots before replacing only the identifiers and recomputing their digests.
"""
import sys

import pytest

from loomcast.core import compile_projection, load_builtin_dna, make_scene
from loomcast.core.details import available


@pytest.mark.parametrize("model,lens,dna,w,h,extent,yaw,pitch,roll,mode,digest", [
    ("portrait", "telephoto", "base_female", 1204, 1061, .7949366315553076, -121.50818203299636,
     -10.241205465030106, -42.07188150348249, "dim_occluded",
     "2b027894561036a23a56bfb95bbcfb501bd9dd44cf1b93cdc534ab23b6f29f62"),
    ("portrait", "wide", "base_male", 813, 911, 1.262826554208033, 19.13658447258308,
     46.23176795460185, 7.8999249284445625, "visible_only",
     "731b898e99b955de19021094946ca6576da431408f7b8cf17bdd4676e9b0239a"),
    ("full_body", "isometric", "base_male", 512, 1556, 10.497263960592242, 113.50956921750549,
     3.781843306089513, -25.837903671224197, "full",
     "37d33f64f938c164a202f45b9abf4aeb9a40547c9b670d24579b1892fba4fc07"),
    ("portrait", "wide", "base_female", 1236, 985, .7846263740906254, 16.832900218832464,
     -12.14329029195676, -46.32737321002466, "visible_only",
     "acf423f860b105e138a1a6153e86216613ed7f81f67233762fd6556956030557"),
])
def test_signed_edge_compatibility(model, lens, dna, w, h, extent, yaw, pitch, roll, mode, digest, monkeypatch):
    scene = make_scene(model, lens, w, h)
    scene["camera"].update(extent=extent, yaw=yaw, pitch=pitch, roll=roll)
    scene["pose"]["Jaw"] = {"rotation": [10, 0, 0]}
    scene.update(detail_marks=available(model), gaze={}, expression={"LeftEyeOpenness": .4, "RightEyeOpenness": 1.})
    data = load_builtin_dna(dna)

    def render():
        return compile_projection(w, h, scene, data, measure_visibility=True, occlusion_mode=mode)[1]["projection_hash"]

    actual = render()
    # The platform math library and Python 3.12's compensated summation affect
    # the original output too. Compare kernels on the same platform in all cases.
    if sys.platform == "win32" and sys.version_info[:2] == (3, 14):
        assert actual == digest
    from loomcast.core import aperture, eyes, planes, projection, solids
    for module in (aperture, eyes, planes, projection, solids):
        monkeypatch.setattr(module, "native", None)
    assert actual == render()
