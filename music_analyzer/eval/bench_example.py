"""Example tracker for bench.py: causal peak picking on the model's beat activation.
No grid, no prediction: fires one hop after a local maximum above 0.4, so it is late and jittery.
A starting point and a sanity check of the harness, not a contender."""


class PeakPick:
    def __init__(self, fps=100):
        self.dt = 1.0 / fps
        self.prev2 = self.prev = 0.0
        self.last = -1e9

    def step(self, i, fr):
        x = fr["nn_beat"]
        out = []
        t = fr["time"]
        if self.prev > 0.4 and self.prev >= self.prev2 and self.prev > x and t - self.last > 0.25:
            self.last = t
            out.append(t)  # the peak was one hop ago; this is as early as a causal picker can say so
        self.prev2, self.prev = self.prev, x
        return out
