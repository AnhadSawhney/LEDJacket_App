"""Per-beat dataset for the slow (structure) net.

One row per beat, for whole songs. Sources:
  * DATA/model_data/<id>.npz  library + mshoxxDB tracks (teacher or MIDI beat grid)
  * Yadati tracks (expert drop / build / break labels): audio is decoded here, the beat
    grid is a constant-tempo fit (fit_grid). The held-out third (md5 % 3 == 0) is written
    with split="test" and its expert drop times, for slow_train.py to score.

Output: DATA/slow_data/<id>.npz with
  feat   (n_beats, N_FEAT) float32
  beat_t (n_beats,) seconds
  section, drop, ttd_bars, hype  per-beat targets (+ masks m_section, m_hype)
  drops_s  expert / labelled drop times in seconds, split
"""
import hashlib
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_dataset as B  # noqa: E402
import features as F  # noqa: E402

OUT = os.path.join(B.DATA, "slow_data")
FPS = B.FPS
N_SLOT = 4
BANDS = ((0, 10), (10, 36), (36, 64))  # low / mid / high mel ranges for the rhythm pattern
N_FEAT = 64 + 1 + 1 + N_SLOT * len(BANDS) + 4 + 1


def fit_grid(x):
    """Constant-tempo beat grid from onset flux. Returns (period_frames, phase_frames, bar_offset)."""
    flux = np.maximum(np.diff(x.astype(np.float32), axis=0), 0)
    full = np.concatenate([[0], flux.sum(1)])
    low = np.concatenate([[0], flux[:, :10].sum(1)])
    full = full / (full.mean() + 1e-9)
    t = np.arange(len(full), dtype=np.float64)
    nb = 24

    def score(bpm):
        p = 60.0 * FPS / bpm
        h = np.bincount(((t % p) / p * nb).astype(int) % nb, weights=full, minlength=nb)
        h = h + np.roll(h, 1)
        return h.max() / (h.mean() + 1e-9), (np.argmax(h) - 0.5) % nb / nb * p, p

    best = max((score(b) + (b,) for b in np.arange(100.0, 200.0, 0.25)), key=lambda r: r[0])
    best = max((score(b) + (b,) for b in np.arange(best[3] - 0.3, best[3] + 0.3, 0.01)), key=lambda r: r[0])
    _, phase, period, _ = best
    # fine phase: maximise flux on the grid
    cands = phase + np.arange(-4, 5)
    def on_grid(ph, w):
        idx = np.round(np.arange(ph % period, len(w) - 1, period)).astype(int)
        return w[idx].sum()
    phase = max(cands, key=lambda ph: on_grid(ph, full)) % period
    beats = np.arange(phase, len(full) - 1, period)
    bi = np.round(beats).astype(int)
    bar = int(np.argmax([low[bi[j::4]].mean() if len(bi[j::4]) else 0 for j in range(4)]))
    return period, phase, bar


def beat_features(x, mix_db, beats_f, bar_pos):
    """x: (T,64) gain-normalised log-mel; beats_f: beat positions in frames; bar_pos: 0..3 per beat."""
    n = len(beats_f) - 1
    feat = np.zeros((n, N_FEAT), np.float32)
    flux = np.maximum(np.diff(x.astype(np.float32), axis=0, prepend=x[:1].astype(np.float32)), 0)
    ref = -120.0
    for i in range(n):
        a, b = int(round(beats_f[i])), int(round(beats_f[i + 1]))
        b = max(b, a + 1)
        seg = x[a:b].astype(np.float32)
        feat[i, :64] = seg.mean(0)
        lvl = float(np.mean(mix_db[a:b]))
        ref = max(lvl, ref - 0.05)          # causal running peak, falls 0.05 dB per beat
        feat[i, 64] = np.clip((lvl - ref) / 20.0, -3, 0)
        feat[i, 65] = np.clip((lvl + 40.0) / 40.0, -1, 1)
        k = 66
        edges = np.linspace(a, b, N_SLOT + 1).round().astype(int)
        for lo, hi in BANDS:
            for s in range(N_SLOT):
                sl = flux[edges[s]:max(edges[s + 1], edges[s] + 1), lo:hi]
                feat[i, k] = sl.sum(1).max() / (hi - lo) if len(sl) else 0.0
                k += 1
        feat[i, k + int(bar_pos[i]) % 4] = 1.0
        feat[i, k + 4] = (60.0 * FPS / max(beats_f[i + 1] - beats_f[i], 1e-3)) / 200.0
    return feat


