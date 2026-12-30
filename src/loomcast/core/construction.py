"""Local guide frames and landmarks. All part dimensions come from the selected DNA."""
from dataclasses import dataclass
from math import radians, sin, cos

from .validation import keys, label
from .space import EPS, ZERO, Frame, vector, unit, add, sub, scale, rotate, cross, mix, scalar
from .solids import Profile


@dataclass(frozen=True)
class Form:
    frame: Frame
    radii: tuple
    surface: str
    profile: Profile | None = None

    def local(self, p, mapping="box"):
        """Box coordinates are normalized. Surface coordinates are angular, with normal relief."""
        u, v, offset = p
        a, b, c = self.radii
        if mapping == "box":
            return a*u, b*v, c*offset
        if mapping != "surface" or self.surface == "box":
            raise ValueError(f"{self.surface} 上的映射方式 {mapping} 不可用")
        lon = radians(u)
        if self.surface == "loft":
            if not -1 <= v <= 1:
                raise ValueError("放样体截面高度必须在 [-1,1] 内")
            xyz = self.profile.surface(lon, v, self.radii)
            if not offset:
                return xyz
            return add(xyz, scale(self.normal(p), offset))
        if self.surface == "ellipsoid":
            if not -90 <= v <= 90:
                raise ValueError("椭球纬度应位于 -90° 与 90° 之间")
            lat = radians(v)
            x, y, z = sin(lon)*cos(lat), sin(lat), cos(lon)*cos(lat)
            normal = unit((x/a, y/b, z/c))
        else:
            x, y, z = sin(lon), v, cos(lon)
            normal = unit((x/a, 0, z/c))
        return add((a*x, b*y, c*z), scale(normal, offset))

    def world(self, p, mapping="box"):
        return self.frame.world(self.local(p, mapping))

    def normal(self, p):
        if self.surface == "loft":
            angle = radians(p[0])
            y = max(-.99999, min(.99999, p[1]))
            def at(t, v):
                return self.profile.surface(t, v, self.radii)
            dx = sub(at(angle+1e-4, y), at(angle-1e-4, y))
            dy = sub(at(angle, y+1e-5), at(angle, y-1e-5))
            return unit(cross(unit(dx), unit(dy)))
        point = self.local((p[0], p[1], 0), "surface")
        n = tuple(x/(r*r) for x, r in zip(point, self.radii))
        if self.surface == "cylinder":
            n = (n[0], 0, n[2])
        return unit(n)

    def world_normal(self, point):
        return rotate(self.frame.rows, self.normal(point))


