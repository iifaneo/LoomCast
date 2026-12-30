# cython: language_level=3
"""Double precision CPU kernels shared by interactive and offline projections."""
import cython
from cython cimport view
from libc.math cimport fabs, sqrt, sin, cos, atan2, hypot, nearbyint, isfinite
from libcpp.vector cimport vector

cdef double EPS = 1e-9

cdef struct Vec:
    double x, y, z


cdef inline double[:, ::1] triples(Py_ssize_t count):
    return view.array(shape=(count, 3), itemsize=sizeof(double), format="d")

cdef inline Vec vec(object p) except *:
    return Vec(p[0], p[1], p[2])

cdef inline Vec minus(Vec a, Vec b) noexcept nogil:
    return Vec(a.x - b.x, a.y - b.y, a.z - b.z)

cdef inline Vec along(Vec a, Vec b, double t) noexcept nogil:
    return Vec(a.x + t * b.x, a.y + t * b.y, a.z + t * b.z)

cdef inline double inner(Vec a, Vec b) noexcept nogil:
    return a.x*b.x + a.y*b.y + a.z*b.z

cdef inline Vec cross(Vec a, Vec b) noexcept nogil:
    return Vec(a.y*b.z - a.z*b.y, a.z*b.x - a.x*b.z, a.x*b.y - a.y*b.x)

cdef inline Vec transform(Vec* rows, Vec p) noexcept nogil:
    return Vec(inner(rows[0], p), inner(rows[1], p), inner(rows[2], p))


include "solids.pxi"
include "projection.pxi"
include "eyes.pxi"
include "sight.pxi"
include "raster.pxi"
include "svg.pxi"
