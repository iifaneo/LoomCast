# Cubic sections are immutable for the lifetime of a constructed form. Expand
# each interval once, keeping the same operation order as Profile.at.
cdef struct Segment:
    double start, height
    double a[4]
    double b[4]
    double c[4]
    double d[4]


@cython.final
cdef class Loft:
    cdef vector[Segment] segments
    cdef double rear_ratio, base, span

    def __cinit__(self, levels, data, slopes, double rear_ratio, double base, double center):
        cdef Segment s
        cdef Py_ssize_t i, k
        cdef double a, b, m, n
        if len(levels) < 2 or center <= base:
            raise ValueError("Invalid loft")
        self.base = base
        self.span = center - base
        self.rear_ratio = rear_ratio
        for i in range(len(levels)-1):
            s.start = levels[i]
            s.height = levels[i+1] - s.start
            if s.height <= 0:
                raise ValueError("Invalid section height")
            for k in range(4):
                a, b = data[i][k], data[i+1][k]
                m, n = slopes[i][k] * s.height, slopes[i+1][k] * s.height
                s.a[k] = a
                s.b[k] = m
                s.c[k] = 3*(b-a) - 2*m - n
                s.d[k] = 2*(a-b) + m + n
            self.segments.push_back(s)

    @cython.cdivision(True)
    cdef inline void at(self, double y, double* values) noexcept nogil:
        cdef size_t lo = 0, hi = self.segments.size(), mid
        cdef int k
        cdef double t
        cdef Segment* s
        while hi - lo > 1:
            mid = (hi + lo) // 2
            if y > self.segments[mid].start:
                lo = mid
            else:
                hi = mid
        s = &self.segments[lo]
        t = (y - s.start) / s.height
        for k in range(4):
            values[k] = s.a[k] + t*(s.b[k] + t*(s.c[k] + t*s.d[k]))

    @cython.cdivision(True)
    cdef inline double rear(self, double y, double rz) noexcept nogil:
        cdef double t = min(1., max(0., (y - self.base) / self.span))
        return rz * (1. + (self.rear_ratio-1.)*t*t*(3.-2.*t))

    def surface(self, double angle, double y, radii):
        cdef double v[4]
        cdef double co = cos(angle), a = radii[0], b = radii[1], c = radii[2]
        self.at(y, v)
        if co < 0:
            v[3] = self.rear(y, v[3])
        return (v[0]+v[2]*sin(angle))*a, b*y, (v[1]+v[3]*co)*c

    def front_ridge(self, const double[:, :] samples, radii, frame):
        """Project the unrelieved front meridian using the original array-scalar dot order."""
        cdef Py_ssize_t i, n = samples.shape[0]
        cdef double y, v[4]
        cdef Vec rows[3]
        cdef Vec origin = vec(frame.origin), size = vec(radii), point
        if n <= 0 or samples.shape[1] != 3:
            raise ValueError("Expected N by 3 ridge points")
        for i in range(3):
            rows[i] = vec(frame.rows[i])
        cdef double[:, ::1] out = triples(n)
        for i in range(n):
            if samples[i,0] != 0. or samples[i,2] != 0.:
                return None  # a custom meridian needs the full surface normal
            y = samples[i,1]
            if not -1. <= y <= 1.:
                raise ValueError("Loft section height must be in [-1, 1]")
            self.at(y, v)
            point = transform(rows, Vec(v[0]*size.x, size.y*y, (v[1]+v[3])*size.z))
            out[i,0] = origin.x + point.x
            out[i,1] = origin.y + point.y
            out[i,2] = origin.z + point.z
        return out

    def section(self, double y):
        cdef double v[4]
        self.at(y, v)
        return v[0], v[1], v[2], v[3]

    def posterior(self, double y):
        cdef double v[4]
        self.at(y, v)
        return v[1] - self.rear(y, v[3])


@cython.cdivision(True)
cdef inline bint slab(double s, double v, double radius, double* lo, double* hi) noexcept nogil:
    cdef double a, b
    if fabs(v) < EPS:
        v = EPS
    a, b = (-radius-s) / v, (radius-s) / v
    lo[0] = max(lo[0], min(a, b))
    hi[0] = min(hi[0], max(a, b))
    return lo[0] < hi[0]


