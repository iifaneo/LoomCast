# A per-camera projector. Keep clipping, mandatory intersections, simplification
# and quantization together so a vertex is only boxed if it reaches the output.
cdef struct XY:
    double x, y


cdef struct Range:
    size_t start, stop


@cython.cdivision(True)
cdef inline bint interval(double a, double b, double low, double high,
                          double* lo, double* hi) noexcept nogil:
    cdef double d = b - a, t, u
    if fabs(d) < EPS:
        return low <= a <= high
    t = (low-a)/d
    u = (high-a)/d
    lo[0] = max(lo[0], min(t, u))
    hi[0] = min(hi[0], max(t, u))
    return lo[0] < hi[0]


cdef inline Vec blend3(Vec a, Vec b, double t) noexcept nogil:
    return Vec(a.x*(1.-t)+b.x*t, a.y*(1.-t)+b.y*t, a.z*(1.-t)+b.z*t)


cdef inline XY blend2(XY a, XY b, double t) noexcept nogil:
    return XY(a.x*(1.-t)+b.x*t, a.y*(1.-t)+b.y*t)


cdef inline double distance2(XY a, XY b) noexcept nogil:
    return (a.x-b.x)*(a.x-b.x) + (a.y-b.y)*(a.y-b.y)


cdef inline double quantize(double value) except *:
    # Match CPython's decimal tie handling and signed zero. For halfway
    # products the binary operand can be on either side of the decimal tie.
    cdef double t = value * 10000., n = nearbyint(t)
    if fabs(t-n) == .5 or fabs(t) >= 4503599627370496.:
        return round(value, 4)
    return n / 10000.


@cython.cdivision(True)
cdef void reduce_path(vector[XY]& points, vector[XY]& preserve, vector[unsigned char]& keep):
    cdef size_t i, j, k, q, cut, last = 0, n = points.size()
    cdef vector[Range] stack
    cdef double dx, dy, x, y, total, best, err, t
    cdef XY a
    cdef Range item
    keep.assign(n, 0)
    keep[0] = keep[n-1] = 1
    for i in range(1, n-1):
        for q in range(preserve.size()):
            if distance2(points[i], preserve[q]) < 1.e-14:
                keep[i] = 1
                stack.push_back(Range(last, i))
                last = i
                break
    stack.push_back(Range(last, n-1))
    while not stack.empty():
        item = stack.back()
        stack.pop_back()
        i, j = item.start, item.stop
        if j-i < 2:
            continue
        a = points[i]
        dx, dy = points[j].x - a.x, points[j].y - a.y
        total = max(EPS, dx*dx + dy*dy)
        cut, best = 0, 1.
        for k in range(i+1, j):
            x, y = points[k].x-a.x, points[k].y-a.y
            t = min(1., max(0., (x*dx+y*dy)/total))
            err = ((x-t*dx)*(x-t*dx) + (y-t*dy)*(y-t*dy))/(.38*.38)
            if err > best:
                cut, best = k, err
        if cut:
            keep[cut] = 1
            stack.push_back(Range(i, cut))
            stack.push_back(Range(cut, j))


cdef void finish_line(list groups, vector[XY]& points, vector[XY]& through, int mode):
    cdef size_t i, n = points.size()
    cdef vector[unsigned char] keep
    cdef double x, y, first_x = 0., first_y = 0.
    cdef bint distinct = False
    cdef list result
    if n >= 2:
        result = []
        if mode == 0:
            reduce_path(points, through, keep)
        for i in range(n):
            if mode == 0 and not keep[i]:
                continue
            x, y = points[i].x, points[i].y
            if mode != 2:
                x, y = quantize(x), quantize(y)
                if i == 0:
                    first_x, first_y = nearbyint(x), nearbyint(y)
                elif first_x != nearbyint(x) or first_y != nearbyint(y):
                    distinct = True
            result.append([x, y])
        if distinct or mode == 2:
            groups.append(result)
    points.clear()


