"""Swept elliptic sections, approximate visibility for sparse landmarks."""
from array import array
from bisect import bisect_left
from functools import cached_property
from math import cos, sin, pi

from .._backend import native
from .space import EPS, add, compose, dot, vector, sub, rotate, rotation, unit, cross, mix


class Profile:
    """Rows: height, horizontal and depth offset, half-width and half-depth."""
    def __init__(self, rows, *, rear_ratio=1., base=-1., center=0.):
        table = [vector(row, 5) for row in rows]
        if (len(table) < 3 or table[0][0] != -1 or table[-1][0] != 1
                or any(a[0] >= b[0] for a, b in zip(table, table[1:]))
                or any(min(r[3:]) < 0 for r in table)
                or any(min(r[3:]) <= 0 for r in table[1:-1])):
            raise ValueError("Order sections from -1 to 1, bottom to top. Interior radii must be positive")
        self._rows = table
        self._heights = [row[0] for row in table]
        slopes = [tuple((y-x)/(b[0]-a[0]) for x, y in zip(a[1:], b[1:]))
                  for a, b in zip(table, table[1:])]
        # A piecewise monotone cubic preserves narrow wrists, jaw corners and contact planes.
        mid = [tuple(2*x*y/(x+y) if x*y > 0 else 0. for x, y in zip(a, b))
               for a, b in zip(slopes, slopes[1:])]
        self._tangents = [slopes[0], *mid, slopes[-1]]
        if rear_ratio <= 0 or base >= center:
            raise ValueError("RearDepthRatio must be positive and SkullBase must lie below CranialCenter")
        self.rear_ratio, self.base, self.center = rear_ratio, base, center
        self._kernel = (native.Loft(self._heights, [r[1:] for r in table], self._tangents, rear_ratio, base, center)
                        if native is not None else None)
        _, x, z, rx, rz = zip(*table)
        self.half = (max(map(abs, x))+max(rx), 1., max(map(abs, z))+max(rz)*max(1., rear_ratio))

    # Only vectorized visibility and reference calculations need dense tables.
    @cached_property
    def levels(self):
        import numpy as np
        return np.asarray(self._heights)

    @cached_property
    def values(self):
        import numpy as np
        return np.asarray(self._rows)[:, 1:]

    @cached_property
    def slopes(self):
        import numpy as np
        return np.asarray(self._tangents)

    @cached_property
    def _polynomials(self):
        """Precompute the Hermite coefficients for batched visibility rays."""
        import numpy as np
        spans = np.diff(self.levels)
        a, b = self.values[:-1], self.values[1:]
        m, n = self.slopes[:-1]*spans[:, None], self.slopes[1:]*spans[:, None]
        return spans, np.ascontiguousarray(np.stack((a, m, 3*(b-a)-2*m-n, 2*(a-b)+m+n)).transpose(2, 0, 1))

    def rear_depth(self, y, rz):
        """Change only the posterior half. Blend to the unmodified jaw at the skull base."""
        if self.rear_ratio == 1.:
            return rz
        if type(y) in (float, int):
            t = min(1., max(0., (y-self.base)/(self.center-self.base)))
            return rz*(1.+(self.rear_ratio-1.)*t*t*(3.-2.*t))
        import numpy as np
        t = np.clip((y-self.base)/(self.center-self.base), 0., 1.)
        return rz*(1.+(self.rear_ratio-1.)*t*t*(3.-2.*t))

    def at(self, y):
        if self._kernel is not None and type(y) in (float, int):
            return self._kernel.section(y)
        import numpy as np
        y = np.asarray(y)
        idx = np.clip(np.searchsorted(self.levels, y)-1, 0, len(self.levels)-2)
        spans, table = self._polynomials
        s = (y-self.levels[idx])/spans[idx]
        if y.size < 96:
            a, b, c, d = table[:, :, idx].swapaxes(0, 1)
            return np.moveaxis(a+s*(b+s*(c+s*d)), 0, -1)
        result = np.empty((4, *y.shape), dtype=np.float64)
        for out, (a, b, c, d) in zip(result, table):
            out[:] = d[idx]
            for column in (c, b, a):
                out *= s
                out += column[idx]
        return np.moveaxis(result, 0, -1)

    def surface(self, angle, y, radii):
        if type(y) not in (float, int):
            # Sampled paths retain the NumPy scalar in the Y coordinate.
            # This also preserves the rounding of subsequent frame transforms.
            import numpy as np
            x0, z0, rx, rz = self.at(y)
            a, b, c = radii
            co = np.cos(angle)
            if co < 0:
                rz = self.rear_depth(y, rz)
            return float((x0+rx*np.sin(angle))*a), b*y, float((z0+rz*co)*c)
        if self._kernel is not None:
            return self._kernel.surface(angle, y, radii)
        i = min(len(self._rows)-2, max(0, bisect_left(self._heights, y)-1))
        low, high = self._rows[i], self._rows[i+1]
        size = high[0]-low[0]
        s = (y-low[0])/size
        def interpolate(j):
            a, b = low[j+1], high[j+1]
            m, n = self._tangents[i][j]*size, self._tangents[i+1][j]*size
            return a+s*(m+s*(3*(b-a)-2*m-n+s*(2*(a-b)+m+n)))
        x0, z0, rx, rz = map(interpolate, range(4))
        a, b, c = radii
        co = cos(angle)
        if co < 0 and self.rear_ratio != 1.:
            t = min(1., max(0., (y-self.base)/(self.center-self.base)))
            rz *= 1.+(self.rear_ratio-1.)*t*t*(3.-2.*t)
        return (float((x0+rx*sin(angle))*a), b*y, float((z0+rz*co)*c))

    def sections(self, levels):
        """Both half-ellipse depths, so silhouette and occlusion use the same loft."""
        import numpy as np
        x,z,rx,rz = self.at(levels).T
        return np.column_stack((x,z,rx,rz,self.rear_depth(levels,rz)))


