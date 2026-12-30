"""The fallback PSD encoder must keep every row independently decodable."""
import numpy as np
import pytest

from loomcast.render.psd_exporter import _encode_planes


def decode(raw):
    result = bytearray()
    p = 0
    while p < len(raw):
        header = raw[p]
        p += 1
        if header < 128:
            result.extend(raw[p:p+header+1])
            p += header+1
        else:
            assert header != 128
            result.extend(raw[p:p+1]*(257-header))
            p += 1
    assert p == len(raw)
    return bytes(result)


@pytest.mark.parametrize("width", [1, 2, 3, 4, 127, 128, 129, 130, 257, 1024, 16384])
def test_background_spans(width):
    random = np.random.default_rng(width)
    mask = random.integers(0, 3, size=(46, width)) == 1
    mask[:2] = False
    mask[2:4] = True
    mask[4] = np.arange(width) % 4 == 0
    mask[5:8] = False
    mask[5:8, :1] = True
    mask[6:8, -1:] = True
    channels = [(np.where(mask, random.integers(0, 256, size=mask.shape, dtype=np.uint8), b), b)
                for b in (0, 35, 255)]
    for (counts, encoded), (plane, _) in zip(_encode_planes(mask, channels), channels, strict=True):
        assert len(counts) == len(plane)
        offset = 0
        for row, size in zip(plane, counts):
            assert 1 <= size <= 65535
            assert decode(encoded[offset:offset+size]) == row.tobytes()
            offset += size
        assert offset == len(encoded)