@cython.final
cdef class Project:
    cdef Vec axes[3]
    cdef Vec eye
    cdef object reference
    cdef double near, far, right, bottom, cx, cy, f
    cdef bint perspective, fisheye

    def __cinit__(self, cam, double w, double h):
        self.reference = cam
        self.axes[0], self.axes[1], self.axes[2] = vec(cam.axes[0]), vec(cam.axes[1]), vec(cam.axes[2])
        self.eye = vec(cam.eye)
        self.near, self.far, self.f = cam.near, cam.far, cam.f
        self.right, self.bottom = w - 1., h - 1.
        self.cx, self.cy = cam.center
        self.perspective, self.fisheye = cam.perspective, cam.fisheye

    @cython.cdivision(True)
    cdef inline XY screen(self, Vec p) noexcept nogil:
        cdef double r, k = self.f
        if self.perspective:
            k /= p.z
        if self.fisheye:
            r = hypot(p.x, p.y)
            if r > EPS:
                k = self.f * atan2(r, p.z) / r
        return XY(self.cx + p.x*k, self.cy - p.y*k)

    cdef inline Vec camera(self, Vec p) noexcept nogil:
        return transform(self.axes, minus(p, self.eye))

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def lowest(self, head, jaw, const double[:] heights, const double[:] angles):
        """Scan the same height/angle grid without materializing a mesh or projection array."""
        cdef Loft profile = head.profile._kernel
        cdef Vec axes[3]
        cdef Vec rotation[3]
        cdef Vec origin = vec(head.frame.origin), radii = vec(head.radii)
        cdef Vec pivot = origin, normal = origin, p, local, best = origin, row
        cdef bint posed = jaw is not None, found = False
        cdef Py_ssize_t i, j, bi = 0, bj = 0
        cdef double y, back, screen_y, highest = 0.
        cdef double s[4]
        cdef vector[XY] circle
        if profile is None or profile.segments.empty():
            raise ValueError("Missing head profile")
        if posed:
            pivot, normal = vec(jaw.pivot), vec(jaw.normal)
        for i in range(3):
            row = vec(head.frame.rows[i])
            axes[i] = Vec(row.x*radii.x, row.y*radii.y, row.z*radii.z)
            rotation[i] = vec(jaw.rotation[i]) if posed else row
        for j in range(angles.shape[0]):
            circle.push_back(XY(sin(angles[j]), cos(angles[j])))
        with nogil:
            for i in range(heights.shape[0]):
                y = heights[i]
                profile.at(y, s)
                back = profile.rear(y, s[3])
                for j in range(angles.shape[0]):
                    local = Vec(s[0]+s[2]*circle[j].x, y,
                                s[1]+(s[3] if circle[j].y >= 0 else back)*circle[j].y)
                    p = along(origin, transform(axes, local), 1.)
                    if posed and inner(minus(p, pivot), normal) < 0:
                        p = along(pivot, transform(rotation, minus(p, pivot)), 1.)
                    local = self.camera(p)
                    if self.near <= local.z <= self.far:
                        screen_y = self.screen(local).y
                        if not found or screen_y > highest:
                            found = True
                            highest = screen_y
                            bi, bj, best = i, j, p
        if not found:
            return None
        return heights[bi], angles[bj], (best.x, best.y, best.z)

    cdef list clip(self, vector[Vec]& local, vector[XY]& through, int mode):
        cdef list groups = []
        cdef vector[XY] line
        cdef Vec p, q
        cdef XY a, b, start
        cdef size_t i
        cdef double lo, hi
        cdef bint hit
        for i in range(1, local.size()):
            p, q = local[i-1], local[i]
            lo, hi = 0., 1.
            hit = interval(p.z, q.z, self.near, self.far, &lo, &hi)
            if hit:
                a = self.screen(blend3(p, q, lo))
                b = self.screen(blend3(p, q, hi))
                lo, hi = 0., 1.
                hit = (interval(a.x, b.x, 0., self.right, &lo, &hi) and
                       interval(a.y, b.y, 0., self.bottom, &lo, &hi))
            if not hit:
                finish_line(groups, line, through, mode)
                continue
            start = blend2(a, b, lo)
            if not line.empty() and distance2(line.back(), start) > 1.e-8:
                finish_line(groups, line, through, mode)
            if line.empty():
                line.push_back(start)
            line.push_back(blend2(a, b, hi))
        finish_line(groups, line, through, mode)
        return groups

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def cached(self, const double[:, ::1] world, offsets, const unsigned char[:] hidden,
               bint visible_only, list output, bint packed=False):
        """Stream guide runs directly into the caller's result, retaining clip vertices."""
        cdef Py_ssize_t i, j, first, start, stop, last, n = world.shape[0]
        cdef bint occluded, inside, any_depth, split, flag
        cdef Vec p
        cdef XY xy
        cdef vector[XY] pivots
        cdef vector[Vec] local
        cdef dict meta, stroke
        cdef object points
        cdef double[:,::1] arr
        if world.shape[1] != 3 or (hidden is not None and hidden.shape[0] != n):
            raise ValueError("Invalid cache dimensions")
        for start, stop, meta in offsets:
            if not 0 <= start < stop <= n:
                raise ValueError("Invalid cache span")
            first = start
            while first < stop-1:
                occluded = hidden is not None and hidden[first] != 0
                last = stop
                if hidden is not None:
                    for j in range(first+1,stop):
                        if (hidden[j] != 0) != occluded:
                            last = j+1
                            break
                if occluded and visible_only:
                    first = last-1
                    continue
                local.clear()
                local.reserve(last-first)
                inside, any_depth = True, False
                if packed:
                    import numpy as np
                    points = np.empty((last-first, 2), dtype=float)
                    arr = points
                else:
                    points = []
                for i in range(first,last):
                    p = self.camera(Vec(world[i,0],world[i,1],world[i,2]))
                    local.push_back(p)
                    if not self.near <= p.z <= self.far:
                        inside = False
                        continue
                    any_depth = True
                    if inside:
                        xy = self.screen(p)
                        inside = 0. <= xy.x <= self.right and 0. <= xy.y <= self.bottom
                        if inside:
                            if packed:
                                arr[i-first,0] = xy.x
                                arr[i-first,1] = xy.y
                            else:
                                (<list>points).append([xy.x, xy.y])
                if inside:
                    stroke = meta.copy()
                    stroke["points"] = points
                    stroke["occluded"] = bool(occluded)
                    output.append(stroke)
                elif any_depth:
                    for group in self.clip(local,pivots,2):
                        stroke = meta.copy()
                        stroke["points"] = group
                        stroke["occluded"] = bool(occluded)
                        output.append(stroke)
                first = last-1

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def lines(self, world, through=(), int mode=0):
        """Mode 0 is simplified, 1 is rounded interactive IR, 2 is raw camera-cache IR."""
        cdef vector[Vec] local
        cdef vector[XY] projected, pivots
        cdef Vec p
        cdef XY xy
        cdef Py_ssize_t i, n = len(world)
        cdef const double[:, :] arr, planar
        cdef bint inside = True, any_depth = False, crosses_origin = False
        cdef list groups = []
        if n < 2:
            return groups
        for point in through:
            p = self.camera(vec(point))
            if self.near <= p.z <= self.far:
                pivots.push_back(self.screen(p))
        local.reserve(n)
        projected.reserve(n)
        # Symmetric arcs have multiple exactly tied RDP candidates. Preserve
        # the reference matrix multiplication's rounding for orthographic IR.
        if mode == 0 and not self.perspective and n == 4:
            # A split visibility run of exactly four points has two competing
            # interior vertices. The reference uses scalar dot products here.
            return None
        if mode == 0 and not self.perspective and n > 4:
            import numpy as np
            coords, valid = self.reference.project_many(world)
            if valid.all() and np.all(coords >= 0.) and np.all(coords <= (self.right, self.bottom)):
                planar = coords
                if planar.shape[0] != n or planar.shape[1] != 2:
                    raise ValueError("Expected N by 2 screen points")
                for i in range(n):
                    projected.push_back(XY(planar[i, 0], planar[i, 1]))
                finish_line(groups, projected, pivots, mode)
                return groups
        if isinstance(world, (list, tuple)):
            for point in world:
                local.push_back(self.camera(vec(point)))
        else:
            arr = world
            if arr.shape[0] != n or arr.shape[1] != 3:
                raise ValueError("Expected N by 3 points")
            for i in range(n):
                local.push_back(self.camera(Vec(arr[i,0], arr[i,1], arr[i,2])))
        if local.size() != <size_t>n:
            raise ValueError("Point count changed")
        for i in range(n):
            p = local[i]
            if not self.near <= p.z <= self.far:
                inside = False
                crosses_origin = True
                continue
            any_depth = True
            xy = self.screen(p)
            if not (0. <= xy.x <= self.right and 0. <= xy.y <= self.bottom):
                inside = False
                if xy.x < 0. or xy.y < 0.:
                    crosses_origin = True
            projected.push_back(xy)
        if inside:
            finish_line(groups, projected, pivots, mode)
            return groups
        if mode == 2 and not any_depth:
            return groups
        # A single ULP can flip the sign of zero at the left/top clip
        # boundaries, which matters for serialized projection fingerprints.
        if mode != 2 and (crosses_origin or not self.perspective):
            return None  # exact scalar clipping, including CPython's compensated dot products
        return self.clip(local, pivots, mode)


