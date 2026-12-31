# Reuse the local frames for all rays of a scene. Slab rejection happens in
# solid coordinates so no temporary 3D array or projected bounding box is needed.
@cython.final
cdef class Body:
    cdef Vec origin, size, radii, pivot, normal, inverted
    cdef Vec axes[3]
    cdef Vec world[3]
    cdef Vec undo[3]
    cdef bint head, posed
    cdef int kind
    cdef Loft profile

    def __cinit__(self, form, bint head, jaw):
        cdef int i
        cdef double r
        cdef Vec a
        self.origin, self.radii = vec(form.frame.origin),vec(form.radii)
        self.head, self.posed = head, head and jaw is not None
        self.kind = {"box":0, "cylinder":1, "ellipsoid":2, "loft":3}[form.surface]
        self.size = Vec(1.,1.,1.)
        if self.kind == 3:
            self.profile = form.profile._kernel
            if self.profile is None or self.profile.segments.empty():
                raise ValueError("Missing loft profile")
            self.size = vec(form.profile.half)
        rows = form.frame.rows
        for i in range(3):
            r = form.radii[i]
            self.axes[i] = Vec(rows[0][i]/r,rows[1][i]/r,rows[2][i]/r)
            self.world[i] = vec(rows[i])
        if self.posed:
            self.pivot, self.normal = vec(jaw.pivot), vec(jaw.normal)
            self.inverted = times(self.normal,-1.)
            for i in range(3):
                self.undo[i] = Vec(jaw.rotation[0][i],jaw.rotation[1][i],jaw.rotation[2][i])

    cdef inline bint blocks(self, Vec start, Vec end) noexcept nogil:
        cdef Vec a,b
        if intersects(start,end,self.origin,self.axes,self.size,self.kind,self.profile,
                      self.posed,self.pivot,self.normal):
            return True
        if not self.posed:
            return False
        a = along(self.pivot, transform(self.undo,minus(start,self.pivot)),1.)
        b = along(self.pivot, transform(self.undo,minus(end,self.pivot)),1.)
        return intersects(a,b,self.origin,self.axes,self.size,self.kind,self.profile,
                          True,self.pivot,self.inverted)

    @cython.cdivision(True)
    cdef inline Vec skin(self, Vec end) noexcept nogil:
        cdef Vec p = minus(end,self.origin), q
        cdef double vals[4]
        cdef double x, y, z, u
        x = (self.world[0].x*p.x+self.world[1].x*p.y+self.world[2].x*p.z)/self.radii.x
        y = (self.world[0].y*p.x+self.world[1].y*p.y+self.world[2].y*p.z)/self.radii.y
        z = (self.world[0].z*p.x+self.world[1].z*p.y+self.world[2].z*p.z)/self.radii.z
        if fabs(y)<1.:
            self.profile.at(y,vals)
            if fabs(x-vals[0]) < vals[2]:
                u = (x-vals[0])/max(EPS,vals[2])
                z = max(z,vals[1]+vals[3]*sqrt(max(0.,1.-u*u)))
        q = Vec(x*self.radii.x,y*self.radii.y,z*self.radii.z)
        return along(self.origin,transform(self.world,q),1.)

    @cython.cdivision(True)
    cdef inline bint bridge(self, Vec start, Vec end) noexcept nogil:
        cdef Vec a = transform(self.axes,minus(start,self.origin))
        cdef Vec b = transform(self.axes,minus(end,self.origin)), p
        cdef double dx = b.x-a.x, t, x, z
        cdef double v[4]
        if fabs(dx) <= EPS:
            return False
        t = -a.x/dx
        if t <= EPS or t >= 1.-EPS:
            return False
        p = along(a,minus(b,a),t)
        if fabs(p.y)>=1.:
            return False
        self.profile.at(p.y,v)
        if p.z < v[1]:
            v[3] = self.profile.rear(p.y,v[3])
        x, z = v[0]/max(v[2],EPS), (p.z-v[1])/max(v[3],EPS)
        if x*x+z*z >= 1.-EPS:
            return False
        return not self.posed or inner(minus(along(start,minus(end,start),t),self.pivot),self.normal)>=0.


@cython.final
cdef class Sight:
    cdef list bodies
    cdef Project camera

    def __cinit__(self, cam, forms, jaw):
        self.camera = Project(cam,1,1)
        self.bodies = [Body(form,name=="Head",jaw) for name,form in forms.items()]

    @cython.cdivision(True)
    cdef inline Vec ray(self, Vec end) noexcept nogil:
        cdef Vec delta = minus(end,self.camera.eye)
        cdef double z = inner(delta,self.camera.axes[2])
        if self.camera.perspective:
            return along(self.camera.eye,delta,self.camera.near/max(z,self.camera.near))
        return along(end,self.camera.axes[2],-(z-self.camera.near))

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def mask(self, const double[:,:] ends, bint eyes=False, bint ignore_head=False):
        cdef Py_ssize_t i, n = ends.shape[0]
        cdef vector[Vec] starts
        cdef Vec start,end,surface
        cdef Body body
        cdef bint skin
        if ends.shape[1] != 3:
            raise ValueError("Expected N by 3 samples")
        import numpy as np
        result = np.zeros(n,dtype=np.uint8)
        cdef unsigned char[:] hits = result
        starts.resize(n)
        for i in range(n):
            starts[i] = self.ray(Vec(ends[i,0],ends[i,1],ends[i,2]))
        for body in self.bodies:
            if ignore_head and body.head:
                continue
            skin = body.head and eyes and body.profile is not None
            with nogil:
                for i in range(n):
                    if hits[i]:
                        continue
                    start = starts[i]
                    end = Vec(ends[i,0],ends[i,1],ends[i,2])
                    if skin:
                        surface = body.skin(end)
                        hits[i] = body.blocks(self.ray(surface),surface) or body.bridge(start,end)
                    else:
                        hits[i] = body.blocks(start,end)
        return result.view(np.bool_)