@cython.cdivision(True)
cdef inline bint intersects(Vec start, Vec end, Vec origin, Vec* rows, Vec size,
                            int kind, Loft profile, bint clip, Vec pivot, Vec normal) noexcept nogil:
    cdef Vec delta = minus(end, start)
    cdef Vec o = transform(rows, minus(start, origin)), d = transform(rows, delta), p
    cdef double lo = 0., hi = 1.-1.e-7, value, slope, x, z, t
    cdef double v[4]
    cdef int i
    if not (slab(o.x, d.x, size.x, &lo, &hi) and slab(o.y, d.y, size.y, &lo, &hi)
            and slab(o.z, d.z, size.z, &lo, &hi)):
        return False
    if clip:
        value = inner(minus(start, pivot), normal)
        slope = inner(delta, normal)
        if slope > EPS:
            lo = max(lo, -value / slope)
        elif slope < -EPS:
            hi = min(hi, -value / slope)
        elif value < 0:
            return False
        if lo >= hi:
            return False
    if kind == 0:
        return True
    if kind != 3:
        if kind == 1:  # Cylinder, bounded in Y by the slab test.
            o.y = d.y = 0.
        t = min(hi, max(lo, -inner(o, d) / max(EPS, inner(d, d))))
        p = along(o, d, t)
        return inner(p, p) < 1.-1.e-8
    # Same 33 samples as the NumPy implementation. Stop at the first hit,
    # without forming an N × 33 × 3 temporary for mostly occluded rays.
    for i in range(33):
        p = along(o, d, lo + (hi-lo)*(i/32.))
        profile.at(min(1., max(-1., p.y)), v)
        if p.z < v[1] and profile.rear_ratio != 1.:
            v[3] = profile.rear(p.y, v[3])
        x = (p.x-v[0])/max(EPS, v[2])
        z = (p.z-v[1])/max(EPS, v[3])
        if x*x + z*z < 1.-1.e-6:
            return True
    return False


@cython.boundscheck(False)
@cython.wraparound(False)
def occluded(form, const double[:, :] starts, const double[:, :] ends, plane):
    cdef Py_ssize_t i, n = starts.shape[0]
    cdef Vec origin = vec(form.frame.origin)
    cdef Vec axes[3]
    cdef Vec size = Vec(1., 1., 1.), pivot = Vec(0., 0., 0.), normal = pivot
    cdef double scale
    cdef Loft profile = None
    cdef int kind = {"box": 0, "cylinder": 1, "ellipsoid": 2, "loft": 3}[form.surface]
    cdef bint clip = plane is not None
    if starts.shape[1] != 3 or ends.shape[0] != n or ends.shape[1] != 3:
        raise ValueError("Expected paired N by 3 rays")
    if kind == 3:
        profile = form.profile._kernel
        if profile is None or profile.segments.empty():
            raise ValueError("Missing loft profile")
        size = vec(form.profile.half)
    if clip:
        pivot, normal = vec(plane[0]), vec(plane[1])
    rows = form.frame.rows
    for i in range(3):
        scale = form.radii[i]
        axes[i] = Vec(rows[0][i]/scale, rows[1][i]/scale, rows[2][i]/scale)
    import numpy as np
    result = np.empty(n, dtype=np.uint8)
    cdef unsigned char[:] hits = result
    with nogil:
        for i in range(n):
            hits[i] = intersects(Vec(starts[i,0], starts[i,1], starts[i,2]),
                                 Vec(ends[i,0], ends[i,1], ends[i,2]),
                                 origin, axes, size, kind, profile, clip, pivot, normal)
    return result.view(np.bool_)


cdef struct Triangle:
    Vec a, ab, ac


@cython.cdivision(True)
cdef inline bint triangle_hit(Vec start, Vec ray, Triangle tri) noexcept nogil:
    cdef Vec p = cross(ray, tri.ac), offset, q
    cdef double det = inner(p, tri.ab), u, v, inv, t
    if fabs(det) <= 1.e-12:
        return False
    inv = 1./det
    offset = minus(start, tri.a)
    u = inner(offset, p) * inv
    if u < -EPS:
        return False
    q = cross(offset, tri.ab)
    v = inner(ray, q) * inv
    if v < -EPS or u+v > 1.+EPS:
        return False
    t = inner(q, tri.ac) * inv
    return t > EPS and t < 1.-1.e-5


@cython.boundscheck(False)
@cython.wraparound(False)
def triangle_hits(const double[:, :] starts, const double[:, :] ends, const double[:, :, :] faces):
    cdef Py_ssize_t i, j, n = starts.shape[0], count = faces.shape[0]
    cdef vector[Triangle] tris
    cdef Vec a, b, c, ray
    if (starts.shape[1] != 3 or ends.shape[0] != n or ends.shape[1] != 3 or
            faces.shape[1] != 3 or faces.shape[2] != 3):
        raise ValueError("Invalid ray or triangle shape")
    for j in range(count):
        a = Vec(faces[j,0,0], faces[j,0,1], faces[j,0,2])
        b = Vec(faces[j,1,0], faces[j,1,1], faces[j,1,2])
        c = Vec(faces[j,2,0], faces[j,2,1], faces[j,2,2])
        tris.push_back(Triangle(a, minus(b,a), minus(c,a)))
    import numpy as np
    result = np.zeros(n, dtype=np.uint8)
    cdef unsigned char[:] hits = result
    with nogil:
        for i in range(n):
            a = Vec(starts[i,0], starts[i,1], starts[i,2])
            ray = minus(Vec(ends[i,0], ends[i,1], ends[i,2]), a)
            for j in range(count):
                if triangle_hit(a, ray, tris[j]):
                    hits[i] = 1
                    break
    return result.view(np.bool_)
