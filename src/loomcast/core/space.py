"""Right-handed world; positive camera depth, canvas Y down. No paint operations."""
from dataclasses import dataclass
from math import atan, atan2, cos, degrees, hypot, isfinite, radians, sin, sqrt, tan

EPS = 1e-9
ZERO = (0., 0., 0.)
IDENTITY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))


def linspace(start, stop, count):
    """Inclusive uniform samples with an exact endpoint, for short guide paths."""
    step = (stop - start) / (count - 1)
    return [start + i*step for i in range(count-1)] + [stop]


def scalar(x):
    if type(x) not in (int, float) or not isfinite(x):
        raise ValueError(f"Expected a finite number, got {x!r}")
    return float(x)


def vector(x, n=3):
    if not isinstance(x, (list, tuple)) or len(x) != n:
        raise ValueError(f"Expected {n} components, got {x!r}")
    return tuple(map(scalar, x))


def add(a, b):
    if len(a) == len(b) == 3:
        return a[0]+b[0], a[1]+b[1], a[2]+b[2]
    return tuple(x+y for x, y in zip(a, b, strict=True))


def sub(a, b):
    if len(a) == len(b) == 3:
        return a[0]-b[0], a[1]-b[1], a[2]-b[2]
    return tuple(x-y for x, y in zip(a, b, strict=True))


def scale(a, k):
    if len(a) == 3:
        return k*a[0], k*a[1], k*a[2]
    return tuple(k*x for x in a)


def mix(a, b, t):
    if len(a) == len(b) == 3:
        u = 1-t
        return u*a[0]+t*b[0], u*a[1]+t*b[1], u*a[2]+t*b[2]
    return add(scale(a, 1-t), scale(b, t))


def dot(a, b):
    if len(a) == len(b) == 3:
        return sum((a[0]*b[0], a[1]*b[1], a[2]*b[2]))
    return sum(x*y for x, y in zip(a, b, strict=True))


def cross(a, b):
    x, y, z = a
    i, j, k = b
    return y*k-z*j, z*i-x*k, x*j-y*i


def unit(a):
    length = sqrt(dot(a, a))
    if length <= EPS:
        raise ValueError("The axis has zero length or the camera up vector is parallel to the viewing direction")
    return scale(a, 1/length)


def rotate(rows, p):
    a, b, c = rows
    x, y, z = p
    return (sum((a[0]*x, a[1]*y, a[2]*z)),
            sum((b[0]*x, b[1]*y, b[2]*z)),
            sum((c[0]*x, c[1]*y, c[2]*z)))


def compose(a, b):
    bt = tuple(zip(*b))
    return tuple(tuple(dot(r, col) for col in bt) for r in a)


def rotation(degrees_xyz):
    # Intrinsic orientation expressed as Rz @ Ry @ Rx for column vectors.
    x, y, z = map(radians, vector(degrees_xyz))
    rx = ((1, 0, 0), (0, cos(x), -sin(x)), (0, sin(x), cos(x)))
    ry = ((cos(y), 0, sin(y)), (0, 1, 0), (-sin(y), 0, cos(y)))
    rz = ((cos(z), -sin(z), 0), (sin(z), cos(z), 0), (0, 0, 1))
    return compose(rz, compose(ry, rx))


def fov_to_focal_mm(fov_deg: float) -> float:
    """Convert vertical FOV (degrees) to 35mm full-frame equivalent focal length (24mm height)."""
    fov = scalar(fov_deg)
    if not 0 < fov < 180:
        raise ValueError("Vertical field of view must be in (0, 180) degrees")
    return 12.0 / tan(radians(fov) / 2.0)


def focal_mm_to_fov(focal_mm: float) -> float:
    """Convert 35mm full-frame equivalent focal length (mm) to vertical FOV (degrees)."""
    focal = scalar(focal_mm)
    if focal <= EPS:
        raise ValueError("Equivalent focal length must be positive")
    return degrees(2.0 * atan(12.0 / focal))


@dataclass(frozen=True)
class Frame:
    origin: tuple = ZERO
    rows: tuple = IDENTITY

    def world(self, p):
        return add(self.origin, rotate(self.rows, p))

    def local(self, p):
        return rotate(tuple(zip(*self.rows)), sub(p, self.origin))

    def child(self, anchor, angles):
        return Frame(self.world(anchor), compose(self.rows, rotation(angles)))


