# Camera-dependent eye guides for the live cache. The installed eye frame,
# anatomical controls and attachment solve are constant through an orbit.
from libc.math cimport asin, tanh

cdef inline Vec times(Vec v, double k) noexcept nogil:
    return Vec(v.x*k,v.y*k,v.z*k)


cdef inline Vec normalized(Vec v) except *:
    cdef double n = sqrt(inner(v,v))
    if n <= EPS:
        raise ValueError("The axis has zero length or the camera up vector is parallel to the viewing direction")
    return times(v, 1./n)


cdef inline Vec arcpoint(Vec a, Vec b, double t) noexcept nogil:
    return along(times(a,cos(t)), b, sin(t))


def circle(center, double radius, horizontal, vertical, angles):
    """Sample a circular guide directly into triples accepted by Project.lines."""
    cdef Vec c = vec(center), u = vec(horizontal), v = vec(vertical), p
    cdef double angle
    cdef double[:, ::1] result = triples(len(angles))
    cdef Py_ssize_t i = 0
    for angle in angles:
        p = along(c, arcpoint(u, v, angle), radius)
        result[i, 0], result[i, 1], result[i, 2] = p.x, p.y, p.z
        i += 1
    return result


def iris_boundary(eye, angles):
    cdef Vec c = vec(eye["center"]), axis = vec(eye["axis"]), p
    cdef Vec right = vec(eye["right"]), up = vec(eye["up"])
    cdef double radius = eye["radius"], cap = eye["iris_radius"]
    cdef double angle, u, v, z
    cdef double[:, ::1] result = triples(len(angles))
    cdef Py_ssize_t i = 0
    for angle in angles:
        u, v = cap*cos(angle), cap*sin(angle)
        z = sqrt(max(0., radius*radius - (u*u + v*v)))
        p = along(along(along(c,axis,z),right,u),up,v)
        result[i, 0], result[i, 1], result[i, 2] = p.x, p.y, p.z
        i += 1
    return result


@cython.cdivision(True)
def lid_boundary(lid, double angle, int steps):
    cdef Vec c = vec(lid.center), start = vec(lid.inner), end = vec(lid.outer)
    cdef Vec ray = vec(lid.ray(angle)), outer = vec(lid.outer_ray), a, b, p
    cdef double radius = lid.radius, mag
    cdef Vec apex = along(c, ray, radius)
    cdef int i
    if not 0 < steps <= 65536:
        raise ValueError("Invalid eyelid sample count")
    cdef double[:, ::1] result = triples(2*steps+1)
    a, b = minus(apex, start), minus(outer, ray)
    a, b = Vec(a.x/steps, a.y/steps, a.z/steps), Vec(b.x/steps, b.y/steps, b.z/steps)
    for i in range(steps):
        p = along(start, a, i)
        result[i, 0], result[i, 1], result[i, 2] = p.x, p.y, p.z
    result[steps, 0], result[steps, 1], result[steps, 2] = apex.x, apex.y, apex.z
    for i in range(1, steps):
        p = along(ray, b, i)
        mag = sqrt(inner(p, p))
        if mag <= EPS:
            raise ValueError("Invalid eyelid control points")
        result[steps+i, 0] = c.x + radius*p.x/mag
        result[steps+i, 1] = c.y + radius*p.y/mag
        result[steps+i, 2] = c.z + radius*p.z/mag
    result[2*steps, 0], result[2*steps, 1], result[2*steps, 2] = end.x, end.y, end.z
    return result


@cython.boundscheck(False)
@cython.wraparound(False)
cdef inline void store(double[:,::1] out, Py_ssize_t i, Vec v) noexcept nogil:
    out[i,0], out[i,1], out[i,2] = v.x, v.y, v.z


