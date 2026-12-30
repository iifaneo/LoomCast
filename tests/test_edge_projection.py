"""Legacy camera regressions. Signed zero on a clip edge is part of the IR digest."""
import sys

import pytest

from loomcast.core import compile_projection, load_builtin_dna, make_scene
from loomcast.core.details import available


@pytest.mark.parametrize("model,lens,dna,w,h,extent,yaw,pitch,roll,mode,digest", [
    ("头像", "长焦", "基础女", 1204, 1061, .7949366315553076, -121.50818203299636,
     -10.241205465030106, -42.07188150348249, "dim_occluded",
     "22dbf3e29317ebe542339bdebd8ed282a9efba29ef1b643402dd669aba14ad6d"),
    ("头像", "广角", "基础男", 813, 911, 1.262826554208033, 19.13658447258308,
     46.23176795460185, 7.8999249284445625, "visible_only",
     "da64040b125c94d7ff23d6bb3cede55a3b8ce5c3535f26ac6aa188164d1cde1e"),
    ("全身", "等距", "基础男", 512, 1556, 10.497263960592242, 113.50956921750549,
     3.781843306089513, -25.837903671224197, "full",
     "5d00f62903e504743e2e4bbbcc2436018ba7dbf5692bd61596f062f791a5d4ed"),
    ("头像", "广角", "基础女", 1236, 985, .7846263740906254, 16.832900218832464,
     -12.14329029195676, -46.32737321002466, "visible_only",
     "04e8fd41b15680038c0772121a8c0dfa3fc9c53fdf5a469584dd68ae1ffe695a"),
])
def test_signed_edge_compatibility(model, lens, dna, w, h, extent, yaw, pitch, roll, mode, digest, monkeypatch):
    scene = make_scene(model, lens, w, h)
    scene["camera"].update(extent=extent, yaw=yaw, pitch=pitch, roll=roll)
    scene["pose"]["下颌"] = {"rotation": [10, 0, 0]}
    scene.update(detail_marks=available(model), gaze={}, expression={"左眼开度": .4, "右眼开度": 1.})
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
