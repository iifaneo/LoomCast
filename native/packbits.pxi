# Encode each active span once. The two constant margins are not known until
# the layer's final tight bounds are known, so defer just those runs.
cdef struct Scanline:
    uint32_t left, right
    uint32_t lengths[4]


cdef inline Py_ssize_t const_bytes(Py_ssize_t width) noexcept nogil:
    return 2*((width+127)//128) + (1 if width % 128 == 2 else 0)


cdef inline void run(vector[uint8_t]& out, Py_ssize_t n, uint8_t byte) except *:
    while n > 0:
        if n >= 128:
            out.push_back(129)
            out.push_back(byte)
            n -= 128
        elif n > 2:
            out.push_back(<uint8_t>(257 - n))
            out.push_back(byte)
            return
        else:
            out.push_back(<uint8_t>(n - 1))
            out.push_back(byte)
            if n == 2:
                out.push_back(byte)
            return


cdef void pack(vector[uint8_t]& out, const uint8_t* src, Py_ssize_t n) except *:
    cdef Py_ssize_t i = 0, j, k, stop
    cdef uint8_t v
    cdef const uint8_t* word
    while i < n:
        v = src[i*4]
        stop = min(n, i+128)
        if i+2 < n and v == src[i*4+4] and v == src[i*4+8]:
            j = i+3
            if v == 0:
                # Long transparent spans dominate layered construction drawings.
                # Leave a full pixel before the row boundary for channel offsets.
                while j+8 < stop:
                    word = src+j*4
                    if eight(word) | eight(word+8) | eight(word+16) | eight(word+24):
                        break
                    j += 8
            while j < stop and src[j*4] == v:
                j += 1
            out.push_back(<uint8_t>(257 - (j-i)))
            out.push_back(v)
        else:
            j = i+1
            while j < stop:
                if j+2 < n and src[j*4] == src[j*4+4] and src[j*4] == src[j*4+8]:
                    break
                j += 1
            out.push_back(<uint8_t>(j-i-1))
            for k in range(i, j):
                out.push_back(src[k*4])
        i = j


@cython.final
cdef class RleLayer:
    """Bounded by encoded content plus a small scanline index, never four full planes."""
    cdef vector[Scanline] rows
    cdef vector[uint8_t] payload[4]
    cdef object spool
    cdef list chunks
    cdef Py_ssize_t w, h, top, left, bottom, right, last
    cdef bint merged, paper, single
    cdef uint8_t bg[4]

    def __cinit__(self, Py_ssize_t width, Py_ssize_t height, *, merged=False, paper=False, color=None, spool=None):
        cdef int k
        if not 0 < width <= 65536 or not 0 < height <= 65536:
            raise ValueError("Invalid PSD dimensions")
        self.w, self.h = width, height
        self.spool = spool
        self.chunks = [[], [], [], []]
        self.rows.resize(height)
        self.merged, self.paper, self.single = merged, paper, color is not None
        for k in range(4):
            self.bg[k] = (250, 248, 244, 255)[k] if paper else 0
            if color is not None and k < 3:
                self.bg[k] = color[k]
        if merged:
            self.left, self.top, self.right, self.bottom = 0, 0, width, height
        else:
            self.left, self.top = width, height

    @cython.boundscheck(False)
    @cython.wraparound(False)
    def append(self, const uint8_t[:,:,::1] pixels, Py_ssize_t x, Py_ssize_t y):
        cdef Py_ssize_t i, a, b, w = pixels.shape[1], h = pixels.shape[0]
        cdef int k
        cdef size_t offset
        cdef const uint8_t* line
        cdef Scanline* row
        if (pixels.shape[2] != 4 or x < 0 or y < self.last or w > self.w-x or h > self.h-y or w <= 0):
            raise ValueError("PSD strips must be disjoint and in row order")
        self.last = y+h
        for i in range(h):
            line = &pixels[i,0,0]
            a, b = 0, w
            if not self.paper:
                while a+8 <= w and not (eight(line+4*a) | eight(line+4*a+8) |
                                        eight(line+4*a+16) | eight(line+4*a+24)):
                    a += 8
                while a < w and line[a*4+3] == 0:
                    a += 1
                if a == w:
                    continue
                while b >= a+8 and not (eight(line+4*b-32) | eight(line+4*b-24) |
                                        eight(line+4*b-16) | eight(line+4*b-8)):
                    b -= 8
                while b > a and line[(b-1)*4+3] == 0:
                    b -= 1
            row = &self.rows[y+i]
            row.left, row.right = <uint32_t>(x+a), <uint32_t>(x+b)
            self.top = min(self.top, y+i)
            self.bottom = max(self.bottom, y+i+1)
            self.left = min(self.left, x+a)
            self.right = max(self.right, x+b)
            for k in range(4):
                if (k != 3 and self.single) or (k == 3 and self.paper):
                    continue
                offset = self.payload[k].size()
                pack(self.payload[k], line+4*a+k, b-a)
                row.lengths[k] = <uint32_t>(self.payload[k].size() - offset)
                # PSD stores channels separately and requires all row sizes
                # before their data. Flush whole rows to one shared, anonymous
                # stream so the compressed image cannot grow in the heap.
                if self.spool is not None and self.payload[k].size() >= 32768:
                    self.flush(k)

    cdef void flush(self, int k) except *:
        cdef Py_ssize_t length = self.payload[k].size()
        if not length:
            return
        offset = self.spool.tell()
        if self.spool.write(PyBytes_FromStringAndSize(<char*>self.payload[k].data(), length)) != length:
            raise OSError("Short write to temporary PSD stream")
        self.chunks[k].append((offset, length))
        self.payload[k].clear()

    def bounds(self):
        if self.top >= self.bottom:
            return 0, 0, 0, 0
        return self.top, self.left, self.bottom, self.right

    cdef Py_ssize_t row_size(self, Scanline* row, int k) noexcept:
        if row.lengths[k] == 0:
            return const_bytes(self.right - self.left)
        return const_bytes(row.left-self.left) + row.lengths[k] + const_bytes(self.right-row.right)

    def counts(self, int k):
        cdef Py_ssize_t i, n
        cdef vector[uint8_t] result
        if not 0 <= k < 4:
            raise ValueError("Invalid PSD channel")
        if self.top >= self.bottom:
            return b"", 0
        cdef Py_ssize_t total = 0
        result.reserve((self.bottom-self.top)*2)
        for i in range(self.top, self.bottom):
            n = self.row_size(&self.rows[i], k)
            if n > 65535:
                raise ValueError("PSD scanline exceeds the RLE length limit")
            total += n
            result.push_back(<uint8_t>(n >> 8))
            result.push_back(<uint8_t>n)
        return PyBytes_FromStringAndSize(<char*>result.data(), result.size()), total

    def write(self, int k, output):
        cdef Py_ssize_t i, offset = 0, n, base
        cdef Py_ssize_t chunk = 0, available = 0, length
        cdef bytes block
        cdef const uint8_t* src = NULL
        cdef Scanline* row
        cdef vector[uint8_t] buf
        if not 0 <= k < 4:
            raise ValueError("Invalid PSD channel")
        if self.spool is None:
            src = self.payload[k].data()
            available = self.payload[k].size()
        buf.reserve(131072)
        for i in range(self.top, self.bottom):
            row = &self.rows[i]
            n = row.lengths[k]
            if n == 0:
                run(buf, self.right-self.left, self.bg[k])
            else:
                run(buf, row.left-self.left, self.bg[k])
                if self.spool is not None and offset == available:
                    if chunk < len(self.chunks[k]):
                        pos, length = self.chunks[k][chunk]
                        self.spool.seek(pos)
                        block = self.spool.read(length)
                        if len(block) != length:
                            raise OSError("Truncated temporary PSD stream")
                        src = <const uint8_t*>block
                        available = length
                        chunk += 1
                    else:
                        # The last partial block does not have to go to disk.
                        src = self.payload[k].data()
                        available = self.payload[k].size()
                    offset = 0
                if n > available - offset or src == NULL:
                    raise ValueError("Invalid PSD row size")
                base = buf.size()
                buf.resize(base+n)
                memcpy(buf.data()+base, src+offset, n)
                offset += n
                run(buf, self.right-row.right, self.bg[k])
            if buf.size() >= 65536:
                output.write(PyBytes_FromStringAndSize(<char*>buf.data(), buf.size()))
                buf.clear()
        if not buf.empty():
            output.write(PyBytes_FromStringAndSize(<char*>buf.data(), buf.size()))
