"""Map world-space construction aids to a pure vector IR with zero Krita or Qt dependencies."""
from __future__ import annotations
from itertools import product
from math import ceil, dist, hypot, sqrt
from types import SimpleNamespace
from typing import TYPE_CHECKING

from .._backend import native
from .construction import Construction
from .details import DetailPoints
from .guide_styles import EYE_PENS, GUIDE_LAYERS, OCCLUSION_MODES, GuideStyles
from .models import Builder
from .scene import camera_settings
from .solids import Jaw, occluded
from .space import EPS, IDENTITY, Camera, add, cross, mix, scale, screen_clip, sub, unit, vector
from .validation import fingerprint

if TYPE_CHECKING:
    import numpy as np


def subdivide(pts, density):
    if len(pts) < 2:
        raise ValueError("辅助线至少有两个端点")
    count = max(1, ceil(density / (len(pts)-1)))
    yield pts[0]
    for a, b in zip(pts, pts[1:]):
        for i in range(1, count+1):
            yield mix(a, b, i/count)


def simplify(points, tolerance=.38, *, preserve=()):
    """Reduce redundant vertices on 2D polylines while preserving construction intersections."""
    keep = {0, len(points)-1, *preserve}
    ordered = sorted(keep)
    stack = list(zip(ordered, ordered[1:]))
    while stack:
        i, j = stack.pop()
        if j-i < 2:
            continue
        a, b = points[i], points[j]
        dx, dy = b[0]-a[0], b[1]-a[1]
        total = max(EPS, dx*dx + dy*dy)
        best, cut = 1, None
        for k in range(i+1, j):
            x, y = points[k]
            t = max(0., min(1., ((x-a[0])*dx+(y-a[1])*dy)/total))
            err = ((x-a[0]-t*dx)**2+(y-a[1]-t*dy)**2)/tolerance**2
            if err > best:
                best, cut = err, k
        if cut is not None:
            keep.add(cut)
            stack.extend(((i, cut), (cut, j)))
    return [[round(float(x), 4), round(float(y), 4)] for x, y in (points[i] for i in sorted(keep))]


def _split_runs(points, flags):
    """Split a polyline into contiguous (flag, sub-sequence) runs sharing transition vertices."""
    for hidden, start, stop in _run_indices(flags, 0, len(points)):
        yield hidden, points[start:stop]


def _run_indices(flags, start, stop):
    if stop-start < 2:
        return
    current = bool(flags[start])
    for i in range(start+1, stop):
        nxt = bool(flags[i])
        if nxt != current:
            # Share vertex i so visible and occluded segments meet without a gap.
            yield current, start, i+1
            start = i
            current = nxt
    if start < stop - 1:
        yield current, start, stop


