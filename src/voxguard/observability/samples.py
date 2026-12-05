"""Rolling bounded timing samples. Values use perf_counter wall time, in milliseconds."""
from collections import deque
from math import ceil


class Samples:
    def __init__(self, limit=4096):
        self.values = deque(maxlen=limit)

    def add(self, seconds):
        self.values.append(seconds * 1000)

    def snapshot(self):
        values = sorted(self.values)
        return {
            f"p{level}": round(values[ceil(len(values) * level / 100) - 1], 4) if values else None
            for level in (50, 95, 99)
        }
