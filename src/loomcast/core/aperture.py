"""Visibility and angular sections of a globe. Only construction strokes leave this module."""
from math import pi, radians
import weakref

from .._backend import native

from .face_metrics import chord_metrics
from .lids import PEAKS
from .solids import occluded
from .space import EPS, add, dot, mix, rotate, sub, unit, linspace


class Aperture:
    """Mixed eye opening, with a projected straight inner half and a spherical outer half."""
    def __init__(self, p, guides, opening):
        self.p, self.guides, self.lid = weakref.proxy(p), guides, opening
        self.side = opening.side
        self.cam = p.camera
        self.eye = p.eyes.spheres[self.side]
        self.shut = not opening.openness
        self.angles = tuple(opening.angles[k] for k in PEAKS)
        levels = (self.angles[0], sum(self.angles)*.5, self.angles[1])
        # The orthographic simplifier is sensitive to tied errors on
        # symmetric arcs, so use the original vector trigonometry there.
        self.fast_curves = native is not None and self.cam.perspective
        if self.fast_curves:
            self.upper, self.middle, self.lower = (native.lid_boundary(opening, t, 32) for t in levels)
        else:
            self.upper, self.middle, self.lower = (opening.boundary(t) for t in levels)
        self.peak = len(self.upper)//2

    def measure_visibility(self):
        """Compute diagnostic readings independently of guide generation."""
        import numpy as np
        band = np.vstack((self.upper, self.middle, self.lower))
        nose = self.guides.nose_hits(band).reshape(3, -1)
        facing = self.facing(band).reshape(3, -1)
        medial = band.reshape(3, -1, 3)[:, :self.peak].reshape(-1, 3)
        facing[:, :self.peak] = self.medial_visible(medial).reshape(3, -1)
        clear = facing & ~self.obstructed(band).reshape(3, -1) & ~nose
        exposed = bool(clear.any())
        self.prepare_wedge()
        iris = 0.
        top = bottom = None
        if not self.shut and exposed:
            iris = self.exposure()
            top, bottom = self.sclera()

        def fraction(mask):
            return float((mask[1:].sum()+mask[:-1].sum())/(2*(len(mask)-1)))

        return dict(exposed=exposed, visibility=dict(iris=iris, sclera_upper=top, sclera_lower=bottom,
                    nose_on_axis=fraction(nose[1]), clear_axis=fraction(clear[1])))

    def prepare_wedge(self):
        corners = [self.lid.inner, self.upper[self.peak], self.lower[self.peak]]
        self.wedge, _ = self.cam.project_many(corners)

    def contains(self, points, xy=None):
        import numpy as np
        points = np.asarray(points)
        if self.shut:
            return np.zeros(points.shape[:-1], bool)
        if xy is None:
            xy, _ = self.cam.project_many(points)
        q = (points-self.lid.center)/self.lid.radius
        upper, lower = (self.lid.outer_normals[k] for k in PEAKS)
        lateral = (q @ upper <= EPS) & (q @ lower >= -EPS)
        inner, top, bottom = self.wedge

        def side(endpoint):
            dx, dy = endpoint-inner
            return self.lid.sign*(dx*(xy[..., 1]-inner[1])-dy*(xy[..., 0]-inner[0]))

        medial = (side(top) >= -EPS) & (side(bottom) <= EPS)
        return (q @ self.lid.front >= -EPS) & np.where(q @ self.lid.across >= 0, lateral, medial)

    def medial_visible(self, points):
        import numpy as np
        q = np.asarray(points)-self.lid.center
        eye = np.asarray(self.cam.eye)
        sight = eye-points if self.cam.perspective else -np.asarray(self.cam.axes[2])
        advance = np.sum(q*sight, axis=-1)
        closest2 = np.sum(q*q, axis=-1)-advance**2 / np.maximum(np.sum(sight*sight, axis=-1), EPS)
        return (advance > 0) | (closest2 > self.lid.radius**2)

    def facing(self, world):
        import numpy as np
        from .eyes import facing
        if self.cam.perspective:
            return facing(self.eye, world, camera_eye=self.cam.eye)
        return facing(self.eye, world, view=-np.asarray(self.cam.axes[2]))

    def obstructed(self, points):
        import numpy as np
        points = np.asarray(points)
        if native is not None:
            self.p._ensure_bounds()
            return self.p.bounds.mask(points, True)
        rays = self.cam.rays(points)
        hidden = self.p.obstructed(points, ignore={"Head"})
        form = self.p.tree.forms["Head"]
        surface = skin_proxy(form, points)
        test = self.p.jaw.occluded if self.p.jaw else occluded
        hidden |= test(form, self.cam.rays(surface), surface)
        hidden |= bridge_occluded(form, rays, points, self.p.jaw)
        return hidden

    def visible(self, points):
        xy, ok = self.cam.project_many(points)
        ok &= ((xy[:, 0] >= 0) & (xy[:, 0] < self.p.w) & (xy[:, 1] >= 0) & (xy[:, 1] < self.p.h))
        ok &= self.facing(points)
        ok &= self.contains(points, xy)
        if ok.any():
            test = points[ok]
            ok[ok] = ~(self.guides.nose_hits(test) | self.obstructed(test))
        return ok

    def grid_guides(self):
        lid = self.lid
        ink = "EyeGrid" if self.p.styles.has_pen("EyeGrid") else "BackLines"
        for label, basis in (("EyeballEquator", lid.across), ("EyeMeridian", lid.up)):
            knots = [0.] if label == "EyeballEquator" else [0., *self.angles]
            if self.fast_curves:
                a = sorted({round(t*1e14)/1e14 for t in linspace(-pi, pi, 129) + knots})
                points = native.circle(lid.center, lid.radius, lid.front, basis, a)
            else:
                import numpy as np
                a = np.unique(np.round(np.r_[np.linspace(-np.pi, np.pi, 129), knots], 14))
                points = lid.center+lid.radius*(np.cos(a)[:, None]*lid.front+np.sin(a)[:, None]*basis)
            through = [add(lid.center, tuple(lid.radius*t for t in lid.ray(angle))) for angle in knots]
            self.p.emit(self.side+label, "Structure", points, ink, through=through)

    def frame_guides(self):
        pen = "EyeOpening" if self.p.styles.has_pen("EyeOpening") else "BonePoints"
        section = "Section" if self.p.colored_guides else "Guides"
        levels = [("ClosedEye", self.middle, self.angles[0])] if self.shut else [
            ("UpperLid", self.upper, self.angles[0]), ("LowerLid", self.lower, self.angles[1])]
        mid = self.peak
        for key, points, angle in levels:
            if self.fast_curves:
                trace = native.circle(self.lid.center, self.lid.radius, self.lid.ray(angle),
                                      self.lid.across, list(map(radians, linspace(-19., 19., 25))))
            else:
                import numpy as np
                trace = self.lid.samples(angle, np.radians(np.linspace(-19., 19., 25)))
            self.p.emit(self.side+key+"HeightArc", "Planes", trace, section, through=[points[mid]])
            self.p.emit(self.side+key+"InnerLine", "Planes", points[:mid+1:mid], pen)
            self.p.emit(self.side+key+"OuterArc", "Planes", points[mid:], pen)

    def cap_guides(self):
        from .eyes import surface_point
        if self.fast_curves:
            boundary = native.iris_boundary(self.eye, linspace(0., 2*pi, 97))
        else:
            import numpy as np
            a = np.linspace(0., 2*np.pi, 97)
            radius = self.eye["iris_radius"]
            boundary = surface_point(self.eye, radius*np.cos(a), radius*np.sin(a))
        ink = "IrisCap" if self.p.styles.has_pen("IrisCap") else "Guides"
        self.p.emit(self.side+"IrisRing", "Structure", boundary, ink)

    def weights(self, points):
        import numpy as np
        q = points-self.eye["center"]
        if not self.cam.perspective:
            return np.maximum(0., q @ -np.asarray(self.cam.axes[2]))
        sight = self.cam.eye-points
        z = np.maximum(self.cam.near, -sight @ self.cam.axes[2])
        weight = np.maximum(0., np.sum(q*sight, axis=1))/z**3
        if self.cam.fisheye:
            theta = np.arctan2(np.linalg.norm(sight @ np.array(self.cam.axes[:2]).T, axis=1), z)
            weight *= np.divide(theta, np.tan(theta), out=np.ones_like(theta), where=theta > EPS)*np.cos(theta)**2
        return weight

    def exposure(self):
        import numpy as np
        from .eyes import surface_point
        eye = self.eye
        n = 16
        rings = np.sqrt((np.arange(n)+.5)/n)[:, None]
        angles = (np.arange(40) + np.arange(n)[:, None]*.381966)*2*np.pi/40
        x, y = (rings*np.cos(angles)).ravel(), (rings*np.sin(angles)).ravel()
        radius = eye["iris_radius"]
        world = surface_point(eye, x*radius, y*radius)
        weight = self.weights(world)/((world-eye["center"]) @ eye["axis"])
        total = weight.sum()
        return float(weight[self.visible(world)].sum()/total) if total > EPS else None

    def sclera(self):
        import numpy as np
        x = (np.arange(80)+.5)/40.-1.
        theta = ((np.arange(80)+.5)/80.-.5)*np.pi
        points = self.lid.samples(theta[:, None], np.arcsin(x)).reshape(-1, 3)
        visible = self.visible(points)
        if not visible.any():
            return None, None
        q = points[visible]-self.eye["center"]
        u, v = q @ self.eye["right"], q @ self.eye["up"]
        radius = self.eye["iris_radius"]
        white = (np.abs(u) < radius) & ((u*u+v*v > radius*radius) | (q @ self.eye["axis"] <= 0))
        weights = self.weights(points[visible])
        if weights.sum() <= EPS:
            return None, None
        return tuple(float(weights[white & (s*v > 0)].sum()/weights.sum()) for s in (1, -1))

    def report(self):
        pins = self.p.report["anchors"]
        screen = self.p.locate(self.lid.inner)["screen"]
        y = self.p.locate(add(self.lid.inner, tuple(.01*x for x in self.lid.up)))["screen"]
        up = sub(y, screen) if y and screen else (0., -1.)
        frame = self.p.tree.forms["Head"].frame
        x, y, z = sub(frame.local(self.lid.outer), frame.local(self.lid.inner))
        midpoint = mix(self.lid.inner, self.lid.outer, .5)
        toward = unit(sub(self.cam.eye, midpoint)) if self.cam.perspective else tuple(-x for x in self.cam.axes[2])
        offsets = {key: dot(sub(pins[self.side+key]["world"], self.lid.center), self.lid.up)/self.lid.radius
                   for key in ("InnerCanthus", "OuterCanthus")}
        return dict(geometry="mixed-quad-v1", equator_heights=offsets, planes=self.lid.planes(),
                    grid=dict(origin=self.lid.center, equator_normal=self.lid.up,
                              meridian_normal=self.lid.across, front=self.lid.front),
                    corners=[self.side+k for k in ("InnerCanthus", "OuterCanthus")],
                    edges=self.lid.frame(),
                    chord=chord_metrics(pins, self.side, up), pitch_deg=self.lid.pitch,
                    facing=dot(toward, self.lid.front),
                    head_front_cosine=dot(toward, rotate(frame.rows, (0, 0, 1))),
                    chord_local=(x, y, z), depth_to_width=abs(z/x) if abs(x) > EPS else None,
                    openness=self.lid.openness, shift=self.lid.shift, across=self.lid.across,
                    up=self.lid.up, front=self.lid.front)