def lowest_contact(head, camera, jaw=None):
    """Maximize screen Y over the full posed loft, including the two caps."""
    profile = head.profile
    kernel = native.Project(camera, 1, 1) if native is not None else None
    if kernel is not None:
        heights = array('d', sorted(set(profile._heights).union(i/64 for i in range(-64, 65))))
        angles = array('d', (i*(pi/64) - pi for i in range(128)))
        hit = kernel.lowest(head, jaw, heights, angles)
        if hit is None:
            return None
        dy, da = 1./64, pi/64
        grid = [i/8 for i in range(-8, 9)]
        for _ in range(6):
            h, t, _ = hit
            heights = array('d', (min(1., max(-1., h+dy*v)) for v in grid))
            angles = array('d', (t+da*v for v in grid))
            hit = kernel.lowest(head, jaw, heights, angles)
            dy, da = dy/4, da/4
        return hit[2]
    import numpy as np
    matrix = np.diag(head.radii) @ np.asarray(head.frame.rows).T
    def best(heights, angles):
        x,z,rx,rz,back = profile.sections(heights).T
        si,co = np.sin(angles),np.cos(angles)
        depth = np.where(co>=0.,rz[:,None],back[:,None])
        points = np.stack((x[:,None]+rx[:,None]*si, np.broadcast_to(heights[:,None],depth.shape),
                           z[:,None]+depth*co),axis=-1) @ matrix + head.frame.origin
        if jaw:
            below = ((points-jaw.pivot) @ jaw.normal)<0.
            points[below] = (points[below]-jaw.pivot) @ jaw.rotation.T+jaw.pivot
        xy,valid = camera.project_many(points)
        if not valid.any():
            return None
        i,j = np.unravel_index(np.where(valid,xy[...,1],-np.inf).argmax(),valid.shape)
        return heights[i], angles[j], tuple(map(float,points[i,j]))

    hit = best(np.unique(np.r_[np.linspace(-1.,1.,129),profile.levels]),
               np.linspace(-np.pi,np.pi,128,endpoint=False))
    if hit is None:
        return None
    dy,da = 1./64,np.pi/64
    grid = np.linspace(-1.,1.,17)
    for _ in range(6):
        h,t,_ = hit
        hit = best(np.clip(h+dy*grid,-1.,1.),t+da*grid)
        dy,da = dy/4,da/4
    return hit[2]


