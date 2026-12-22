"""Score a tension net with the countdown tracker (tension_decode.py), as the engine runs it.

python tension_eval.py <model dir> [temper]

For Anhad's held-out drops (an), Raveform fold 0 (rv) drops and releases:
  lead      beats straight before the event on which the tracked count was right (within one
            beat, or an eighth of the distance when further out); median and the share of
            events called 1, 2, 4, 8 bars ahead
  on_beat   the count reached zero within one beat of the event
  false     share of beats with nothing due for 8 bars where the tracker says 4 bars or less
"""
import glob
import os
import sys

import numpy as np
import torch

import tension_data as T
import tension_decode as D
import tension_train as M


GATES = (0.0, 0.3, 0.5, 0.7)


def class_prior(tracks, key):
    c = np.ones(T.N_TT)
    for t in tracks:
        m = t["m_" + key] > 0
        c += np.bincount(t[key + "_c"][m], minlength=T.N_TT)
    return c / c.sum()


def ok(khat, k):
    return khat >= 0 and abs(khat - k) <= max(1, k // 8)


def track(ys, lo, prior, temper):
    """The tracker's (beats to go, confidence) for every song."""
    return [D.run(y[:, lo:lo + T.N_TT], prior ** temper) for y in ys]


def score(tracks, runs, key, tt, gate=0.0):
    """`gate`: a count held with less confidence than this is treated as nothing in sight."""
    leads, zero, fa, n_far = [], [], 0, 0
    for t, (k, conf) in zip(tracks, runs):
        k = np.where(conf >= gate, k, -1)
        m = t["m_" + key]
        for j in np.flatnonzero(t[key] >= 1.0):
            if m[j] <= 0:
                continue
            L = 0
            while L < 128 and j - L - 1 >= 0 and ok(k[j - L - 1], L + 1):
                L += 1
            leads.append(L)
            zero.append(bool((k[max(0, j - 1):j + 2] == 0).any()))
        far = (t["m_" + tt] > 0) & (t[tt] > 32)
        fa += int(((k[far] >= 0) & (k[far] <= 16)).sum())
        n_far += int(far.sum())
    v = np.array(leads)
    return dict(n=len(v), median_lead=float(np.median(v)), bar1=round(float((v >= 4).mean()), 3), bar2=round(float((v >= 8).mean()), 3),
                bar4=round(float((v >= 16).mean()), 3), bar8=round(float((v >= 32).mean()), 3),
                on_beat=round(float(np.mean(zero)), 3), false=round(fa / max(n_far, 1), 4))


def main(model_dir, temper=1.0, data="tension_data,tension_data_eng"):
    ck = torch.load(os.path.join(model_dir, "best.pt"), map_location="cpu", weights_only=False)
    net = M.TensionNet(ck["n_in"], ck["hidden"])
    net.load_state_dict(ck["state"])
    tracks = [M.load(p) for d in data.split(",") for p in sorted(glob.glob(os.path.join(M.DATA, d, "*.npz")))]
    train = [t for t in tracks if t["split"] == "train"]
    pd, pr = class_prior(train, "ttd"), class_prior(train, "ttr")
    test = [t for t in tracks if t["split"] == "test"]
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    ys = M.predict(net.to(dev), test, dev)
    for src, eng in (("an_", False), ("an_", True), ("ht_", False), ("rv_", False), ("rv_", True)):
        z = [(t, y) for t, y in zip(test, ys) if t["src"] == src and t["eng"] == eng]
        if not z:
            continue
        ts, yy = [a for a, _ in z], [b for _, b in z]
        name = src + ("engine beats" if eng else "label grid")
        runs = track(yy, M.O_TTD, pd, temper)
        for g in GATES:
            print(name, "drop    gate %.2f" % g, score(ts, runs, "drop", "ttd", g), flush=True)
        if src == "rv_":
            runs = track(yy, M.O_TTR, pr, temper)
            for g in GATES:
                print(name, "release gate %.2f" % g, score(ts, runs, "rel", "ttr", g), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1.0)
