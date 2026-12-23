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

OUT = os.path.join(B.DATA, "training", "slow_data")
FPS = B.FPS
N_SLOT = 4
BANDS = ((0, 10), (10, 36), (36, 64))  # low / mid / high mel ranges for the rhythm pattern
N_BUILD = 12  # build-up descriptors, see beat_features
N_FEAT = 64 + 1 + 1 + N_SLOT * len(BANDS) + 4 + 1 + N_BUILD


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
        # Onset counts within the beat (rolls: 4, 8, 16 hits per beat) in the mid and high bands.
        for j, (lo, hi) in enumerate(BANDS[1:]):
            o = flux[a:b, lo:hi].mean(1)
            pk = (o[1:-1] > o[:-2]) & (o[1:-1] >= o[2:]) & (o[1:-1] > 0.25) if len(o) > 2 else np.zeros(0, bool)
            feat[i, k + 5 + j] = min(pk.sum(), 8) / 8.0
        p = np.exp(seg.mean(0) - seg.mean(0).max())
        feat[i, k + 7] = float((p * np.arange(64)).sum() / p.sum()) / 64.0          # brightness (mel centroid)
    k = N_FEAT - N_BUILD
    m3 = np.stack([feat[:, lo:hi].mean(1) for lo, hi in BANDS], 1)                    # per-beat low / mid / high level
    for j, lag in enumerate((8, 32)):                                                  # causal change over 2 and 8 bars
        past = np.concatenate([np.repeat(m3[:1], lag, 0), m3[:-lag]])[:n] if n > lag else np.repeat(m3[:1], n, 0)
        feat[:, k + 3 + 3 * j:k + 6 + 3 * j] = np.clip(m3 - past, -3, 3)
    c = feat[:, k + 2]
    feat[:, k + 9] = c - np.concatenate([np.repeat(c[:1], 8), c[:-8]])[:n] if n > 8 else 0.0   # brightness rise over 2 bars
    oc = feat[:, k]
    feat[:, k + 10] = oc - np.concatenate([np.repeat(oc[:1], 4), oc[:-4]])[:n] if n > 4 else 0.0  # roll speeding up
    cs = np.cumsum(np.concatenate([[0.0], m3[:, 0]]))
    idx = np.arange(n)
    feat[:, k + 11] = np.clip(m3[:, 0] - (cs[idx + 1] - cs[np.maximum(idx - 63, 0)]) / np.minimum(idx + 1, 64), -3, 3)  # bass vs its 16-bar mean
    return feat


def mark(bt, period, times):
    y = np.zeros(len(bt), np.float32)
    for d in times:
        j = int(np.argmin(np.abs(bt - d)))
        if abs(bt[j] - d) < 2 * period:
            y[j] = 1.0
            for o in (-1, 1):
                if 0 <= j + o < len(bt):
                    y[j + o] = max(y[j + o], 0.5)
    return y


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


def drop_starts(section, need_build=False):
    """Starts of drop sections in a per-frame section track; need_build keeps those that follow a build."""
    s = (section == 3).astype(np.int8)
    idx = np.flatnonzero(np.diff(s, prepend=0) == 1)
    if need_build:
        idx = [i for i in idx if i > 0 and (section[max(0, i - 300):i] == 2).mean() > 0.3]
    return (np.asarray(idx) / FPS).tolist()


def save(tid, split, feat, beats_f, sec, drop, ttd, hype, m_hype, drops_s, entries_s=None):
    bt = beats_f[:-1] / FPS
    period = float(np.median(np.diff(beats_f))) / FPS
    entry = mark(bt, period, entries_s or [])
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, feat=feat, beat_t=(beats_f[:-1] / FPS).astype(np.float32), section=sec, drop=drop,
                            ttd=ttd, hype=hype, m_hype=np.float32(m_hype), drops_s=np.array(drops_s, np.float32),
                            entry=entry, m_entry=np.float32(entries_s is not None),
                            entries_s=np.array(entries_s or [], np.float32), split=split)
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
    drops = drop_starts(section, need_build=True) if have.get("sections") else []
    entries = drop_starts(section) if have.get("sections") else None
    feat = beat_features(x, d["aux_mix_db"], bf, bar_pos)
    sec, drop, ttd, hype = targets(len(feat), bf, section, drops, d["hype"])
    if not have.get("sections"):
        sec[:] = -100
    save(tid, "train", feat, bf, sec, drop, ttd, hype, 1.0 if have.get("hype") else 0.0, drops, entries)
    return tid, len(feat)