def bridge_occluded(head, rays, points, jaw=None):
    import numpy as np
    matrix = np.asarray(head.frame.rows)
    a = (rays-head.frame.origin) @ matrix / head.radii
    b = (points-head.frame.origin) @ matrix / head.radii
    dx = b[:, 0]-a[:, 0]
    t = np.divide(-a[:, 0], dx, out=np.zeros_like(dx), where=np.abs(dx) > EPS)
    crossing = (t > EPS) & (t < 1-EPS)
    if not crossing.any():
        return crossing
    i = np.flatnonzero(crossing)
    c = a[i]+t[i, None]*(b[i]-a[i])
    y, z = c[:, 1:].T
    cx, cz, rx, rz = head.profile.at(np.clip(y, -1., 1.)).T
    depth = np.where(z < cz, head.profile.rear_depth(y, rz), rz)
    inside = (cx/np.maximum(rx, EPS))**2 + ((z-cz)/np.maximum(depth, EPS))**2 < 1-EPS
    if jaw:
        world = rays[i]+t[i, None]*(points[i]-rays[i])
        inside &= (world-jaw.pivot) @ jaw.normal >= 0.
    crossing[i] = inside & (np.abs(y) < 1)
    return crossing


def skin_proxy(head, world, *, keep_relief=True):
    import numpy as np
    matrix = np.asarray(head.frame.rows)
    xyz = (world-head.frame.origin) @ matrix / head.radii
    x, y, z = xyz.T
    cx, cz, rx, rz = head.profile.at(np.clip(y, -1., 1.)).T
    z_skin = cz + rz*np.sqrt(np.maximum(0., 1.-((x-cx)/np.maximum(rx, EPS))**2))
    projected = np.maximum(z, z_skin) if keep_relief else z_skin
    xyz[:, 2] = np.where((np.abs(x-cx) < rx) & (np.abs(y) < 1.), projected, z)
    return (xyz*head.radii) @ matrix.T + head.frame.origin