def occluded(form, starts, ends, plane=None):
    """Batched ray test. Broad phase uses a local box, then tests just the intersecting rays."""
    import numpy as np
    if native is not None:
        return native.occluded(form, np.asarray(starts, dtype=float), np.asarray(ends, dtype=float), plane)
    axes = np.asarray(form.frame.rows).T / np.asarray(form.radii)[:, None]
    # A row point multiplied by R converts a world-space vector to local coordinates.
    origin = np.asarray(form.frame.origin)
    o = (starts-origin) @ axes.T
    d = (ends-starts) @ axes.T
    size = form.profile.half if form.surface == "loft" else (1, 1, 1)
    full = np.zeros(len(o), dtype=bool)
    safe = np.where(np.abs(d)<EPS, EPS, d)
    low, high = (-np.asarray(size)-o)/safe, (np.asarray(size)-o)/safe
    lo = np.maximum(0., np.minimum(low, high).max(axis=1))
    hi = np.minimum(1.-1e-7, np.maximum(low, high).min(axis=1))
    if plane is not None:
        # Retain the positive half-space of a plane in the neutral pose.
        origin, normal = plane
        value = (starts-origin) @ normal
        slope = (ends-starts) @ normal
        crossing = np.divide(-value, slope, out=np.zeros_like(value), where=np.abs(slope)>EPS)
        lo = np.where(slope>EPS, np.maximum(lo,crossing),lo)
        hi = np.where(slope<-EPS, np.minimum(hi,crossing),hi)
        hi = np.where((np.abs(slope)<=EPS) & (value<0.), -1., hi)
    hit = lo < hi
    if form.surface == "box" or not hit.any():
        return hit
    s, v, t0, t1 = o[hit], d[hit], lo[hit], hi[hit]
    if form.surface in ("ellipsoid", "cylinder"):
        if form.surface == "cylinder":
            s, v = s[:, (0, 2)], v[:, (0, 2)]
        t = np.clip(-np.sum(s*v, axis=1)/np.maximum(EPS, np.sum(v*v, axis=1)), t0, t1)
        full[hit] = np.sum((s + v*t[:, None])**2, axis=1) < 1-1e-8
    else:
        # The 33 equidistant samples include both clipped endpoints. Store
        # each component contiguously and reuse it for the distance test.
        indices = np.flatnonzero(hit)
        fractions = np.arange(33, dtype=float) / 32.
        for batch in range(0, len(s), 512):
            sl = slice(batch, batch+512)
            t = t0[sl, None] + (t1[sl]-t0[sl])[:, None]*fractions
            y = s[sl, 1, None] + v[sl, 1, None]*t
            cx, cz, rx, rz = np.moveaxis(form.profile.at(np.clip(y, -1., 1.)), -1, 0)
            z = s[sl, 2, None] + v[sl, 2, None]*t
            if form.profile.rear_ratio != 1.:
                rz = np.where(z < cz, form.profile.rear_depth(y, rz), rz)
            x = s[sl, 0, None] + v[sl, 0, None]*t
            x -= cx
            z -= cz
            x /= np.maximum(EPS, rx)
            z /= np.maximum(EPS, rz)
            x *= x
            z *= z
            x += z
            full[indices[sl]] = np.any(x < 1-1e-6, axis=1)
    return full


class Jaw:
    """Split the neutral loft at the two jaw pivots and the mouth seam."""
    @classmethod
    def from_tree(cls, tree, *, compact=False):
        joint = tree.joints.get("Jaw")
        if not joint or not joint["rotation"][0]:
            return None
        return cls(tree, joint, compact=compact)

    def __init__(self, tree, joint, *, compact=False):
        rows = tree.forms["Head"].frame.rows
        axis = rotate(rows, (1.,0.,0.))
        lip = tree.anchors["LipCenter"]["world"]
        normal = unit(cross(sub(lip,joint["pivot"]), axis))
        # Validation and on-screen previews can avoid the numerical stack.
        # Exports retain the historical BLAS operation order, including the
        # sign of zero at clipping boundaries in the persisted projection hash.
        self.compact = compact and native is not None
        if self.compact:
            self.pivot = tuple(joint["pivot"])
            self.normal = normal
            self.rotation = compose(compose(rows, rotation(joint["rotation"])), tuple(zip(*rows)))
            return
        import numpy as np
        self.pivot = np.asarray(joint["pivot"])
        self.normal = np.asarray(normal)
        matrix = np.asarray(rows)
        self.rotation = matrix @ np.asarray(rotation(joint["rotation"])) @ matrix.T

    def occluded(self, form, starts, ends):
        import numpy as np
        above = occluded(form,starts,ends,(self.pivot,self.normal))
        # Row vectors multiplied by the forward matrix undo the jaw motion.
        def neutral(points):
            return (points-self.pivot) @ self.rotation + self.pivot
        below = occluded(form,neutral(starts),neutral(ends),(self.pivot,-np.asarray(self.normal)))
        return above | below

    def move(self, point):
        if self.compact:
            return add(self.pivot, rotate(self.rotation, sub(point, self.pivot)))
        import numpy as np
        return tuple(map(float,self.pivot+self.rotation @ (np.asarray(point)-self.pivot)))

    def split(self, points):
        if self.compact:
            signed = [dot(sub(point, self.pivot), self.normal) for point in points]
        else:
            import numpy as np
            signed = (np.asarray(points)-self.pivot) @ self.normal
        def place(p, lower):
            if not lower:
                return p
            return self.move(p)
        group = [place(points[0],signed[0]<0)]
        for a,b,x,y in zip(points,points[1:],signed,signed[1:]):
            if (x<0) != (y<0):
                cut = mix(a,b,float(x/(x-y)))
                yield group+[place(cut,x<0)]
                group = [place(cut,y<0)]
            group.append(place(b,y<0))
        if len(group)>1:
            yield group
