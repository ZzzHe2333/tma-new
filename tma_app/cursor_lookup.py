"""Exact nearest-point lookup for long plotted traces in acquisition order."""
from weakref import ref

import numpy as np


_BLOCK = 512


def _closest(x, target):
    # One temporary even when all blocks overlap (e.g. a noisy X signal).
    distances = x - target
    np.abs(distances, out=distances)
    return int(distances.argmin())


class CursorLookup:
    """One small index for the current plotted X snapshot, replaced on redraw."""

    def __init__(self, x):
        self.source = ref(x)
        starts = np.arange(0, len(x), _BLOCK)
        self.low = np.minimum.reduceat(x, starts)
        self.high = np.maximum.reduceat(x, starts)

    def nearest(self, x, target):
        # Even when X reverses or repeats, only blocks whose intervals can
        # reach the current best distance need to inspect individual samples.
        bounds = np.maximum(self.low - target, target - self.high)
        start = int(bounds.argmin()) * _BLOCK
        best = start + _closest(x[start:start + _BLOCK], target)
        distance = abs(x[best] - target)
        candidates = np.flatnonzero(bounds <= distance)
        if len(candidates) == 1:
            return best
        if not len(candidates) or len(candidates) > 16:
            return _closest(x, target)
        for block in candidates:
            offset = int(block) * _BLOCK
            if offset == start:
                continue
            index = offset + _closest(x[offset:offset + _BLOCK], target)
            # Match argmin's first occurrence, including ties across blocks.
            new_distance = abs(x[index] - target)
            if (new_distance, index) < (distance, best):
                distance, best = new_distance, index
        return best