@dataclass(frozen=True)
class Camera:
    eye: tuple
    axes: tuple
    center: tuple
    f: float
    near: float
    far: float
    perspective: bool
    fisheye: bool = False

    @classmethod
    def create(cls, settings, width, height):
        kind = settings["type"]
        if kind not in ("perspective", "orthographic", "fisheye"):
            raise ValueError(f"Unknown camera type {kind}")
        eye = vector(settings["eye"])
        forward = unit(sub(vector(settings["target"]), eye))
        side = unit(cross(forward, vector(settings.get("up", [0, 1, 0]))))
        up = unit(cross(side, forward))
        near, far = scalar(settings["near"]), scalar(settings["far"])
        if not 0 < near < far:
            raise ValueError("Expected 0 < near < far")
        center = vector(settings.get("center", [width/2, height/2]), 2)
        if kind != "orthographic":
            if ("focal_px" in settings) == ("fov_y" in settings):
                raise ValueError("A perspective camera needs exactly one of focal_px and fov_y")
            if "fov_y" in settings:
                fov = scalar(settings["fov_y"])
                if not (0 < fov < 180 or (kind == "fisheye" and fov == 180)):
                    raise ValueError("Vertical field of view must be between 0 and 180 degrees")
                f = (height/radians(fov) if kind == "fisheye"
                     else height / (2*tan(radians(fov)/2)))
            else:
                f = scalar(settings["focal_px"])
        else:
            f = scalar(settings["px_per_unit"])
        if f <= EPS:
            raise ValueError("Focal length or orthographic scale must be positive")
        return cls(eye, (side, up, forward), center, f, near, far,
                   kind != "orthographic", kind == "fisheye")

    def camera(self, world):
        return rotate(self.axes, sub(world, self.eye))

    def screen(self, p):
        x, y, depth = p
        if depth < self.near-EPS or depth > self.far+EPS or depth <= 0:
            raise ValueError("Clip the point to the visible depth range before projection")
        k = self.f / depth if self.perspective else self.f
        if self.fisheye and (radius := hypot(x, y)) > EPS:
            k = self.f * atan2(radius, depth) / radius
        return self.center[0]+x*k, self.center[1]-y*k

    def vanish(self, direction):
        x, y, z = rotate(self.axes, unit(direction))
        if not self.perspective or self.fisheye or abs(z) <= EPS:
            return None
        return self.center[0]+self.f*x/z, self.center[1]-self.f*y/z

    def ray_start(self, world):
        depth = self.camera(world)[2]
        if self.perspective:
            return mix(self.eye, world, self.near/max(self.near, depth))
        return sub(world, scale(self.axes[2], depth-self.near))

    def rays(self, world):
        """Vectorized near-plane origins, matching ray_start for every camera law."""
        import numpy as np
        pts = np.asarray(world, dtype=float)
        z = ((pts-self.eye) @ self.axes[2])[..., None]
        if self.perspective:
            return self.eye + (pts-self.eye) * (self.near/np.maximum(z, self.near))
        return pts - (z-self.near)*self.axes[2]

    def project_many(self, world):
        """Project samples for visibility and extrema. Return a separate depth mask."""
        import numpy as np
        camera = (np.asarray(world, dtype=float)-self.eye) @ np.asarray(self.axes).T
        xy, z = camera[..., :2], camera[..., 2]
        valid = (z >= self.near) & (z <= self.far)
        if self.perspective:
            depth = np.maximum(z, self.near)
            factor = self.f/depth
            if self.fisheye:
                r = np.linalg.norm(xy, axis=-1)
                factor = np.divide(self.f*np.arctan2(r, depth), r, out=factor, where=r > EPS)
            xy = xy*factor[..., None]
        else:
            xy = xy*self.f
        return self.center + xy*(1., -1.), valid

    def depth_clip(self, start, end):
        z0, z1 = start[2], end[2]
        if abs(z1-z0) < EPS:
            return (0., 1.) if self.near <= z0 <= self.far else None
        t, u = sorted(((self.near-z0)/(z1-z0), (self.far-z0)/(z1-z0)))
        t, u = max(0., t), min(1., u)
        return (t, u) if t < u else None


ANGLES = {
    "one_point": (0, 0), "two_point": (32, 0), "three_point": (32, 25), "high_angle": (0, 40),
    "low_angle": (0, -32), "birds_eye": (25, 68), "worms_eye": (30, -60),
    "orthographic": (0, 0), "isometric": (45, 35.264389682754654), "fisheye": (0, 0),
    "wide": (17, 12), "telephoto": (16, 0), "top_down": (0, 90), "bottom_up": (0, -90),
}


def preset(name, target, extent, height, yaw=None, pitch=None, roll=0, fov=None, distance=None):
    """Orbit camera around the subject, fitting the requested height at the target plane."""
    if name not in ANGLES:
        raise ValueError(f"Choose a lens from {', '.join(ANGLES)}")
    target = vector(target)
    h, v = ANGLES[name]
    h, v = map(radians, (h if yaw is None else scalar(yaw), v if pitch is None else scalar(pitch)))
    ortho = name in ("orthographic", "isometric")
    angle = {"fisheye": 118, "wide": 78, "telephoto": 16}.get(name, 34) if fov is None else scalar(fov)
    if not 0 < angle < 180 and not (name == "fisheye" and angle == 180):
        raise ValueError("Field of view exceeds the lens range")
    extent = scalar(extent)
    if extent <= 0:
        raise ValueError("Frame height must be positive")
    dist = (extent/(2*tan(radians(angle)/2)) if name != "fisheye"
            else max(.64*extent, extent/(2*tan(radians(angle)/2))))
    if distance is not None:
        dist = scalar(distance)
    if dist <= 0:
        raise ValueError("Camera distance must be positive")
    view = (sin(h)*cos(v), sin(v), cos(h)*cos(v))
    eye = add(target, scale(view, dist))
    up = (-sin(h)*sin(v), cos(v), -cos(h)*sin(v))
    tilt = radians(scalar(roll))
    up = add(scale(up, cos(tilt)), scale((cos(h), 0., -sin(h)), sin(tilt)))
    result = dict(eye=eye, target=target, up=up, near=dist/1000, far=dist*100+extent)
    if ortho:
        return dict(result, type="orthographic", px_per_unit=height/extent)
    return dict(result, type="fisheye" if name == "fisheye" else "perspective", fov_y=angle)


def screen_clip(a, b, width, height):
    """Liang–Barsky line clipping in canvas coordinates."""
    lo, hi = 0., 1.
    for x, y, bound in zip(a, b, (width-1, height-1), strict=True):
        if abs(y-x) < EPS:
            if not 0 <= x <= bound:
                return None
        else:
            p, q = sorted((-x/(y-x), (bound-x)/(y-x)))
            lo, hi = max(lo, p), min(hi, q)
            if lo >= hi:
                return None
    return lo, hi
