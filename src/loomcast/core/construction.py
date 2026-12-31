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
            raise ValueError(f"{self.surface} does not support {mapping} mapping")
        lon = radians(u)
        if self.surface == "loft":
            if not -1 <= v <= 1:
                raise ValueError("Loft section height must be in [-1, 1]")
            xyz = self.profile.surface(lon, v, self.radii)
            if not offset:
                return xyz
            return add(xyz, scale(self.normal(p), offset))
        if self.surface == "ellipsoid":
            if not -90 <= v <= 90:
                raise ValueError("Ellipsoid latitude must be between -90° and 90°")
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
            raise ValueError("Supply nonempty forms and a pose object")
        self.forms = {}
        self.anchors = {}
        self.nodes = nodes
        self.joints = {}
        self.socket_rows = {}
        for spec in specs:
            keys(spec, {"id", "parent", "origin", "pivot", "radii", "surface", "anchors", "profile", "joints", "orientation"})
            name = label(spec["id"])
            if name in self.forms:
                raise ValueError(f"Duplicate form {name}")
            node_pose = pose.get(name, {})
            keys(node_pose, {"rotation", "position"})
            angles = vector(node_pose.get("rotation", ZERO))
            if "parent" in spec:
                parent_name = spec["parent"]
                if parent_name not in self.forms:
                    raise ValueError(f"Define the parent form {parent_name} before {name}")
                parent = self.forms[parent_name]
                ref = label(spec["origin"])
                if ref not in self.anchors or self.anchors[ref]["form"] != parent_name:
                    raise ValueError(f"The parent of {name} has no joint named {ref}")
                if "position" in node_pose:
                    raise ValueError("A child joint takes its position from an anchor on its parent")
                joint = self.anchors[ref]["world"]
                space = spec.get("orientation", "parent")
                if space not in ("parent", "world"):
                    raise ValueError("Orient attached forms relative to their parent or the world")
                socket = Frame(joint) if space == "world" else Frame(joint, self.socket_rows.get(ref, parent.frame.rows))
                base = socket.child(ZERO, angles)
            else:
                if "origin" in spec:
                    raise ValueError("Set pose.position for the root form")
                base = Frame().child(vector(node_pose["position"]), angles)
            radii = nodes.point(spec["radii"])
            if min(radii) <= EPS:
                raise ValueError(f"The semi-axes of {name} must be positive")
            surface = spec["surface"]
            if surface not in ("ellipsoid", "cylinder", "box", "loft"):
                raise ValueError("Choose ellipsoid, cylinder, box or loft")
            if "pivot" in spec:
                pivot = nodes.point(spec["pivot"])
                center = base.world(tuple(-x*r for x, r in zip(pivot, radii)))
                base = Frame(center, base.rows)
            options = {}
            if name == "Head" and "Head.RearDepthRatio" in nodes.values:
                options = dict(rear_ratio=scalar(nodes.value("Head.RearDepthRatio")),
                               base=nodes.point("Head.SkullBase")[1], center=nodes.point("Head.CranialCenter")[1])
            profile = Profile(nodes.value(spec["profile"]), **options) if surface == "loft" else None
            form = self.forms[name] = Form(base, radii, surface, profile)
            for ref, anchor in spec.get("anchors", {}).items():
                if label(ref) in self.anchors:
                    raise ValueError(f"Duplicate anchor {ref}")
                keys(anchor, {"param", "map"})
                mapping = anchor.get("map", "box")
                uvw = nodes.point(anchor["param"])
                if mapping == "frontal":
                    # Midline projections are measured from the neutral face along local +Z.
                    # The unit is the distance from the cranial center to its top.
                    radius = radii[1]*(nodes.point("Head.Crown")[1]-nodes.point("Head.CranialCenter")[1])
                    if abs(uvw[0]) > EPS or radius <= EPS:
                        raise ValueError("Midline points must lie in the median plane. The crown must be above the cranial center")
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
            raise ValueError(f"Unknown forms or joints in pose {sorted(unknown)}")

    def move_group(self, owner, spec, pose):
        """Pivot selected landmarks before creating any attached child forms."""
        joint = spec["id"]
        if joint in self.joints or joint in self.forms:
            raise ValueError(f"Duplicate joint {joint}")
        setting = pose.get(joint, {})
        keys(setting, {"rotation"})
        angles = vector(setting.get("rotation", ZERO))
        if spec.get("hinge") and (angles[1] or angles[2]):
            raise ValueError(f"{joint} rotates about the line joining its left and right pivots. Only the first angle can change")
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
                raise ValueError(f"Invalid attachment {key} for joint {joint}")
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
                raise ValueError("Specify either an anchor path or local mapping parameters")
            points = [self.anchors[name]["world"] for name in spec["anchors"]]
            form = None
        else:
            form = self.forms[spec["form"]]
            points = [vector(p) for p in self.nodes.value(spec["path"])]
            if mapping not in {"box", "surface"}:
                raise ValueError("Choose box or surface mapping")
        if spec.get("cull") and mapping != "surface":
            raise ValueError("Only surface paths support back-face culling by surface normal")
        return form, mapping, points