class Projector:
    """Project 3D construction guides into a host-agnostic 4-layer vector IR."""

    def __init__(
        self,
        camera,
        config,
        model,
        pose,
        nodes,
        *,
        guide_styles=None,
        detail_marks=(),
        expression=None,
        gaze=None,
        compact_preview=False,
    ):
        self.w, self.h = config["width"], config["height"]
        self.camera = Camera.create(camera, self.w, self.h)
        self._project = native.Project(self.camera, self.w, self.h) if native is not None else None
        self._pens = {}
        self.target = vector(camera["target"])
        self.nodes = nodes
        self.styles = guide_styles if isinstance(guide_styles, GuideStyles) else GuideStyles(guide_styles)
        self.colored_guides = True
        self.model = model
        self.tree = Construction(model["forms"], pose, self.nodes)
        self.report = {"anchors": {}, "directions": [], "paths": [], "forms": {}}
        if "头" in self.tree.forms:
            self.report["face"] = {"version": 2}
        self.neck = None
        if "neck" in model:
            from .neck import PortraitNeck
            ref = model["neck"]["chest_offset"]
            delta = sub(self.nodes.point(ref["to"]), self.nodes.point(ref["from"]))
            offset = tuple(x*r for x, r in zip(delta, self.nodes.point(ref["radii"])))
            root = self.tree.anchors[ref["origin"]]["world"]
            self.tree.anchors[ref["target"]] = dict(form="颈", world=add(root, offset),
                                                    surface=False, estimated=True)
            sections = {name: list(subdivide([vector(p) for p in nodes.value(path)], 96))
                        for name, path in model["neck"]["sections"].items()}
            self.neck = PortraitNeck(self.tree, model["neck"], sections)
            self.report["neck"] = dict(guides=model["neck"]["guides"],
                                       estimated=[ref["target"], *self.neck.estimated])
        if self.tree.joints:
            self.report["joints"] = self.tree.joints
        self.jaw = Jaw.from_tree(self.tree, compact=compact_preview)
        self.marks = list(model["marks"])
        self.eyes = None
        if "头" in self.tree.forms and "眼.球半径比" in nodes.values:
            from .eyes import EyeStudy
            self.eyes = EyeStudy(self, gaze, expression or {})
        elif gaze is not None or (nodes.details and "头" in self.tree.forms):
            raise ValueError("请用带眼球比例的人物 DNA 重新投影")
        if nodes.details:
            groups = DetailPoints(self.tree, self.jaw, self.eyes).build()
            self.report["detail_groups"] = groups
            self.report["detail_marks"] = list(detail_marks)
            for group in detail_marks:
                for name in groups[group]:
                    if group == "眼睑":
                        open_eye = (expression or {}).get(name[0]+"眼开度", 1) > 0
                        if name[1:] not in model["eyelid_marks"]["open" if open_eye else "closed"]:
                            continue
                    self.marks.append(name)
        elif detail_marks or expression:
            raise ValueError("当前 DNA 没有细节定位参数，无法启用 detail_marks 或 expression")
        if model.get("outline_metrics"):
            self.outline_metrics()
        self.strokes = []
        self.bounds = None
        self._interactive = False
        self._occlusion_mode = "full"
        self._record_world = False
        self._skip_2d_for_cache = False
        self._print_intersections = None
        self.world_strokes: list[dict] = []
        self.world_marks: list[dict] = []

    def outline_metrics(self):
        from .solids import lowest_contact
        head = self.tree.forms["头"]
        result = self.report["face"]["outline"] = dict(front="颏点", base="颏底")

        def pin(name, point):
            if name in self.tree.anchors:
                raise ValueError("头面读数重名 "+name)
            self.tree.anchors[name] = dict(form="头", world=tuple(map(float, point)),
                                           surface=True, detail="头面读数", estimated=True)

        base = head.world((0., -1., 0.), "surface")
        pin("颏底", self.jaw.move(base) if self.jaw else base)
        shell = lowest_contact(head, self.camera, self.jaw)
        if shell is not None:
            result["shell_lowest"] = dict(world=shell, **self.locate(shell))
            source, lowest = "头.截面", shell
            bottom = result["shell_lowest"]["screen"][1]
            for key, anchor in self.tree.anchors.items():
                if (anchor["form"] != "头" or anchor.get("detail") == "发量"
                        or not (anchor["surface"] or key.endswith("耳根"))):
                    continue
                if (anchor.get("detail") == "眼睑" and key.endswith("闭合点")
                        and self.eyes.openings[key[0]].openness):
                    continue
                xy = self.locate(anchor["world"])["screen"]
                if xy and xy[1] > bottom+EPS:
                    source, lowest, bottom = key, anchor["world"], xy[1]
            result.update(lowest="头面最低点", lowest_source=source)
            pin("头面最低点", lowest)

    def locate(self, world):
        p = self.camera.camera(world)
        xy = self.camera.screen(p) if self.camera.near <= p[2] <= self.camera.far else None
        inside = bool(xy and 0 <= xy[0] < self.w and 0 <= xy[1] < self.h)
        return dict(depth=p[2], screen=xy, in_frame=inside)

    def landmarks(self):
        data = self.report["anchors"]
        for name, anchor in self.tree.anchors.items():
            data[name] = dict(anchor, **self.locate(anchor["world"]), blocked_by=None)
        for form_name, form in self.tree.forms.items():
            self.report["forms"][form_name] = dict(
                center=self.locate(form.frame.origin),
                axes=[self.locate(form.world(axis)) for axis in IDENTITY],
                radii=form.radii)

    def measure_landmarks(self, *, names=None):
        import numpy as np
        data = self.report["anchors"]
        for item in data.values():
            item["blocked_by"] = []
        visible = [a for k, a in data.items() if a["in_frame"] and (names is None or k in names)]
        if not visible:
            return
        pts = np.array([a["world"] for a in visible])
        rays = self.camera.rays(pts)
        for name, form in self.tree.forms.items():
            if name == "头":
                from .aperture import bridge_occluded, skin_proxy
                mask = [a.get("detail") == "眼睑" or a.get("attachment") == "眼球" for a in visible]
                skin = pts.copy()
                skin[mask] = skin_proxy(form, pts[mask])
                test = self.jaw.occluded if self.jaw else occluded
                hits = test(form, self.camera.rays(skin), skin)
                if any(mask):
                    hits[mask] |= bridge_occluded(form, rays[mask], pts[mask], self.jaw)
            else:
                hits = occluded(form, rays, pts)
            for index in np.flatnonzero(hits):
                item = visible[index]
                own_socket = not item["surface"] and (
                    (self.tree.joints and (item["form"] == name or item is data.get(name+"根")))
                    or ("neck" in self.model and name == "颈" and item is data.get("头根")))
                if not own_socket and (item["surface"] or item["form"] != name):
                    item["blocked_by"].append(name)
        for item in visible:
            owner = item["form"]
            if (ends := item.get("chord")) and owner in item["blocked_by"]:
                if all(data[k]["in_frame"] and owner not in data[k]["blocked_by"] for k in ends):
                    item["blocked_by"].remove(owner)

    def fitting_pins(self, names):
        """Use the same geometry and rejection rules without rendering trial drawings."""
        from .planes import ConstructionGuides
        drawings = ConstructionGuides(self)
        drawings.structure(measurements_only=True)
        self.landmarks()
        pins = self.report["anchors"]
        requested = set(names)
        for name in names:
            requested.update(pins.get(name, {}).get("chord", ()))
        self.measure_landmarks(names=requested)
        drawings.check_wedge(requested)
        if requested.intersection(("左耳根", "右耳根")):
            drawings.measure_ear_roots()
        if requested.intersection(("左鼻孔", "右鼻孔")):
            drawings.nostrils()
        if self.eyes and any(pins.get(k, {}).get("eye") or pins.get(k, {}).get("detail") == "眼睑"
                             or k.endswith(("内眦", "外眦")) for k in requested):
            self._ensure_bounds()
            self.eyes.guide(self, drawings, measurements_only=True)
            self.eyes.measure_visibility(self, names=requested)
        return self.report

    def _ensure_bounds(self):
        if self.bounds is None:
            if native is not None:
                self.bounds = native.Sight(self.camera, self.tree.forms, self.jaw)
            else:
                self.bounds = {name: self.ray_bounds(name, form) for name, form in self.tree.forms.items()}

    def _test_points_occluded(self, world, role):
        import numpy as np
        pts = np.asarray(world, dtype=float)
        if len(pts) == 0:
            return np.zeros(0, dtype=bool)
        self._ensure_bounds()
        if native is not None:
            return self.bounds.mask(pts, role in EYE_PENS)
        if role in EYE_PENS and "头" in self.tree.forms:
            from .aperture import bridge_occluded, skin_proxy
            head = self.tree.forms["头"]
            hidden = self.obstructed(pts, ignore={"头"})
            surface = skin_proxy(head, pts)
            test = self.jaw.occluded if self.jaw else occluded
            hidden |= test(head, self.camera.rays(surface), surface)
            hidden |= bridge_occluded(head, self.camera.rays(pts), pts, self.jaw)
            return hidden
        return self.obstructed(pts)

    def _pen(self, role):
        if role not in self._pens:
            self._pens[role] = self.styles.pen(role)
        return self._pens[role]

    def add_line(self, note, layer, points, role=None, *, through=(), is_occluded=False):
        role = role or {"透视": "透视", "定位": "定位", "结构": "辅助", "切面": "切面"}[layer]
        pen = self._pen(role)
        count = len(points)
        if count < 2:
            return
        if self._interactive:
            stroke = [[round(float(x), 4), round(float(y), 4)] for x, y in points]
        else:
            keep = [i for i, xy in enumerate(points) if any(dist(xy, q) < 1e-7 for q in through)] if through else ()
            stroke = simplify([(float(x), float(y)) for x, y in points], preserve=keep)
        if len({(round(x), round(y)) for x, y in stroke}) < 2:
            return
        self._append_line(note, layer, role, pen, stroke, is_occluded)

    def _append_line(self, note, layer, role, pen, stroke, is_occluded):
        self.strokes.append({
            "part": note,
            "layer": layer,
            "pen": role,
            "color": pen["color"],
            "width": pen["size"],
            "opacity": pen["opacity"],
            "points": stroke,
            "occluded": bool(is_occluded),
        })
        self.report["paths"].append({
            "part": note,
            "layer": layer,
            "pen": role,
            "color": pen["color"],
            "opacity": pen["opacity"],
        })

    def clipped(self, points):
        group = []
        for left, right in zip(points, points[1:]):
            interval = self.camera.depth_clip(left, right)
            if interval:
                a, b = (self.camera.screen(mix(left, right, t)) for t in interval)
                interval = screen_clip(a, b, self.w, self.h)
            if not interval:
                if len(group) >= 2:
                    yield group
                group = []
                continue
            start, end = (mix(a, b, t) for t in interval)
            if group and dist(group[-1], start) > 1e-4:
                if len(group) >= 2:
                    yield group
                group = []
            if not group:
                group.append(start)
            group.append(end)
        if len(group) >= 2:
            yield group

    def _emit_segment(self, note, layer, world, role=None, *, through=(), is_occluded=False):
        if self._record_world and layer != "透视":
            resolved_role = role or {"透视": "透视", "定位": "定位", "结构": "辅助", "切面": "切面"}[layer]
            pen = self._pen(resolved_role)
            # Cache construction already stacks the strokes in one pass. A
            # portable transfer can stream them without building that array.
            if len(world) >= 2:
                if self._print_intersections is not None:
                    self._print_intersections.append(through)
                self.world_strokes.append({
                    "part": note,
                    "layer": layer,
                    "pen": resolved_role,
                    "color": pen["color"],
                    "width": pen["size"],
                    "opacity": pen["opacity"],
                    "world": world,
                })
        if self._skip_2d_for_cache:
            return
        if self._project is not None:
            groups = self._project.lines(world, through, int(self._interactive))
            if groups is not None:
                pen = self._pen(role)
                for stroke in groups:
                    self._append_line(note, layer, role, pen, stroke, is_occluded)
                return
            # Reproduce the reference's array-scalar arithmetic for segments
            # that cross the top or left edge, including signed zero.
            if not isinstance(world, (tuple, list)):
                import numpy as np
                world = np.asarray(world)
        pivots = [xy for q in through if (xy := self.locate(q)["screen"]) is not None]
        if len(world) > 4 and self._project is None:
            import numpy as np
            xy, ok = self.camera.project_many(world)
            if ok.all() and np.all(xy >= 0) and np.all(xy <= (self.w-1, self.h-1)):
                self.add_line(note, layer, xy.tolist(), role, through=pivots, is_occluded=is_occluded)
                return
        pts = [self.camera.camera(p) for p in world]
        for group in self.clipped(pts):
            self.add_line(note, layer, group, role, through=pivots, is_occluded=is_occluded)

    def emit(self, note, layer, world, role=None, *, through=()):
        """Project one guide with its assigned pen, optionally splitting by ray occlusion."""
        resolved_role = role or {"透视": "透视", "定位": "定位", "结构": "辅助", "切面": "切面"}[layer]
        if (
            self._occlusion_mode != "full"
            and not self._interactive
            and layer in ("结构", "切面")
            and len(world) >= 2
        ):
            flags = self._test_points_occluded(world, resolved_role)
            for is_hidden, run in _split_runs(world, flags):
                if is_hidden and self._occlusion_mode == "visible_only":
                    continue
                self._emit_segment(note, layer, run, resolved_role, through=through, is_occluded=is_hidden)
            return
        self._emit_segment(note, layer, world, resolved_role, through=through, is_occluded=False)

    def ray_box(self, points):
        import numpy as np
        local = (points-self.camera.eye) @ np.asarray(self.camera.axes).T
        xy = local[:, :2]
        if self.camera.perspective:
            if np.any(local[:, 2] <= self.camera.near):
                return (-np.inf, -np.inf, np.inf, np.inf)
            xy = xy/local[:, 2, None]
        return (*xy.min(axis=0), *xy.max(axis=0))

    def ray_bounds(self, name, form):
        import numpy as np
        size = form.profile.half if form.profile else (1., 1., 1.)
        corners = np.asarray(list(product((-1, 1), repeat=3)))*size*form.radii
        points = corners @ np.asarray(form.frame.rows).T + form.frame.origin
        if name == "头" and self.jaw:
            points = np.vstack((points, [self.jaw.move(p) for p in points]))
        return self.ray_box(points)

    def obstructed(self, points, *, ignore=()):
        import numpy as np
        ends = np.asarray(points)
        if native is not None and not set(ignore) - {"头"}:
            self._ensure_bounds()
            return self.bounds.mask(ends, False, "头" in ignore)
        starts = self.camera.rays(ends)
        hidden = np.zeros(len(points), dtype=bool)
        left, top, right, bottom = self.ray_box(ends)
        for name, form in self.tree.forms.items():
            if name in ignore:
                continue
            x0, y0, x1, y1 = self.ray_bounds(name, form) if native is not None else self.bounds[name]
            if x1 < left or x0 > right or y1 < top or y0 > bottom:
                continue
            test = self.jaw.occluded if name == "头" and self.jaw else occluded
            hidden |= test(form, starts, ends)
        return hidden

    def perspective_guides(self):
        cam = self.camera
        self.report["directions"] = [cam.vanish(d) for d in IDENTITY]
        self.report["horizon"] = None
        if cam.perspective and not cam.fisheye:
            a, b, c = cam.axes[0][1], -cam.axes[1][1], cam.axes[2][1]*cam.f
            d2 = a*a + b*b
            if d2 > EPS:
                self.report["horizon"] = [a, b, c-a*cam.center[0]-b*cam.center[1]]
                x0, y0 = cam.center[0]-a*c/d2, cam.center[1]-b*c/d2
                length = 2*hypot(self.w, self.h)/sqrt(d2)
                x1, x2 = (x0-b*length, y0+a*length), (x0+b*length, y0-a*length)
                limits = screen_clip(x1, x2, self.w, self.h)
                if limits:
                    self.add_line("视平线", "透视", [mix(x1, x2, t) for t in limits])
        z = cam.camera(self.target)[2]
        factor = z / cam.f if cam.perspective else 1 / cam.f
        radius = min(self.w, self.h)*factor
        for i, axis in enumerate(IDENTITY):
            for sign in (-1, 1):
                origin = add(self.target, add(scale(cam.axes[0], sign*.37*self.w*factor),
                                              scale(cam.axes[1], -.33*self.h*factor)))
                samples_n = 32 if cam.fisheye else 1
                line = [add(origin, scale(axis, radius*(j/samples_n-.5)*.22))
                        for j in range(samples_n+1)]
                self.emit("透视轴 " + "XYZ"[i], "透视", line)

    def guides(self, *, measure_visibility=False, interactive=False, occlusion_mode="full", record_world=False, skip_2d=False):
        if self.strokes:
            raise ValueError("本次投影的辅助线已经建立")
        if occlusion_mode not in OCCLUSION_MODES:
            raise ValueError(f"occlusion_mode 需为 {OCCLUSION_MODES} 之一，收到 {occlusion_mode!r}")
        self._interactive = bool(interactive)
        self._record_world = bool(record_world)
        self._skip_2d_for_cache = bool(skip_2d and record_world)
        self._occlusion_mode = "full" if self._interactive else occlusion_mode
        if self._interactive:
            measure_visibility = False
        if not self._skip_2d_for_cache:
            self.perspective_guides()
        from .planes import ConstructionGuides
        drawings = ConstructionGuides(self)
        drawings.structure()
        self.landmarks()
        if "头" in self.tree.forms:
            drawings.ears()
        if self.neck:
            drawings.brow_cross()
        if self.eyes:
            self.eyes.guide(self, drawings)
        for spec in self.model["guides"]:
            name = spec["id"]
            if self.neck and name in self.neck.sections:
                world = [self.neck.world(p) for p in self.neck.sections[name]]
                contacts = [a["world"] for a in self.tree.anchors.values() if a.get("section") == name]
                self.emit(name, "结构", world, spec["pen"], through=contacts)
                continue
            if self.neck and name in self.neck.muscles:
                start, stations, end = self.neck.muscles[name]
                skin = [self.neck.world(p) for p in subdivide(stations, 48)]
                world = [*subdivide([start, skin[0]], 12), *skin[1:]]
                world.extend(list(subdivide([skin[-1], end], 12))[1:])
                self.emit(name, "结构", world, spec["pen"], through=[self.neck.world(p) for p in stations])
                continue
            form, mapping, pts = self.tree.curve(spec)
            if "anchors" in spec:
                drawings.links(name, spec["anchors"], spec["pen"])
                continue
            density = 96 if mapping == "surface" else 48
            world = [form.world(p, mapping) if form else p for p in subdivide(pts, density)]
            split = self.jaw and spec.get("path") == "头.中线"
            for segment in self.jaw.split(world) if split else (world,):
                self.emit(name, spec.get("layer", "结构"), segment, spec.get("pen"))
        has_structure = any(s["layer"] == "结构" for s in (self.world_strokes if self._skip_2d_for_cache else self.strokes))
        if not has_structure:
            raise ValueError("结构完全不可见，请检查镜头和人物位置")
        radius = max(2., min(self.w, self.h)*.005)
        if self._skip_2d_for_cache:
            for name in self.marks:
                item = self.report["anchors"][name]
                corner = name.endswith(("内眦", "外眦"))
                detail = "detail" in item
                role = "细节定位" if detail else "定位"
                if corner:
                    role = "眼角" if self.styles.has_pen("眼角") else "骨点"
                pen = self._pen(role)
                self.world_marks.append({
                    "name": name,
                    "part": "定位·" + name if detail else name,
                    "pen": role,
                    "color": pen["color"],
                    "width": pen["size"],
                    "opacity": pen["opacity"],
                    "world": tuple(float(v) for v in item["world"]),
                    "corner": corner,
                    "detail": detail,
                })
        else:
            for name in self.marks:
                item = self.report["anchors"][name]
                corner = name.endswith(("内眦", "外眦"))
                detail = "detail" in item
                role = "细节定位" if detail else "定位"
                if corner:
                    role = "眼角" if self.styles.has_pen("眼角") else "骨点"
                if self._record_world:
                    pen = self._pen(role)
                    self.world_marks.append({
                        "name": name,
                        "part": "定位·" + name if detail else name,
                        "pen": role,
                        "color": pen["color"],
                        "width": pen["size"],
                        "opacity": pen["opacity"],
                        "world": tuple(float(v) for v in item["world"]),
                        "corner": corner,
                        "detail": detail,
                    })
                if not item["in_frame"]:
                    continue
                x, y = item["screen"]
                r = radius * .56 if detail else radius
                delta = (.72 if corner else r, 0.)
                a, b = sub((x, y), delta), add((x, y), delta)
                limits = screen_clip(a, b, self.w, self.h)
                if limits:
                    start, end = (mix(a, b, t) for t in limits)
                    self.add_line("定位·"+name if detail else name, "定位", [start, end], role)
        if self._print_intersections is not None:
            self._mark_insert = len(self.world_strokes)
        drawings.planes()
        if self._skip_2d_for_cache:
            return {
                "version": 1,
                "width": self.w,
                "height": self.h,
                "layers": list(GUIDE_LAYERS),
                "paper": self.styles.paper,
                "occlusion_mode": self._occlusion_mode,
                "strokes": [],
            }
        if measure_visibility:
            self._measure_guides(drawings)
        self._drawings = drawings
        return {
            "version": 1,
            "width": self.w,
            "height": self.h,
            "layers": list(GUIDE_LAYERS),
            "paper": self.styles.paper,
            "occlusion_mode": self._occlusion_mode,
            "strokes": self.strokes.copy(),
        }

    def _measure_guides(self, drawings, *, anchors_only=False):
        """Update landmarks. Field audits never consume the iris-area diagnostic grids."""
        self.measure_landmarks()
        if "头" in self.tree.forms:
            drawings.check_wedge()
            drawings.measure_ear_roots()
            drawings.nostrils()
        if self.eyes:
            self._ensure_bounds()
            self.eyes.measure_visibility(self, names=self.report["anchors"] if anchors_only else None)

    def measure_guide_anchors(self):
        self._measure_guides(self._drawings, anchors_only=True)