class Construction:
    """Build a parent-first tree. Preserve positional relationships across pose changes."""
    def __init__(self, specs, pose, nodes):
        if not isinstance(specs, list) or not specs or not isinstance(pose, dict):
            raise ValueError("需要非空 forms 和姿态表 pose")
        self.forms = {}
        self.anchors = {}
        self.nodes = nodes
        self.joints = {}
        self.socket_rows = {}
        for spec in specs:
            keys(spec, {"id", "parent", "origin", "pivot", "radii", "surface", "anchors", "profile", "joints", "orientation"})
            name = label(spec["id"])
            if name in self.forms:
                raise ValueError(f"体块重名 {name}")
            node_pose = pose.get(name, {})
            keys(node_pose, {"rotation", "position"})
            angles = vector(node_pose.get("rotation", ZERO))
            if "parent" in spec:
                parent_name = spec["parent"]
                if parent_name not in self.forms:
                    raise ValueError(f"{name} 需要先定义父体块 {parent_name}")
                parent = self.forms[parent_name]
                ref = label(spec["origin"])
                if ref not in self.anchors or self.anchors[ref]["form"] != parent_name:
                    raise ValueError(f"{name} 缺少父体块上的关节 {ref}")
                if "position" in node_pose:
                    raise ValueError("子关节位置由父体块锚点决定")
                joint = self.anchors[ref]["world"]
                space = spec.get("orientation", "parent")
                if space not in ("parent", "world"):
                    raise ValueError("连接姿态应相对父体块或世界坐标")
                socket = Frame(joint) if space == "world" else Frame(joint, self.socket_rows.get(ref, parent.frame.rows))
                base = socket.child(ZERO, angles)
            else:
                if "origin" in spec:
                    raise ValueError("根体块应由 pose.position 定位")
                base = Frame().child(vector(node_pose["position"]), angles)
            radii = nodes.point(spec["radii"])
            if min(radii) <= EPS:
                raise ValueError(f"{name} 半轴必须为正")
            surface = spec["surface"]
            if surface not in ("ellipsoid", "cylinder", "box", "loft"):
                raise ValueError("体块应为 ellipsoid、cylinder 、box 或 loft")
            if "pivot" in spec:
                pivot = nodes.point(spec["pivot"])
                center = base.world(tuple(-x*r for x, r in zip(pivot, radii)))
                base = Frame(center, base.rows)
            options = {}
            if name == "头" and "头.后颅深度比" in nodes.values:
                options = dict(rear_ratio=scalar(nodes.value("头.后颅深度比")),
                               base=nodes.point("头.颅底")[1], center=nodes.point("头.颅心")[1])
            profile = Profile(nodes.value(spec["profile"]), **options) if surface == "loft" else None
            form = self.forms[name] = Form(base, radii, surface, profile)
            for ref, anchor in spec.get("anchors", {}).items():
                if label(ref) in self.anchors:
                    raise ValueError(f"锚点重名 {ref}")
                keys(anchor, {"param", "map"})
                mapping = anchor.get("map", "box")
                uvw = nodes.point(anchor["param"])
                if mapping == "frontal":
                    # Midline projections are measured from the neutral face along local +Z.
                    # The unit is the distance from the cranial center to its top.
                    radius = radii[1]*(nodes.point("头.颅顶")[1]-nodes.point("头.颅心")[1])
                    if abs(uvw[0]) > EPS or radius <= EPS:
                        raise ValueError("正中点须处于中面，颅顶应高于颅心")
                    basepoint = form.local((0, uvw[1], 0), "surface")
                    point = form.frame.world(add(basepoint, (0, 0, radius*uvw[2])))
                    meta = dict(reference=form.frame.world(basepoint), relief=uvw[2], unit=radius)
                else:
                    point = form.world(uvw, mapping)
                    meta = {}
                self.anchors[ref] = dict(form=name, world=point,
                                         surface=mapping in {"surface", "frontal"}, **meta)
            for joint in spec.get("joints", []):
                self.move_group(name, joint, pose)
        unknown = set(pose) - self.forms.keys() - self.joints.keys()
        if unknown:
            raise ValueError(f"姿态含未定义的体块或关节 {sorted(unknown)}")

    def move_group(self, owner, spec, pose):
        """Pivot selected landmarks before creating any attached child forms."""
        joint = spec["id"]
        if joint in self.joints or joint in self.forms:
            raise ValueError(f"关节重名 {joint}")
        setting = pose.get(joint, {})
        keys(setting, {"rotation"})
        angles = vector(setting.get("rotation", ZERO))
        if spec.get("hinge") and (angles[1] or angles[2]):
            raise ValueError(f"{joint} 沿左右关节连线转动，只调第一个角度")
        anchors = spec["at"]
        pivot = self.anchors[anchors[0]]["world"]
        if len(anchors) == 2:
            pivot = mix(pivot, self.anchors[anchors[1]]["world"], .5)
        parent = Frame(pivot, self.forms[owner].frame.rows)
        turned = parent.child(ZERO, angles)
        self.joints[joint] = dict(parent=owner, at=anchors, pivot=pivot, rotation=angles,
                                 moves=spec["moves"])
        if angles == ZERO:
            return
        for key in spec["moves"]:
            point = self.anchors[key]
            if point["form"] != owner or key in self.socket_rows:
                raise ValueError(f"{joint} 的附着点异常 {key}")
            for field in ("world", "reference"):
                if field in point:
                    point[field] = turned.world(parent.local(point[field]))
            point["joint"] = joint
            self.socket_rows[key] = turned.rows

    def curve(self, spec):
        keys(spec, {"id", "form", "path", "anchors", "kind", "map", "pen", "occluders", "cull", "layer"})
        label(spec["id"])
        mapping = spec.get("map", "box")
        if "anchors" in spec:
            if "form" in spec or "path" in spec or "map" in spec or spec.get("cull"):
                raise ValueError("锚点路径与局部映射参数不能混用")
            points = [self.anchors[name]["world"] for name in spec["anchors"]]
            form = None
        else:
            form = self.forms[spec["form"]]
            points = [vector(p) for p in self.nodes.value(spec["path"])]
            if mapping not in {"box", "surface"}:
                raise ValueError("映射应为 box 或 surface")
        if spec.get("cull") and mapping != "surface":
            raise ValueError("只有曲面笔路可以按表面法线剔除背面")
        return form, mapping, points