@cython.boundscheck(False)
@cython.wraparound(False)
def sample(points, int steps):
    cdef Py_ssize_t i, j, n = len(points), pos = 0
    cdef Vec a, b, delta
    cdef double t
    cdef bint zero = False
    if steps <= 0 or steps > 65536 or n < 1:
        raise ValueError("Invalid sample count")
    cdef double[:, ::1] result = triples((n-1)*steps+1)
    # numpy.linspace switches the order of division for the entire batch
    # when *any* component has zero step. That includes axis-aligned links.
    # Keep the order so even the sign of zero survives in clipped output.
    a = vec(points[0])
    for i in range(1, n):
        b = vec(points[i])
        delta = minus(b, a)
        if not (delta.x / steps and delta.y / steps and delta.z / steps):
            zero = True
            break
        a = b
    a = vec(points[0])
    for i in range(1, n):
        b = vec(points[i])
        delta = minus(b, a)
        if not zero:
            delta.x /= steps
            delta.y /= steps
            delta.z /= steps
        for j in range(steps):
            t = (<double>j / steps) if zero else <double>j
            result[pos,0] = a.x + delta.x*t
            result[pos,1] = a.y + delta.y*t
            result[pos,2] = a.z + delta.z*t
            pos += 1
        a = b
    result[pos,0], result[pos,1], result[pos,2] = a.x, a.y, a.z
    return result
