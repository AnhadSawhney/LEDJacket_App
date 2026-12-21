"""Causal autocorrelation tempogram study: can a long-window ACF of the model's activations
referee the beat grid's metrical level (half / double / 3:2 tempo)?

For each engine CSV (a run with nn_* columns) and its reference, every 0.5 s:
  - the grid's current period (from bpm column) and the true period,
  - ACF of several activations over the last W seconds at lags P*r for r in RATIOS.
Writes rows for a small classifier: which ratio r makes P*r the true period.

    python tempo_acf.py <tag> [W]
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import eval as E  # noqa: E402

FPS = 100
RATIOS = [0.5, 2 / 3, 0.75, 1.0, 4 / 3, 1.5, 2.0]
SIGS = ["nn_beat", "nn_kick", "nn_snare", "nn_hat", "onset"]


def acf_at(x, lags):
    """Normalised autocorrelation of x (mean removed) at fractional lags."""
    x = x - x.mean()
    d = float(np.dot(x, x)) + 1e-9
    out = []
    for L in lags:
        i = int(np.floor(L))
        f = L - i
        if i + 1 >= len(x):
            out.append(0.0)
            continue
        a = np.dot(x[i:], x[:len(x) - i]) / d
        b = np.dot(x[i + 1:], x[:len(x) - i - 1]) / d
        out.append((1 - f) * a + f * b)
    return out


def comb(x, P, n=4):
    """Comb score: mean ACF over multiples of lag P (1..n), minus ACF at the half-lags."""
    on = acf_at(x, [P * k for k in range(1, n + 1)])
    off = acf_at(x, [P * (k - 0.5) for k in range(1, n + 1)])
    return float(np.mean(on) - np.mean(off))


def track_rows(it, df, ref, W):
    rb = np.array(ref["beats"])
    Ptrue = float(np.median(np.diff(rb))) * FPS
    t = df.time.values
    sig = {s: df[s].values.astype(np.float32) for s in SIGS if s in df}
    rows = []
    for k in range(int(10 * FPS), len(t), FPS // 2):
        bpm = df.bpm.values[k]
        if not (bpm > 30):
            continue
        Pg = 60.0 / bpm * FPS
        ratio = Ptrue / Pg
        lab = int(np.argmin([abs(np.log(ratio / r)) for r in RATIOS]))
        if abs(np.log(ratio / RATIOS[lab])) > 0.03:
            lab = -1  # none of the ratios
        lo = max(0, k - int(W * FPS))
        feats = []
        for s, x in sig.items():
            seg = x[lo:k]
            feats += [comb(seg, Pg * r) for r in RATIOS]
        rows.append(dict(id=it["id"], t=float(t[k]), bpm=float(bpm), lab=lab, f=feats))
    return rows


def main(tag, W=8.0):
    W = float(W)
    D = os.path.join(E.CACHE, "engine_" + tag)
    out = []
    for it in E.items():
        if not it["set"].startswith(("edmcue", "library")):
            continue
        p = os.path.join(D, it["id"] + ".csv")
        if not os.path.exists(p):
            continue
        ref = json.load(open(E.ref_path(it)))
        if ref.get("usable") is False or not ref.get("beats") or len(ref["beats"]) < 32:
            continue
        df = pd.read_csv(p, usecols=["time", "bpm"] + SIGS)
        for r in track_rows(it, df, ref, W):
            r["set"] = it["set"]
            out.append(r)
    path = os.path.join(E.CACHE, f"tempo_acf_{tag}_{int(W)}.json")
    json.dump(out, open(path, "w"))
    labs = np.array([r["lab"] for r in out])
    print(path, len(out), "rows; label share:", {RATIOS[i] if i >= 0 else None: round(float(np.mean(labs == i)), 3) for i in range(-1, len(RATIOS))})


if __name__ == "__main__":
    main(*sys.argv[1:])