def from_yadati(row):
    tid = "yd_" + str(row["id"])
    test = int(hashlib.md5(tid.encode()).hexdigest(), 16) % 3 == 0
    mono = F.load_mono48(B.lib_path(row["path"]))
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


RV = os.path.join(B.DATA, "groundtruth", "raveform")
RV_SEC = {"intro": 1, "altintro": 1, "buildup": 2, "drop": 3, "breakdown": 4, "bridge": 4, "cooldown": 4,
          "outro": 5, "altoutro": 5, "end": 5}


def rv_id(seg):
    return "rv_" + seg["id"].replace("-", "m").replace("_", "u") + "_" + str(seg["index"])


def from_raveform(seg):
    """Raveform: expert beat grid and sections. 'drop' there means any main high-energy section, so
    entries = every drop-section start, drops = those that follow a build-up. Fold 0 is held out."""
    import csv
    import glob
    tid = rv_id(seg)
    au = [a for a in glob.glob(os.path.join(RV, "audio", seg["id"] + ".*")) if not a.endswith(".part")]
    if not au:
        return tid, "no audio"
    mono = F.load_mono48(au[0])
    if abs(len(mono) / F.SR - seg["duration"]) > 3.0:
        return tid, "skip (length differs from the annotated audio by %.1f s)" % (len(mono) / F.SR - seg["duration"])
    x = F.features(mono)
    mix_db = B.frame_energy_db(mono)[:len(x)]
    rows = list(csv.DictReader(open(os.path.join(RV, "raveform", "structures", "beats", seg["key"] + ".beat.csv"), encoding="utf-8")))
    bt = np.array([float(r["time"]) for r in rows])
    keep = bt < len(x) / FPS - 0.05
    bf = bt[keep] * FPS
    bar_pos = (np.array([int(float(r["downbeat"])) for r in rows])[keep] - 1) % 4
    if len(bf) < 32:
        return tid, "skip (too few beats)"
    section = np.full(len(x), -100, np.int64)
    secs = seg["sections"]
    for sc in secs:
        section[int(sc["start"] * FPS):int(sc["end"] * FPS)] = RV_SEC.get(sc["name"], -100)
    section[mix_db < -55] = 0
    entries = [sc["start"] for sc in secs if sc["name"] == "drop"]
    drops = [sc["start"] for i, sc in enumerate(secs) if sc["name"] == "drop" and i and secs[i - 1]["name"] == "buildup"]
    feat = beat_features(x, mix_db, bf, bar_pos)
    sec, drop, ttd, hy = targets(len(feat), bf, section, drops, np.zeros(len(x), np.float32))
    save(tid, "test" if seg["fold"] == 0 else "train", feat, bf, sec, drop, ttd, hy, 0.0, drops, entries)
    return tid, len(feat)


def _job(a):
    kind, arg = a
    try:
        return {"md": from_model_data, "yd": from_yadati, "rv": from_raveform}[kind](arg)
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
        if os.path.exists(B.lib_path(r["path"])) and not os.path.exists(os.path.join(OUT, "yd_" + str(r["id"]) + ".npz")):
            jobs.append(("yd", r))
    sj = os.path.join(RV, "raveform", "structures", "segments.json")
    if os.path.exists(sj):
        done = set(os.listdir(OUT)) if os.path.exists(OUT) else set()
        for seg in json.load(open(sj, encoding="utf-8")):
            if rv_id(seg) + ".npz" not in done and glob.glob(os.path.join(RV, "audio", seg["id"] + ".*")):
                jobs.append(("rv", seg))
    print(len(jobs), "tracks", flush=True)
    with Pool(5) as p:
        for tid, res in p.imap_unordered(_job, jobs):
            print(tid, res, flush=True)


if __name__ == "__main__":
    main()
