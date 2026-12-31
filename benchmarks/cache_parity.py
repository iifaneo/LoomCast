"""Compare live guides and camera-dependent eyelids with the reference implementation."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

import numpy as np

from loomcast import core
from loomcast.core.projection import WorldGuideCache
from loomcast.core.scene import camera_settings
from loomcast.core.space import Camera


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    spec = spec_from_file_location("old", args.reference.resolve() / "loomcast" / "__init__.py")
    old = module_from_spec(spec)
    sys.modules["old"] = old
    spec.loader.exec_module(old)
    from old.core.projection import WorldGuideCache as OldCache

    w, h = 960, 1200
    count = 0
    vertex_count = 0
    dna = core.load_builtin_dna("base_female")
    for model in ("portrait", "full_body", "half_body", "hand"):
        for dynamic in ((False, True) if model != "hand" else (False,)):
            scene = core.make_scene(model, "two_point", w, h)
            if dynamic:
                scene.update(gaze={}, expression={"LeftEyeOpenness": .53, "RightEyeOpenness": 0.})
                scene["pose"]["Jaw"] = {"rotation": [12, 0, 0]}
            ref = OldCache.build(w, h, scene, dna)
            current = WorldGuideCache.build(w, h, scene, dna)
            for i, lens in enumerate(core.ANGLES):
                settings = {**scene["camera"], "lens": lens, "yaw": (i-6)*21.,
                            "roll": i*2, "pitch": (i-5)*8.}
                if i % 3 == 2:
                    settings["extent"] *= .52
                c = camera_settings({**scene, "camera": settings}, {"width": w, "height": h})
                mode = core.OCCLUSION_MODES[i % 3]
                a = ref.project(c, w, h, occlusion_mode=mode)["strokes"]
                b = current.project(c, w, h, occlusion_mode=mode)["strokes"]
                key = (model, dynamic, lens, mode)
                assert len(a) == len(b), (key, len(a), len(b))
                for left, right in zip(a, b, strict=True):
                    x, y = left.pop("points"), right.pop("points")
                    assert left == right, (key, left, right)
                    assert len(x) == len(y) and np.allclose(x, y, atol=1e-7, rtol=0), (key, left["part"], len(x), len(y))
                    vertex_count += len(x)
                count += 1
            if dynamic:
                scene["detail_marks"] = ["Eyelids", "Lips", "NoseAndEar"]
                cache = WorldGuideCache.build(w, h, scene, dna)
                for lens in core.ANGLES:
                    cam = Camera.create(camera_settings({**scene, "camera": {**scene["camera"], "lens": lens}},
                                                        {"width": w, "height": h}), w, h)
                    motion = cache._eye_motion
                    x = cache._refresh_camera_dependent_eyes(cam)
                    cache._eye_motion = ()
                    y = cache._refresh_camera_dependent_eyes(cam)
                    cache._eye_motion = motion
                    np.testing.assert_allclose(x, y, rtol=0, atol=1e-10)
            print("checked", count, vertex_count, flush=True)


if __name__ == "__main__":
    main()
