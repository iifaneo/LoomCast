# Emit all coordinates for a polyline without allocating per-value strings.
# The public API accepts arbitrary floating-point values. Unusual magnitudes,
# non-finite values and halfway cases use Python's exact format rules.
from libcpp.string cimport string


@cython.cdivision(True)
cdef inline void svg_coordinate(string& out, double v) except *:
    cdef double scaled = fabs(v)*10000., rounded = nearbyint(scaled)
    cdef unsigned long long whole, frac
    cdef int i = 24, j, divisor
    cdef char buf[32]
    cdef bytes fallback
    if not isfinite(scaled) or scaled >= 4503599627370496. or fabs(scaled - rounded) == .5:
        text = f"{v:.4f}".rstrip("0").rstrip(".")
        fallback = ("0" if text == "-0" else text).encode("ascii")
        out.append(fallback)
        return
    whole = <unsigned long long>rounded
    frac = whole % 10000
    whole = whole // 10000
    while True:
        i -= 1
        buf[i] = <char>(48 + whole % 10)
        whole = whole // 10
        if not whole:
            break
    if v < 0. and rounded:
        i -= 1
        buf[i] = 45
    j = 24
    if frac:
        buf[j] = 46
        j += 1
        divisor = 1000
        while frac:
            buf[j] = <char>(48 + frac // divisor)
            j += 1
            frac = frac % divisor
            divisor = divisor // 10
    out.append(&buf[i], j-i)


def svg_points(points):
    cdef string output
    cdef object x, y
    output.reserve(20 * len(points))
    for x, y in points:
        if not output.empty():
            output.push_back(32)
        svg_coordinate(output, float(x))
        output.push_back(44)
        svg_coordinate(output, float(y))
    return output.decode("ascii")