def _make_projector(width, height, scene, dna, lens=None, guide_styles=None, *, compact_preview=False):
    cfg = {"width": int(width), "height": int(height)}
    builder = Builder(dna, colored_guides=True)
    model, resolved = builder.build(
        scene["model"],
        portrait_neck="颈" in scene["pose"],
        head_marks=scene.get("head_marks", scene["model"] == "头像"),
    )
    camera = camera_settings(scene, cfg, lens)
    projector = Projector(
        camera, cfg, model, scene["pose"], resolved, guide_styles=guide_styles,
        detail_marks=scene.get("detail_marks", []), expression=scene.get("expression", {}),
        gaze=scene.get("gaze"),
        compact_preview=compact_preview,
    )
    return projector, cfg, camera


def compile_projection(
    width: int,
    height: int,
    scene: dict,
    dna: dict,
    lens: str | None = None,
    *,
    guide_styles=None,
    used_nodes: set[str] | None = None,
    measure_visibility: bool = False,
    interactive: bool = False,
    occlusion_mode: str = "full",
) -> tuple[dict, dict]:
    """Compile scene + DNA into a pure vector IR and structured projection snapshot."""
    projector, cfg, camera = _make_projector(width, height, scene, dna, lens, guide_styles)
    ir = projector.guides(
        measure_visibility=measure_visibility,
        interactive=interactive,
        occlusion_mode=occlusion_mode,
    )
    if used_nodes is not None:
        used_nodes.update(k.removeprefix("镜像.") for k in projector.nodes.used)
    proj_hash = fingerprint(ir)
    snap = {
        "config": cfg,
        "scene": scene,
        "dna_name": dna.get("character"),
        "camera": camera,
        "lens_override": lens,
        "model": projector.model,
        "projection": projector.report,
        "projection_hash": proj_hash,
    }
    return ir, snap