def targets(n_beats, beats_f, section, drops_s, hype):
    mid = np.clip(((beats_f[:-1] + beats_f[1:]) / 2).round().astype(int), 0, len(section) - 1)
    sec = section[mid].astype(np.int64)
    bt = beats_f[:-1] / FPS
    period = np.median(np.diff(beats_f)) / FPS
    drop = np.zeros(n_beats, np.float32)
    ttd = np.full(n_beats, 16.0, np.float32)  # bars until the next drop, capped at 16
    for d in sorted(drops_s, reverse=True):
        j = int(np.argmin(np.abs(bt - d)))
        if abs(bt[j] - d) < 2 * period:
            drop[j] = 1.0
            for o in (-1, 1):
                if 0 <= j + o < n_beats:
                    drop[j + o] = max(drop[j + o], 0.5)
        m = bt <= d
        ttd[m] = np.minimum(ttd[m], (d - bt[m]) / (4 * period))
    return sec, drop, ttd, hype[mid].astype(np.float32)


def drop_starts(section):
    s = (section == 3).astype(np.int8)
    return (np.flatnonzero(np.diff(s, prepend=0) == 1) / FPS).tolist()


def save(tid, split, feat, beats_f, sec, drop, ttd, hype, m_hype, drops_s):
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, feat=feat, beat_t=(beats_f[:-1] / FPS).astype(np.float32), section=sec, drop=drop,
                            ttd=ttd, hype=hype, m_hype=np.float32(m_hype), drops_s=np.array(drops_s, np.float32),
                            split=split)
    os.replace(tmp, os.path.join(OUT, tid + ".npz"))


def from_model_data(path):
    tid = os.path.basename(path)[:-4]
    d = np.load(path, allow_pickle=True)
    have = json.loads(str(d["have"]))
    x, on = d["x"], d["onsets"]
    bf = np.flatnonzero(np.diff(on[:, 3].astype(np.int8), prepend=0) == 1).astype(np.float64)
    if len(bf) < 16 or "aux_mix_db" not in d.files:
        return tid, "skip (no beats or level)"
    df = np.flatnonzero(np.diff(on[:, 4].astype(np.int8), prepend=0) == 1)
    bar_pos = np.zeros(len(bf), int)
    if len(df):
        j = np.searchsorted(df, bf + 2, side="right") - 1
        first = np.searchsorted(bf, df[0] - 2)
        for i in range(len(bf)):
            bar_pos[i] = (i - np.searchsorted(bf, df[j[i]] - 2)) % 4 if j[i] >= 0 else (i - first) % 4
    section = d["section"].astype(np.int64)
    drops = drop_starts(section) if have.get("sections") else []
    feat = beat_features(x, d["aux_mix_db"], bf, bar_pos)
    sec, drop, ttd, hype = targets(len(feat), bf, section, drops, d["hype"])
    if not have.get("sections"):
        sec[:] = -100
    save(tid, "train", feat, bf, sec, drop, ttd, hype, 1.0 if have.get("hype") else 0.0, drops)
    return tid, len(feat)


def from_yadati(row):
    tid = "yd_" + str(row["id"])
    test = int(hashlib.md5(tid.encode()).hexdigest(), 16) % 3 == 0
    mono = F.load_mono48(row["path"])
    x = F.features(mono)
    mix_db = B.frame_energy_db(mono)[:len(x)]
    period, phase, bar = fit_grid(x)
    bf = np.arange(phase, len(x) - 1, period)
    bar_pos = (np.arange(len(bf)) - bar) % 4
    ev = row.get("events", [])
    drops = sorted(e["t"] for e in ev if e["type"] == "drop")
    section = np.full(len(x), -100, np.int64)
    npz = os.path.join(B.OUT, tid + ".npz")
    hype = np.zeros(len(x), np.float32)
    m_hype = 0.0
    if os.path.exists(npz):
        d = np.load(npz, allow_pickle=True)
        n = min(len(x), len(d["section"]))
        section[:n] = d["section"][:n]
        hype[:n] = d["hype"][:n]
        m_hype = 1.0 if json.loads(str(d["have"])).get("hype") else 0.0
    feat = beat_features(x, mix_db, bf, bar_pos)
    sec, drop, ttd, hy = targets(len(feat), bf, section, drops, hype)
    save(tid, "test" if test else "train", feat, bf, sec, drop, ttd, hy, m_hype, drops)
    return tid, len(feat)


def _job(a):
    kind, arg = a
    try:
        return from_model_data(arg) if kind == "md" else from_yadati(arg)
    except Exception as e:
        return str(arg)[:60], "FAILED " + repr(e)


def main():
    import glob
    jobs = []
    for p in sorted(glob.glob(os.path.join(B.OUT, "*.npz"))):
        tid = os.path.basename(p)[:-4]
        if not tid.startswith("yd_") and not os.path.exists(os.path.join(OUT, tid + ".npz")):
            jobs.append(("md", p))
    yl = os.path.join(B.DATA, "groundtruth", "yadati", "labels.jsonl")
    for line in open(yl, encoding="utf-8"):
        r = json.loads(line)
        if os.path.exists(r["path"]) and not os.path.exists(os.path.join(OUT, "yd_" + str(r["id"]) + ".npz")):
            jobs.append(("yd", r))
    print(len(jobs), "tracks", flush=True)
    with Pool(5) as p:
        for tid, res in p.imap_unordered(_job, jobs):
            print(tid, res, flush=True)


if __name__ == "__main__":
    main()
