"""Globe and solid-angle iris with an independently anchored medial canthus."""
from math import asin, cos, dist, isfinite, pi, sin, sqrt

from .._backend import native

from .lids import Opening, attach_corners, lid_controls
from .space import add, cross, dot, rotate, scalar, scale, sub, unit, vector, linspace

EYE_GEOMETRY = "iris-solid-angle-v1"
SOLID_ANGLE = "Eye.IrisSolidAngle"


def fixation(pins, target, direction, mode):
    """Reconstruct rays from the actual pins. Check orientation, even beyond a target."""
    result = dict(mode=mode, target=target, error={}, miss={})
    for side in ("Left", "Right"):
        start, end = (pins[side+key]["world"] for key in ("EyeballCenter", "IrisCenter"))
        axis = unit(sub(end, start))
        goal = sub(target, start) if target is not None else direction
        advance = max(0., dot(goal, axis))
        result["error"][side] = dist(axis, unit(goal))
        # For parallel / neutral gaze only the directional residual has a unit.
        result["miss"][side] = dist(goal, scale(axis, advance)) if target is not None else None
    return result


def cone_half_angle(omega):
    """Steradians to radians, stable for a narrow circular cone."""
    omega = scalar(omega)
    if not 0 < omega < 2*pi:
        raise ValueError("The iris solid angle must be in (0, 2π) steradians")
    return 2*asin(sqrt(omega/(4*pi)))


def eye_dimensions(value):
    r, inset = (scalar(value(k)) for k in ("Eye.RadiusRatio", "Eye.RecessionRatio"))
    if r < .5 or inset <= 0:
        raise ValueError("The eyeball diameter must span the eye opening and its center must be recessed")
    omega = scalar(value(SOLID_ANGLE))
    return r, inset, omega, cone_half_angle(omega)


def _surface_pin(eye, u=0., v=0.):
    radius = scalar(eye["radius"])
    z2 = radius*radius - (u*u + v*v)
    if radius <= 0 or not isfinite(z2) or z2 < -1e-12*radius*radius:
        raise ValueError("Eyeball surface sample exceeds the radius")
    z = sqrt(max(0., z2))
    return tuple(c + z*a + u*b + v*d for c, a, b, d in
                 zip(eye["center"], eye["axis"], eye["right"], eye["up"]))


def surface_point(eye, u=0., v=0.):
    """Lift transverse coordinates to the front of the globe in its gaze frame."""
    import numpy as np
    if isinstance(u, (float, int)) and isinstance(v, (float, int)):
        return np.asarray(_surface_pin(eye, u, v))
    u, v = np.broadcast_arrays(np.asarray(u, dtype=float), np.asarray(v, dtype=float))
    radius = scalar(eye["radius"])
    radius2 = radius * radius
    z2 = radius2 - (u*u + v*v)
    if radius <= 0 or not np.all(np.isfinite(z2)) or np.any(z2 < -1e-12 * radius2):
        raise ValueError("Eyeball surface sample exceeds the radius")
    z = np.sqrt(np.maximum(0., z2))
    return (np.asarray(eye["center"]) + z[..., None] * eye["axis"]
            + u[..., None] * eye["right"] + v[..., None] * eye["up"])


def facing(eye, point, *, camera_eye=None, view=None):
    """Test the local globe normal, not the orientation of the entire iris."""
    import numpy as np
    p = np.asarray(point, dtype=float)
    if camera_eye is None and view is None:
        raise ValueError("Eye visibility requires a camera position or an orthographic viewing direction")
    ray = np.asarray(camera_eye) - p if camera_eye is not None else np.asarray(view)
    return np.sum((p - eye["center"]) * ray, axis=-1) > 0.


def mark_gaze(p, side, origin, tip):
    """Keep the arrowhead perpendicular to the projected shaft, including camera roll."""
    a, b = p.locate(origin), p.locate(tip)
    ink = "IrisCap" if p.styles.has_pen("IrisCap") else "Guides"
    p.emit(side+"VisualAxis", "Structure", [origin, tip], ink)
    if not a["screen"] or not b["in_frame"]:
        return
    start, end = a["screen"], b["screen"]
    length = dist(start, end)
    size = max(3., min(p.w, p.h)*.007)
    if length < 2.:
        return
    direction = unit(sub(end, start))
    size = min(size*.72, length*.38)
    base = sub(end, scale(direction, size))
    wing = scale((-direction[1], direction[0]), size*.48)
    glyph = [add(base, wing), end, sub(base, wing)]
    if all(0 <= x <= p.w-1 and 0 <= y <= p.h-1 for x, y in glyph):
        p.add_line(side+"GazeArrow", "Structure", glyph, ink)


