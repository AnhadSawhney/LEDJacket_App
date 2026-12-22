"""Countdown tracker for the tension net: a causal filter over "beats until the next event".

The net gives, at every beat, a probability for each beats-to-go class (tension_data.TT_EDGES).
On its own that estimate flickers. A countdown has simple physics though: if the event is k
beats away now, it is k-1 away on the next beat. This filter holds a probability for every
k in 0..K_MAX plus "nothing in sight", moves it one step down each beat and reweights it by
what the net says, so one odd beat does not throw the count away. It is the same idea as
the bar-pointer beat tracker, one level up, and it is what the C++ engine runs
(engine/src/tension.cpp must stay in step with this file).

  step(logits) -> (beats_to_go, confidence)   beats_to_go is None while nothing is in sight
"""
import numpy as np

import tension_data as T

K_MAX = 128
NONE = K_MAX + 1          # index of the "nothing within K_MAX beats" state
N_STATE = K_MAX + 2
P_CANCEL = 0.02           # a countdown is abandoned (the build goes somewhere else)
P_APPEAR = 0.03           # from "nothing in sight", an event comes into range or is noticed late
CLS = T.tt_class(np.arange(K_MAX + 1))                 # class of each k
CLS = np.concatenate([CLS, [T.N_TT - 1]])              # "nothing in sight" is the last class
# Where a new countdown may start: mostly at the far end, some anywhere (joined mid-build).
APPEAR = np.full(K_MAX + 1, 0.5 / (K_MAX + 1))
APPEAR[K_MAX] += 0.5
# After an event the next one is a phrase away: 16, 32, 64 beats, or out of sight.
AFTER = np.zeros(N_STATE)
AFTER[[15, 31, 63, 127]] = (0.1, 0.25, 0.2, 0.1)
AFTER[NONE] = 0.35


class Countdown:
    def __init__(self, prior=None):
        self.prior = np.ones(T.N_TT) / T.N_TT if prior is None else np.asarray(prior, float)
        self.reset()

    def reset(self):
        self.a = np.zeros(N_STATE)
        self.a[NONE] = 1.0

    def step(self, logits):
        a = self.a
        n = np.zeros(N_STATE)
        n[:K_MAX] = a[1:K_MAX + 1] * (1 - P_CANCEL)             # k -> k-1
        n[NONE] = a[1:K_MAX + 1].sum() * P_CANCEL + a[NONE] * (1 - P_APPEAR)
        n[:K_MAX + 1] += a[NONE] * P_APPEAR * APPEAR
        n += a[0] * AFTER                                        # the event has just happened
        z = logits - logits.max()
        p = np.exp(z)
        p /= p.sum()
        n *= (p / self.prior)[CLS]                               # the net's posterior as a likelihood
        s = n.sum()
        self.a = n / s if s > 0 else np.eye(N_STATE)[NONE]
        k = int(self.a.argmax())
        return (None if k == NONE else k), float(self.a[k])


def run(logits, prior=None):
    """Filter a whole song. Returns beats-to-go per beat (-1 = nothing in sight) and confidence."""
    cd = Countdown(prior)
    k = np.full(len(logits), -1, np.int64)
    c = np.zeros(len(logits), np.float32)
    for i, row in enumerate(logits):
        r, c[i] = cd.step(np.asarray(row, np.float64))
        k[i] = -1 if r is None else r
    return k, c
