# cython: language_level=3
"""Optional Windows decoders. Loaded only for large calibration references."""
from cpython.bytes cimport PyBytes_FromStringAndSize, PyBytes_AS_STRING
from cpython.unicode cimport PyUnicode_AsWideCharString
from cpython.mem cimport PyMem_Free
from libc.stddef cimport wchar_t

cdef extern from "preview.hpp" namespace "loomcast":
    const bint webp_available
    cppclass WebpHeader:
        WebpHeader() except +
        bint load(const unsigned char *, size_t, unsigned int *, unsigned int *) noexcept
        size_t metadata(const char *, const unsigned char **) noexcept
    bint webp_preview(const unsigned char *, size_t, unsigned int, unsigned int, unsigned int,
                      unsigned int, unsigned char *) noexcept nogil
    bint preview(const wchar_t *path, int format, unsigned int sw, unsigned int sh,
                 unsigned int w, unsigned int h, unsigned char *rgba) except + nogil


supports_webp = bool(webp_available)


def webp_info(const unsigned char[::1] data):
    cdef WebpHeader header
    cdef const unsigned char *chunk = NULL
    cdef unsigned int sw=0, sh=0
    cdef size_t n
    cdef const char *tag
    if not data.shape[0] or not header.load(&data[0], data.shape[0], &sw, &sh):
        return None
    info = {}
    for key, name in (("exif", b"EXIF"), ("xmp", b"XMP ")):
        tag = name
        n = header.metadata(tag, &chunk)
        if n > 16 * 1024 * 1024:
            raise ValueError("WebP metadata too large")
        if n:
            info[key] = PyBytes_FromStringAndSize(<const char *>chunk, n)
    return sw, sh, info


def webp_decode(const unsigned char[::1] data, unsigned int sw, unsigned int sh,
                unsigned int w, unsigned int h):
    _validate(sw, sh, w, h)
    if not data.shape[0] or not webp_available:
        return None
    cdef bytes pixels = PyBytes_FromStringAndSize(NULL, w*h*4)
    cdef unsigned char *dest = <unsigned char *>PyBytes_AS_STRING(pixels)
    cdef bint ok
    cdef const unsigned char *src = &data[0]
    with nogil:
        ok = webp_preview(src, data.shape[0], sw, sh, w, h, dest)
    return pixels if ok else None


cdef void _validate(unsigned int sw, unsigned int sh, unsigned int w, unsigned int h) except *:
    if not w or not h or w > sw or h > sh or sw > 16384 or sh > 16384 or sw*sh > 40000000:
        raise ValueError("Invalid reference dimensions")


def decode(str path, int kind, unsigned int sw, unsigned int sh, unsigned int w, unsigned int h):
    _validate(sw, sh, w, h)
    if kind not in (1, 2):
        raise ValueError("Invalid reference format")
    cdef bytes pixels = PyBytes_FromStringAndSize(NULL, w*h*4)
    cdef unsigned char *dest = <unsigned char *>PyBytes_AS_STRING(pixels)
    cdef wchar_t *filename = PyUnicode_AsWideCharString(path, NULL)
    cdef bint ok
    try:
        with nogil:
            ok = preview(filename, kind, sw, sh, w, h, dest)
    finally:
        PyMem_Free(filename)
    if ok:
        return pixels
    return None
