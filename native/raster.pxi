# The compositor works in straight 8-bit RGBA. Match the float32 path,
# including round-to-nearest-even after every group and every layer.
from libc.stdint cimport uint8_t, uint16_t, uint32_t, uint64_t
from libc.string cimport memcpy, memset
from cpython.bytes cimport PyBytes_FromStringAndSize


@cython.boundscheck(False)
def clear(uint8_t[::1] block, bint paper=False):
    cdef Py_ssize_t i, size = block.shape[0]
    if size == 0:
        return
    if not paper:
        memset(&block[0], 0, size)
    else:
        if size % 4:
            raise ValueError("Invalid RGBA buffer")
        with nogil:
            for i in range(0, size, 4):
                block[i], block[i+1], block[i+2], block[i+3] = 250, 248, 244, 255


@cython.boundscheck(False)
def png_rows(const uint8_t[:,:,::1] pixels, uint8_t[::1] out):
    cdef Py_ssize_t i, stride = 4*pixels.shape[1]+1, h = pixels.shape[0]
    if pixels.shape[2] != 4 or stride <= 1 or out.shape[0] != h*stride:
        raise ValueError("Invalid PNG strip")
    with nogil:
        for i in range(h):
            out[i*stride] = 0
            memcpy(&out[i*stride+1], &pixels[i,0,0], stride-1)

cdef inline uint8_t channel(float value) noexcept nogil:
    return <uint8_t>min(255., max(0., nearbyint(value)))


cdef inline uint64_t eight(const uint8_t* p) noexcept nogil:
    # memcpy is safe for unaligned rows and compiles to a scalar load.
    cdef uint64_t v
    memcpy(&v,p,8)
    return v


@cython.cdivision(True)
cdef inline void over(uint8_t* dst, uint8_t r, uint8_t g, uint8_t b, float alpha) noexcept nogil:
    cdef float weight, total, inv
    if alpha <= 0.:
        return
    if dst[3] == 0 or alpha >= 1.:
        dst[0], dst[1], dst[2] = r, g, b
        dst[3] = channel(alpha * <float>255.)
        return
    weight = dst[3]*<float>(1./255.) * (<float>1. - alpha)
    total = alpha + weight
    inv = <float>1. / total
    dst[0] = channel((r*alpha + dst[0]*weight) * inv)
    dst[1] = channel((g*alpha + dst[1]*weight) * inv)
    dst[2] = channel((b*alpha + dst[2]*weight) * inv)
    dst[3] = channel(total * <float>255.)


@cython.boundscheck(False)
@cython.wraparound(False)
def paint_mask(uint8_t[:, :, ::1] dst, const uint8_t[::1] mask, Py_ssize_t left,
               Py_ssize_t top, Py_ssize_t w, Py_ssize_t h, color, double opacity, bint first):
    """Fuse Pillow's 2x BOX downsample and sparse source-over into one walk."""
    cdef Py_ssize_t i, j, row, stride = w*2
    cdef int samples
    cdef uint8_t v, r = color[0], g = color[1], b = color[2]
    cdef float factor = <float>(opacity * (1./255.)), op = <float>opacity
    cdef uint8_t* px
    if (dst.shape[2] != 4 or left < 0 or top < 0 or w <= 0 or h <= 0
            or w > dst.shape[1]-left or h > dst.shape[0]-top or mask.shape[0] != 4*w*h):
        raise ValueError("Mask shape disagrees with RGBA window")
    with nogil:
        for i in range(h):
            row = 2*i*stride
            j = 0
            while j < w:
                if j+8 <= w and not (eight(&mask[row+2*j]) | eight(&mask[row+2*j+8]) |
                                     eight(&mask[row+stride+2*j]) | eight(&mask[row+stride+2*j+8])):
                    j += 8
                    continue
                samples = (mask[row+2*j]+mask[row+2*j+1] +
                           mask[row+stride+2*j]+mask[row+stride+2*j+1])
                if samples == 0:
                    j += 1
                    continue
                v = <uint8_t>((samples + 3) >> 2)
                px = &dst[top+i, left+j, 0]
                if first:
                    px[0], px[1], px[2], px[3] = r, g, b, channel(v*op)
                else:
                    over(px, r, g, b, v*factor)
                j += 1


@cython.boundscheck(False)
@cython.wraparound(False)
def composite(uint8_t[:, :, ::1] canvas, const uint8_t[:, :, ::1] layer,
              Py_ssize_t left, Py_ssize_t top, double opacity):
    cdef Py_ssize_t i, j, w = layer.shape[1], h = layer.shape[0]
    cdef float factor = <float>(opacity/255.)
    cdef const uint8_t* src
    if (canvas.shape[2] != 4 or layer.shape[2] != 4 or left < 0 or top < 0
            or w > canvas.shape[1]-left or h > canvas.shape[0]-top):
        raise ValueError("Layer outside RGBA window")
    with nogil:
        for i in range(h):
            j = 0
            while j < w:
                src = &layer[i,j,0]
                if j+8 <= w and not (eight(src) | eight(src+8) | eight(src+16) | eight(src+24)):
                    j += 8
                    continue
                if src[3]:
                    over(&canvas[top+i,left+j,0], src[0], src[1], src[2], src[3]*factor)
                j += 1


include "packbits.pxi"