class EyeStudy:
    def __init__(self, p, gaze, expression):
        self.enabled = gaze is not None
        head = p.tree.forms["Head"]
        frame = head.frame
        forward = rotate(frame.rows, (0, 0, 1))
        up = rotate(frame.rows, (0, 1, 0))
        aim = (gaze or {}).get("target")
        target = vector(aim) if aim is not None else p.camera.eye if self.enabled and p.camera.perspective else None
        self.view = scale(p.camera.axes[2], -1)
        self.spheres = {}
        self.openings = {}
        anchors = p.tree.anchors
        self.controls = lid_controls(p.nodes.value, p.nodes.values)
        r, inset, omega, alpha = eye_dimensions(p.nodes.value)
        for side in ("Left", "Right"):
            center, w = attach_corners(p.tree, side, self.controls[0], r, inset)
            if head.profile is not None:
                x, y, z = (a/b for a, b in zip(frame.local(center), head.radii))
                cx, cz, rx, rz = head.profile.at(y)
                rear = head.profile.rear_depth(y, rz)
                if not (-1 < y < 1 and rx > 0 and rear > 0) or (
                        z < cz and ((x-cx)/rx)**2 + ((z-cz)/rear)**2 >= 1):
                    raise ValueError("The eyeball center lies behind the rear skull section")
            axis = unit(sub(target, center)) if target is not None else self.view if self.enabled else forward
            if aim is not None and (dot(axis, forward) <= 0 or dist(target, center) <= w*r):
                raise ValueError("The fixation point must lie in front of the head and outside the eyes")
            right = cross(up, axis)
            if dot(right, right) < 1e-10:
                right = cross(rotate(frame.rows, (0, 0, 1)), axis)
            right = unit(right)
            vertical = unit(cross(axis, right))
            eye = dict(center=center, radius=w*r, axis=axis, right=right, up=vertical,
                       iris=dict(normal=axis, solid_angle_sr=omega, half_angle_rad=alpha,
                                 cos_half_angle=cos(alpha)), iris_radius=w*r*sin(alpha))
            pole = _surface_pin(eye)
            eye["pole"] = pole
            self.spheres[side] = eye
            self.openings[side] = Opening(p.tree, side, expression.get(side+"EyeOpenness", 1),
                                          eye, self.controls, gaze=self.enabled)
            def pin(k, xyz):
                anchors[side+k] = dict(form="Head", world=xyz, surface=False, eye=side)
            pin("EyeballCenter", center)
            pin("IrisCenter", pole)
            for suffix, x, y in (("Left", -1, 0), ("Right", 1, 0), ("Top", 0, 1), ("Bottom", 0, -1)):
                radius = eye["iris_radius"]
                pin("Iris"+suffix, _surface_pin(eye, x*radius, y*radius))
        p.report["eyes"] = dict(target=target, spheres=self.spheres, geometry=EYE_GEOMETRY)
        mode = "neutral" if not self.enabled else "target" if aim is not None else "camera"
        p.report["face"]["fixation"] = fixation(anchors, target, self.view if self.enabled else forward, mode)

    def guide(self, p, guides, *, measurements_only=False):
        from .aperture import Aperture
        self.apertures = {}
        report = p.report["face"]["openings"] = {}
        for side, s in self.spheres.items():
            aperture = self.apertures[side] = Aperture(p, guides, self.openings[side])
            if measurements_only:
                continue
            report[side] = dict(aperture.report(), ratios=self.controls)
            aperture.grid_guides()
            center = s["center"]
            view = unit(sub(p.camera.eye, center)) if p.camera.perspective else self.view
            h = unit(cross(p.camera.axes[1], view))
            v = unit(cross(view, h))
            if aperture.fast_curves:
                ring = native.circle(center, s["radius"], h, v, linspace(0., 2*pi, 65))
            else:
                import numpy as np
                angles = np.linspace(0., 2*pi, 65)
                ring = center+s["radius"]*(np.cos(angles)[:, None]*h + np.sin(angles)[:, None]*v)
            p.emit(side+"EyeballRing", "Structure", ring, "BackLines")
            aperture.cap_guides()
            mark_gaze(p, side, center, s["pole"])

    def measure_visibility(self, p, *, names=None):
        import numpy as np
        data = p.report["anchors"]
        for side, s in self.spheres.items():
            def at(k):
                return data[side+k]
            aperture = self.apertures[side]
            if names is None:
                p.report["face"]["openings"][side].update(aperture.measure_visibility())
            else:
                aperture.prepare_wedge()
            if not aperture.medial_visible(np.asarray([at("InnerCanthus")["world"]]))[0]:
                at("InnerCanthus")["blocked_by"].append("Eyeball")
            for k in ("OuterCanthus", *aperture.lid.angles):
                if not aperture.facing([at(k)["world"]])[0]:
                    at(k)["blocked_by"].append("EyeballBack")
            center = s["center"]
            view = unit(sub(p.camera.eye, center)) if p.camera.perspective else self.view
            camera_eye = p.camera.eye if p.camera.perspective else None
            pins = [(k, v) for k, v in data.items() if v.get("eye") == side and not k.endswith("EyeballCenter")
                    and (names is None or k in names)]
            if not pins:
                continue
            samples = np.asarray([v["world"] for _, v in pins])
            inside = aperture.contains(samples)
            obstructed = aperture.obstructed(samples)
            for (name, item), hit, hidden in zip(pins, inside, obstructed):
                if hidden and not item["blocked_by"]:
                    item["blocked_by"].append("SocketOcclusion")
                if not facing(s, item["world"], camera_eye=camera_eye, view=view):
                    item["blocked_by"].append("EyeballBack")
                if aperture.shut:
                    item["blocked_by"].append("ClosedEye")
                elif not hit or item["screen"] is None:
                    item["blocked_by"].append("Eyelids")


def eye_side(name: str) -> str:
    """Return the neutral-sheet side of an eye landmark."""
    for side in ("Left", "Right"):
        if name.startswith(side):
            return side
    raise ValueError(f"Expected a left or right eye landmark, got {name!r}")