class _EyeCacheProxy:
    """Minimal projector stand-in used by WorldGuideCache to refresh camera-dependent eye guides."""

    def __init__(self, camera: Camera, tree, jaw, nodes, styles: GuideStyles):
        self.camera = camera
        self.tree = tree
        self.jaw = jaw
        self.nodes = nodes
        self.styles = styles
        self.colored_guides = True
        self.report = {"anchors": {}, "face": {"version": 2}}
        self.marks: list[str] = []
        self.strokes_by_part: dict[str, np.ndarray] = {}

    def locate(self, world):
        return {"depth": 0.0, "screen": None, "in_frame": False}

    def emit(self, note, layer, world, role=None, *, through=()):
        import numpy as np
        arr = np.asarray(world, dtype=float)
        if len(arr) >= 2:
            self.strokes_by_part[note] = arr

    def add_line(self, note, layer, points, role=None, *, through=(), is_occluded=False):
        return


class WorldGuideCache:
    """Cached 3D world-space polylines enabling <16ms vectorized camera orbit re-projection."""

    def __init__(
        self,
        key: str,
        world_strokes: list[dict],
        world_marks: list[dict],
        styles: GuideStyles,
        *,
        persp_pen: dict,
        eye_ctx: dict | None = None,
        forms: dict | None = None,
        jaw=None,
    ):
        import numpy as np
        self.key = key
        self.world_strokes = world_strokes
        self.world_marks = world_marks
        self.styles = styles
        self.persp_pen = persp_pen
        self._eye_ctx = eye_ctx
        self._forms = forms or {}
        self._jaw = jaw
        # Pre-pack mark coordinates for one vectorized project_many() call per frame.
        if world_marks:
            self._mark_world = np.asarray([m["world"] for m in world_marks], dtype=float)
        else:
            self._mark_world = np.zeros((0, 3), dtype=float)
        self._mark_index_by_name = {m["name"]: i for i, m in enumerate(world_marks)}
        # Pre-concatenate all stroke vertices for a single batched camera projection.
        self._stroke_offsets: list[tuple[int, int, dict]] = []
        self._stroke_slice_by_part: dict[str, tuple[int, int]] = {}
        if world_strokes:
            chunks = []
            offset = 0
            for ws in world_strokes:
                arr = ws["world"]
                n = len(arr)
                chunks.append(arr)
                self._stroke_offsets.append((offset, offset + n, ws))
                if ws["part"] not in self._stroke_slice_by_part:
                    self._stroke_slice_by_part[ws["part"]] = (offset, offset + n)
                offset += n
            self._all_stroke_world = np.vstack(chunks)
            for start, end, stroke in self._stroke_offsets:
                stroke["world"] = self._all_stroke_world[start:end]
        else:
            self._all_stroke_world = np.zeros((0, 3), dtype=float)
        self._eye_motion = ()
        self._meta = [(a, b, {k: v for k, v in ws.items() if k != "world"})
                      for a, b, ws in self._stroke_offsets]
        if native is not None and eye_ctx is not None:
            self._eye_motion = self._prepare_motion()

    def _study(self, cam):
        from .eyes import EyeStudy
        ctx = self._eye_ctx
        anchors = {k: dict(v) for k, v in ctx["base_anchors"].items()}
        tree = SimpleNamespace(forms=ctx["forms"], joints=ctx["joints"], anchors=anchors, nodes=ctx["nodes"])
        proxy = _EyeCacheProxy(cam, tree, ctx["jaw"], tree.nodes, self.styles)
        proxy.eyes = EyeStudy(proxy, ctx["gaze"], ctx["expression"])
        return proxy

    def _prepare_motion(self):
        """Solve the camera-independent attachment and eyelid controls only once."""
        from .lids import neutral_angles
        ctx = self._eye_ctx
        angles = controls = None
        eyes = None
        if ctx["look_at_camera"]:
            eyes = self._study(ctx["camera"]).eyes
            nodes = ctx["nodes"]
            angles = neutral_angles(nodes.value, nodes.values)
            controls = eyes.controls
        motions = []
        for side in ("左", "右"):
            sphere = eyes.spheres[side] if eyes else ctx["spheres"][side]
            lid = eyes.openings[side] if eyes else None
            crease = sub(lid.crease, scale(lid.up, lid.shift["上睑峰"])) if lid else None
            motions.append(native.EyeMotion(
                side, sphere, lid, angles, controls, crease, self._stroke_slice_by_part,
                self._mark_index_by_name, len(self._all_stroke_world), len(self._mark_world),
            ))
        return tuple(motions)

    @staticmethod
    def geometry_key(dna_fingerprint: str, scene: dict) -> str:
        """Hash fields that affect 3D world geometry (excluding camera orbit parameters)."""
        gaze = scene.get("gaze")
        # gaze == {} means look-at-camera, which depends on camera eye, so treat differently.
        gaze_key = "camera" if gaze == {} else gaze
        return fingerprint({
            "dna": dna_fingerprint,
            "model": scene["model"],
            "pose": scene["pose"],
            "detail_marks": scene.get("detail_marks", []),
            "expression": scene.get("expression", {}),
            "gaze": gaze_key,
            "head_marks": scene.get("head_marks", scene["model"] == "头像"),
        })

    @classmethod
    def build(
        cls,
        width: int,
        height: int,
        scene: dict,
        dna: dict,
        *,
        guide_styles=None,
        key: str = "",
    ) -> "WorldGuideCache":
        import numpy as np
        styles = guide_styles if isinstance(guide_styles, GuideStyles) else GuideStyles(guide_styles)
        projector, _, _ = _make_projector(width, height, scene, dna, guide_styles=styles)
        projector.guides(interactive=True, occlusion_mode="full", record_world=True, skip_2d=True)
        eye_ctx = None
        if projector.eyes is not None:
            look_at_cam = scene.get("gaze") == {}
            spheres = {
                side: {"center": np.asarray(s["center"], dtype=float), "radius": float(s["radius"])}
                for side, s in projector.eyes.spheres.items()
            }
            eye_ctx = {
                "spheres": spheres,
                "look_at_camera": look_at_cam,
            }
            if look_at_cam:
                # Save base anchors snapshot so camera orbit only re-runs EyeStudy + Aperture + eyelid details.
                eye_ctx["base_anchors"] = {
                    k: dict(v)
                    for k, v in projector.tree.anchors.items()
                    if not v.get("eye") and v.get("detail") != "眼睑"
                }
                eye_ctx["forms"] = projector.tree.forms
                eye_ctx["joints"] = projector.tree.joints
                eye_ctx["jaw"] = projector.jaw
                eye_ctx["nodes"] = projector.nodes
                eye_ctx["camera"] = projector.camera
                eye_ctx["expression"] = dict(scene.get("expression", {}))
                eye_ctx["gaze"] = {}
                eye_ctx["detail_marks"] = list(scene.get("detail_marks", []))
        return cls(
            key=key,
            world_strokes=projector.world_strokes,
            world_marks=projector.world_marks,
            styles=styles,
            persp_pen=styles.pen("透视"),
            eye_ctx=eye_ctx,
            forms=projector.tree.forms,
            jaw=projector.jaw,
        )

    def _refresh_camera_dependent_eyes(self, cam: Camera) -> tuple[np.ndarray, np.ndarray]:
        """Return (all_stroke_world, mark_world) with camera-dependent eye geometry updated."""
        eye_ctx = self._eye_ctx
        if eye_ctx is None:
            return self._all_stroke_world, self._mark_world

        stroke_world = self._all_stroke_world
        mark_world = self._mark_world

        if self._eye_motion:
            stroke_world = stroke_world.copy()
            mark_world = mark_world.copy()
            projector = native.Project(cam, 1, 1)
            for motion in self._eye_motion:
                motion.update(projector, stroke_world, mark_world)
            return stroke_world, mark_world

        if not eye_ctx["look_at_camera"]:
            import numpy as np
            angles = np.linspace(0., 2. * np.pi, 65)
            cosines, sines = np.cos(angles)[:, None], np.sin(angles)[:, None]
            # Straight or fixed-target gaze: only the 2 silhouette circles depend on camera direction.
            stroke_world = stroke_world.copy()
            view_ortho = scale(cam.axes[2], -1)
            for side, spec in eye_ctx["spheres"].items():
                part = side + "眼球截圈"
                sl = self._stroke_slice_by_part.get(part)
                if sl is None:
                    continue
                start, end = sl
                if end - start != 65:
                    continue
                center = spec["center"]
                view = unit(sub(cam.eye, center)) if cam.perspective else view_ortho
                h = unit(cross(cam.axes[1], view))
                v = unit(cross(view, h))
                ring = center + spec["radius"] * (cosines * h + sines * v)
                stroke_world[start:end] = ring
            return stroke_world, mark_world

        # Look-at-camera gaze: recompute EyeStudy + Aperture guides + eye/eyelid marks on the base tree.
        proxy = self._study(cam)
        anchors = proxy.tree.anchors
        eye_study = proxy.eyes
        proxy.report["anchors"] = {k: {**v, "screen": None} for k, v in anchors.items()}
        eye_study.guide(proxy, None)
        for side in ("左", "右"):
            eye_study.apertures[side].frame_guides()

        # Recompute eyelid detail marks if enabled.
        if "眼睑" in eye_ctx["detail_marks"] and eye_ctx["nodes"].details:
            for side, opening in eye_study.openings.items():
                for name in opening.keys:
                    anchors[side + name] = {"world": opening.point(name), "detail": "眼睑"}

        stroke_world = stroke_world.copy()
        for part, arr in proxy.strokes_by_part.items():
            sl = self._stroke_slice_by_part.get(part)
            if sl is not None and len(arr) == sl[1] - sl[0]:
                stroke_world[sl[0]:sl[1]] = arr

        mark_world = mark_world.copy()
        for name, item in anchors.items():
            idx = self._mark_index_by_name.get(name)
            if idx is not None and (item.get("eye") or item.get("detail") == "眼睑"):
                mark_world[idx] = item["world"]
        return stroke_world, mark_world

    def _compute_ray_bounds(self, cam: Camera) -> dict[str, tuple[float, float, float, float]]:
        import numpy as np
        bounds: dict[str, tuple[float, float, float, float]] = {}
        for name, form in self._forms.items():
            size = form.profile.half if form.profile else (1., 1., 1.)
            corners = np.asarray(list(product((-1, 1), repeat=3))) * size * form.radii
            points = corners @ np.asarray(form.frame.rows).T + form.frame.origin
            if name == "头" and self._jaw:
                points = np.vstack((points, [self._jaw.move(p) for p in points]))
            local = (points - cam.eye) @ np.asarray(cam.axes).T
            xy = local[:, :2]
            if cam.perspective:
                if np.any(local[:, 2] <= cam.near):
                    bounds[name] = (-np.inf, -np.inf, np.inf, np.inf)
                    continue
                xy = xy / local[:, 2, None]
            bounds[name] = (*xy.min(axis=0), *xy.max(axis=0))
        return bounds

    def _test_occluded(self, cam: Camera, bounds: dict, world: np.ndarray, role: str) -> np.ndarray:
        import numpy as np
        pts = np.asarray(world, dtype=float)
        if len(pts) == 0 or not self._forms:
            return np.zeros(len(pts), dtype=bool)
        if role in EYE_PENS and "头" in self._forms:
            from .aperture import bridge_occluded, skin_proxy
            head = self._forms["头"]
            hidden = self._obstructed(cam, bounds, pts, ignore={"头"})
            surface = skin_proxy(head, pts)
            test = self._jaw.occluded if self._jaw else occluded
            hidden |= test(head, cam.rays(surface), surface)
            hidden |= bridge_occluded(head, cam.rays(pts), pts, self._jaw)
            return hidden
        return self._obstructed(cam, bounds, pts)

    def _visibility_mask(self, cam, bounds, points):
        """Group nearby strokes with the same ray test, bounding NumPy temporaries."""
        import numpy as np
        mask = np.zeros(len(points), dtype=bool)
        begin = end = 0
        previous = None
        for start, stop, ws in self._meta:
            if ws["layer"] not in ("结构", "切面"):
                continue
            role = ws["pen"]
            if end > begin and (end != start or stop-begin > 512 or
                                (previous in EYE_PENS) != (role in EYE_PENS)):
                mask[begin:end] = self._test_occluded(cam, bounds, points[begin:end], previous)
                begin = end
            if begin == end:
                begin = start
            end = stop
            previous = role
        if end > begin:
            mask[begin:end] = self._test_occluded(cam, bounds, points[begin:end], previous)
        return mask

    def _obstructed(self, cam: Camera, bounds: dict, ends: np.ndarray, *, ignore=()) -> np.ndarray:
        import numpy as np
        starts = cam.rays(ends)
        hidden = np.zeros(len(ends), dtype=bool)
        local = (ends - cam.eye) @ np.asarray(cam.axes).T
        xy = local[:, :2]
        projectable = not cam.perspective or np.all(local[:, 2] > cam.near)
        if projectable:
            if cam.perspective:
                xy = xy / local[:, 2, None]
            x, y = xy.T
            left, top, right, bottom = x.min(), y.min(), x.max(), y.max()
        for name, form in self._forms.items():
            if name in ignore:
                continue
            test = self._jaw.occluded if name == "头" and self._jaw else occluded
            if not projectable:
                hidden |= test(form, starts, ends)
                continue
            x0, y0, x1, y1 = bounds[name]
            if x1 < left or x0 > right or y1 < top or y0 > bottom:
                continue
            # Test only the rays that could still contribute to the union.
            # Include near-tangencies and fall back to all rays at the near plane.
            candidates = (~hidden & (x >= x0-1e-9) & (x <= x1+1e-9)
                          & (y >= y0-1e-9) & (y <= y1+1e-9))
            indices = np.flatnonzero(candidates)
            if len(indices) == len(ends):
                hidden |= test(form, starts, ends)
            elif len(indices):
                hidden[indices] = test(form, starts[indices], ends[indices])
        return hidden

    def _emit_perspective_guides(self, camera_obj: Camera, target: tuple, w: int, h: int, strokes: list[dict]) -> None:
        import numpy as np
        pen = self.persp_pen
        kernel = native.Project(camera_obj, w, h) if native is not None else None
        if camera_obj.perspective and not camera_obj.fisheye:
            a, b, c = camera_obj.axes[0][1], -camera_obj.axes[1][1], camera_obj.axes[2][1] * camera_obj.f
            d2 = a * a + b * b
            if d2 > EPS:
                x0, y0 = camera_obj.center[0] - a * c / d2, camera_obj.center[1] - b * c / d2
                length = 2 * hypot(w, h) / sqrt(d2)
                x1, x2 = (x0 - b * length, y0 + a * length), (x0 + b * length, y0 - a * length)
                limits = screen_clip(x1, x2, w, h)
                if limits:
                    p0, p1 = (mix(x1, x2, t) for t in limits)
                    strokes.append({
                        "part": "视平线",
                        "layer": "透视",
                        "pen": "透视",
                        "color": pen["color"],
                        "width": pen["size"],
                        "opacity": pen["opacity"],
                        "points": [p0, p1],
                        "occluded": False,
                    })
        z = camera_obj.camera(target)[2]
        factor = z / camera_obj.f if camera_obj.perspective else 1.0 / camera_obj.f
        radius = min(w, h) * factor
        samples_n = 32 if camera_obj.fisheye else 1
        for i, axis in enumerate(IDENTITY):
            part = "透视轴 " + "XYZ"[i]
            for sign in (-1, 1):
                origin = add(
                    target,
                    add(
                        scale(camera_obj.axes[0], sign * 0.37 * w * factor),
                        scale(camera_obj.axes[1], -0.33 * h * factor),
                    ),
                )
                line = [
                    add(origin, scale(axis, radius * (j / samples_n - 0.5) * 0.22))
                    for j in range(samples_n + 1)
                ]
                if kernel is not None:
                    for points in kernel.lines(line, (), 2):
                        strokes.append({
                            "part": part, "layer": "透视", "pen": "透视",
                            "color": pen["color"], "width": pen["size"],
                            "opacity": pen["opacity"], "points": points, "occluded": False,
                        })
                    continue
                xy, ok = camera_obj.project_many(line)
                if ok.all() and np.all(xy >= 0) and np.all(xy <= (w - 1, h - 1)):
                    strokes.append({
                        "part": part,
                        "layer": "透视",
                        "pen": "透视",
                        "color": pen["color"],
                        "width": pen["size"],
                        "opacity": pen["opacity"],
                        "points": xy.tolist(),
                        "occluded": False,
                    })
                else:
                    cam_pts = [camera_obj.camera(p) for p in line]
                    group: list[tuple[float, float]] = []
                    for left, right in zip(cam_pts, cam_pts[1:]):
                        iv = camera_obj.depth_clip(left, right)
                        if iv:
                            pa, pb = (camera_obj.screen(mix(left, right, t)) for t in iv)
                            iv = screen_clip(pa, pb, w, h)
                        if not iv:
                            if len(group) >= 2:
                                strokes.append({
                                    "part": part, "layer": "透视", "pen": "透视",
                                    "color": pen["color"], "width": pen["size"],
                                    "opacity": pen["opacity"], "points": group, "occluded": False,
                                })
                            group = []
                            continue
                        st, ed = (mix(pa, pb, t) for t in iv)
                        if group and dist(group[-1], st) > 1e-4:
                            if len(group) >= 2:
                                strokes.append({
                                    "part": part, "layer": "透视", "pen": "透视",
                                    "color": pen["color"], "width": pen["size"],
                                    "opacity": pen["opacity"], "points": group, "occluded": False,
                                })
                            group = []
                        if not group:
                            group.append(st)
                        group.append(ed)
                    if len(group) >= 2:
                        strokes.append({
                            "part": part, "layer": "透视", "pen": "透视",
                            "color": pen["color"], "width": pen["size"],
                            "opacity": pen["opacity"], "points": group, "occluded": False,
                        })

    def project(self, camera_dict: dict, width: int, height: int, *, occlusion_mode: str = "full",
                _packed: bool = False) -> dict:
        """Re-project all cached 3D strokes and marks through a new Camera in one vectorized pass."""
        import numpy as np
        if occlusion_mode not in OCCLUSION_MODES:
            raise ValueError(f"occlusion_mode 需为 {OCCLUSION_MODES} 之一，收到 {occlusion_mode!r}")
        w, h = int(width), int(height)
        cam = Camera.create(camera_dict, w, h)
        target = vector(camera_dict["target"])
        strokes: list[dict] = []
        self._emit_perspective_guides(cam, target, w, h, strokes)

        stroke_world, mark_world = self._refresh_camera_dependent_eyes(cam)
        bounds = None
        if occlusion_mode != "full":
            bounds = (native.Sight(cam, self._forms, self._jaw) if native is not None
                      else self._compute_ray_bounds(cam))

        def _append_clipped(ws, first, last, is_occ):
            # Reuse the projected vertices when a curve crosses the screen
            # border. Only a near/far plane intersection needs 3D clipping.
            xy = all_xy[first:last]
            direct = all_ok[first:last].all()
            if direct:
                # At an exact edge a different summation order may change a
                # tangency into two segments. Preserve the scalar decision.
                edge = np.minimum(abs(xy), abs(xy - (w - 1, h - 1)))
                direct = edge.min() > 1e-7
            if direct:
                points = xy.tolist()
            else:
                points = [cam.camera(tuple(p)) for p in stroke_world[first:last]]

            def emit(group):
                if len(group) >= 2:
                    strokes.append({
                        "part": ws["part"], "layer": ws["layer"], "pen": ws["pen"],
                        "color": ws["color"], "width": ws["width"],
                        "opacity": ws["opacity"], "points": group, "occluded": is_occ,
                    })

            group = []
            for left, right in zip(points, points[1:]):
                if direct:
                    pa, pb = left, right
                else:
                    depth = cam.depth_clip(left, right)
                    if not depth:
                        emit(group)
                        group = []
                        continue
                    pa, pb = (cam.screen(mix(left, right, t)) for t in depth)
                interval = screen_clip(pa, pb, w, h)
                if not interval:
                    emit(group)
                    group = []
                    continue
                t, u = interval
                ax, ay = pa
                bx, by = pb
                st = (ax, ay) if t == 0. else ((1-t)*ax+t*bx, (1-t)*ay+t*by)
                ed = (bx, by) if u == 1. else ((1-u)*ax+u*bx, (1-u)*ay+u*by)
                if group and dist(group[-1], st) > 1e-4:
                    emit(group)
                    group = []
                if not group:
                    group.append(st)
                group.append(ed)
            emit(group)

        if len(stroke_world) > 0 and native is not None:
            hidden = None
            if bounds is not None:
                hidden = np.zeros(len(stroke_world), dtype=np.uint8)
                for start, end, ws in self._meta:
                    if ws["layer"] in ("结构", "切面"):
                        hidden[start:end] = bounds.mask(stroke_world[start:end], ws["pen"] in EYE_PENS)
            native.Project(cam, w, h).cached(stroke_world, self._meta, hidden,
                                             occlusion_mode == "visible_only", strokes, _packed)
        elif len(stroke_world) > 0:
            flags = self._visibility_mask(cam, bounds, stroke_world) if bounds is not None else None
            all_xy, all_ok = cam.project_many(stroke_world)
            all_in = (
                all_ok
                & (all_xy[:, 0] >= 0.0)
                & (all_xy[:, 0] <= w - 1)
                & (all_xy[:, 1] >= 0.0)
                & (all_xy[:, 1] <= h - 1)
            )
            def append_run(ws, first, last, hidden):
                if last - first < 2:
                    return
                if all_in[first:last].all():
                    # Qt consumes contiguous doubles directly. External callers
                    # still get the original independently mutable Python lists.
                    pts = all_xy[first:last]
                    strokes.append({
                        "part": ws["part"], "layer": ws["layer"], "pen": ws["pen"],
                        "color": ws["color"], "width": ws["width"],
                        "opacity": ws["opacity"], "points": pts if _packed else pts.tolist(),
                        "occluded": hidden,
                    })
                elif all_ok[first:last].any():
                    _append_clipped(ws, first, last, hidden)

            for start, end, ws in self._stroke_offsets:
                if flags is not None and ws["layer"] in ("结构", "切面") and end - start >= 2:
                    for is_hidden, pos, last in _run_indices(flags, start, end):
                        if not is_hidden or occlusion_mode != "visible_only":
                            append_run(ws, pos, last, bool(is_hidden))
                else:
                    append_run(ws, start, end, False)

        if len(mark_world) > 0:
            m_xy, m_ok = cam.project_many(mark_world)
            radius = max(2.0, min(w, h) * 0.005)
            for idx, meta in enumerate(self.world_marks):
                if not m_ok[idx]:
                    continue
                x, y = float(m_xy[idx, 0]), float(m_xy[idx, 1])
                if not (0.0 <= x < w and 0.0 <= y < h):
                    continue
                r = radius * 0.56 if meta["detail"] else radius
                half = 0.72 if meta["corner"] else r
                x0 = max(0.0, x - half)
                x1 = min(float(w - 1), x + half)
                if x1 > x0:
                    strokes.append({
                        "part": meta["part"],
                        "layer": "定位",
                        "pen": meta["pen"],
                        "color": meta["color"],
                        "width": meta["width"],
                        "opacity": meta["opacity"],
                        "points": [[x0, y], [x1, y]],
                        "occluded": False,
                    })

        return {
            "version": 1,
            "width": w,
            "height": h,
            "layers": list(GUIDE_LAYERS),
            "paper": self.styles.paper,
            "occlusion_mode": occlusion_mode,
            "strokes": strokes,
        }