@cython.final
cdef class EyeMotion:
    cdef Vec center, across, up, front, innerCorner, outer, outerRay, crease
    cdef double radius, cap, openness, closed
    cdef double gain[2]
    cdef double angle[2]
    cdef Py_ssize_t ring, iris, axis, meridian, equator, count, n, m
    cdef Py_ssize_t trace[2]
    cdef Py_ssize_t chord[2]
    cdef Py_ssize_t arc[2]
    cdef Py_ssize_t marks[10]
    cdef bint dynamic

    def __cinit__(self, side, sphere, opening, angles, controls, folds, strokes, marks, n, m):
        cdef int k
        self.n, self.m = n, m
        self.dynamic = opening is not None
        self.center, self.radius = vec(sphere["center"]), sphere["radius"]

        def offset(name, length):
            start, end = strokes.get(side + name, (-1, -1))
            if 0 <= start < end <= self.n and end-start == length:
                return start
            return -1

        self.ring = offset("EyeballRing",65)
        if not self.dynamic:
            return
        self.cap = sphere["iris_radius"]
        self.up, self.across, self.front = vec(opening.up), vec(opening.across), vec(opening.front)
        self.innerCorner, self.outer, self.outerRay = vec(opening.inner), vec(opening.outer), vec(opening.outer_ray)
        self.openness = opening.openness
        self.crease = vec(folds)
        self.closed = angles[2]
        self.iris, self.axis = offset("IrisRing",97), offset("VisualAxis",2)
        self.equator = offset("EyeballEquator",129)
        self.meridian = -1
        for k in range(129,132):
            pos = offset("EyeMeridian",k)
            if pos >= 0:
                self.meridian, self.count = pos, k
        for k in range(2):
            self.angle[k], self.gain[k] = angles[k], controls[k+1]
            key = ("UpperLid","LowerLid")[k] if self.openness else "ClosedEye"
            self.trace[k] = offset(key+"HeightArc",25)
            self.chord[k] = offset(key+"InnerLine",2)
            self.arc[k] = offset(key+"OuterArc",33)
        for k, name in enumerate(("EyeballCenter","IrisCenter","IrisLeft","IrisRight","IrisTop","IrisBottom",
                                  "UpperLidPeak","LowerLidLow","ClosedPoint","LidCrease")):
            pos = marks.get(side+name,-1)
            self.marks[k] = pos if 0 <= pos < self.m else -1

    @cython.boundscheck(False)
    @cython.wraparound(False)
    @cython.cdivision(True)
    def update(self, Project camera, double[:,::1] lines, double[:,::1] points):
        cdef Vec aim, h, v, right, vertical, ray, apex, q, pole, pupil
        cdef Vec pins[10]
        cdef int i, k, j, size
        cdef double pitch, travel, base, limit, shift, t, a, offset
        cdef double levels[2]
        cdef double meridian[131]
        if camera is None or lines.shape[0] != self.n or lines.shape[1] != 3 or points.shape[0] != self.m or points.shape[1] != 3:
            raise ValueError("Unexpected eye geometry buffers")
        aim = normalized(minus(camera.eye,self.center)) if camera.perspective else times(camera.axes[2],-1)
        if self.ring >= 0:
            h = normalized(cross(camera.axes[1],aim))
            v = normalized(cross(aim,h))
            for i in range(65):
                store(lines,self.ring+i,along(self.center,arcpoint(h,v,i*0.09817477042468103),self.radius))
        if not self.dynamic:
            return
        right = cross(self.up,aim)
        if inner(right,right) < 1e-10:
            right = cross(self.front,aim)
        right = normalized(right)
        vertical = normalized(cross(aim,right))
        pole = along(self.center,aim,self.radius)
        pupil = along(self.center,aim,sqrt(max(0.,self.radius*self.radius-self.cap*self.cap)))
        if self.axis >= 0:
            store(lines,self.axis,self.center)
            store(lines,self.axis+1,pole)
        if self.iris >= 0:
            for i in range(97):
                store(lines,self.iris+i,along(pupil,arcpoint(right,vertical,i*0.06544984694978735),self.cap))
        pins[0],pins[1] = self.center,pole
        pins[2],pins[3] = along(pupil,right,-self.cap),along(pupil,right,self.cap)
        pins[4],pins[5] = along(pupil,vertical,self.cap),along(pupil,vertical,-self.cap)
        pins[8] = along(self.center,arcpoint(self.front,self.up,self.closed),self.radius)
        pitch = asin(clamp_unit(inner(aim,self.up)))
        for k in range(2):
            a = self.angle[k]
            travel = fabs(a-self.closed)
            base = self.closed+self.openness*(a-self.closed)
            limit = min(travel,1.5707963267948966-fabs(a)) if pitch*(a-self.closed) > 0. else travel
            shift = self.openness*limit*tanh(self.gain[k]*pitch/limit)
            t = base+shift
            levels[k] = nearbyint(t*1e14)/1e14
            if k == 0:
                pins[9] = along(self.crease,self.up,self.radius*(sin(t)-sin(base)))
            ray = arcpoint(self.front,self.up,t)
            pins[k+6] = apex = along(self.center,ray,self.radius)
            if not self.openness and k == 1:
                continue
            if self.trace[k] >= 0:
                for i in range(25):
                    q = arcpoint(ray,self.across,(i-12)*0.02763437982324355)
                    store(lines,self.trace[k]+i,along(self.center,q,self.radius))
            if self.chord[k] >= 0:
                store(lines,self.chord[k],self.innerCorner)
                store(lines,self.chord[k]+1,apex)
            if self.arc[k] >= 0:
                store(lines,self.arc[k],apex)
                for i in range(1,32):
                    q = normalized(blend3(ray,self.outerRay,i/32.))
                    store(lines,self.arc[k]+i,along(self.center,q,self.radius))
                store(lines,self.arc[k]+32,self.outer)
        if self.equator >= 0:
            for i in range(129):
                a = nearbyint(((i-64)*0.04908738521234052)*1e14)/1e14
                q = arcpoint(self.front,self.across,a)
                store(lines,self.equator+i,along(self.center,q,self.radius))
        if self.meridian >= 0:
            for i in range(129):
                meridian[i] = nearbyint(((i-64)*0.04908738521234052)*1e14)/1e14
            size = 129
            for k in range(2):
                i = 0
                while i < size and meridian[i] < levels[k]:
                    i += 1
                if i < size and meridian[i] == levels[k]:
                    continue
                for j in range(size,i,-1):
                    meridian[j] = meridian[j-1]
                meridian[i] = levels[k]
                size += 1
            if size == self.count:
                for i in range(size):
                    q = arcpoint(self.front,self.up,meridian[i])
                    store(lines,self.meridian+i,along(self.center,q,self.radius))
        for i in range(10):
            if self.marks[i] >= 0:
                store(points,self.marks[i],pins[i])


cdef inline double clamp_unit(double v) noexcept nogil:
    return max(-1.,min(1.,v))
