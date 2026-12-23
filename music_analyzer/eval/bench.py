"""Shared benchmark for realtime beat trackers.

A tracker is a class with
    __init__(self, fps=100)
    step(self, i, frame) -> list of beat times  (and optionally sets self.downbeat for each)
Frames arrive one at a time; `frame` is a dict of this hop's values (see FIELDS). The tracker may
announce a beat for a time >= the current frame time (a scheduled, predicted beat): that is how
a zero-latency cue is made. Beats announced for a time already past (more than one hop back)
are rejected, so no tracker can look ahead. step may return [(t, is_downbeat), ...] or [t, ...].

    python bench.py build <tag>            # pack engine CSVs of run <tag> into DATA/bench/<tag>/
    python bench.py score <tag> <module.Class> [split]   # split: dev (default) | test | all
    python bench.py engine <tag> [split]   # the engine's own beat_fired, for reference

Splits: dev = edmcue-train + library-val (md5 even); test = edmcue-test + library-val (md5 odd)
+ mshoxxdb. EDM-CUE is nearly all drum & bass (170-175 BPM); library-val spans 115-175 BPM.
"""
import glob
import hashlib
import importlib
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
FIELDS = ["time", "nn_beat", "nn_downbeat", "nn_kick", "nn_snare", "nn_hat", "onset", "kick", "snare", "hat",
          "rms", "beat_fired", "downbeat_fired", "bpm"]
FPS = 100


def split_of(it):
    s = it["set"]
    if s == "edmcue-train":
        return "dev"
    if s == "edmcue-test" or s.startswith("mshoxxdb"):
        return "test"
    if s == "library-val":
        return "dev" if int(hashlib.md5(it["id"].encode()).hexdigest(), 16) % 2 == 0 else "test"
    return None


def build(tag):
    import pandas as pd
    import eval as E
    src = os.path.join(E.CACHE, "engine_" + tag)
    dst = os.path.join(DATA, "work", "bench", tag)
    os.makedirs(dst, exist_ok=True)
    n = 0
    for it in E.items():
        sp = split_of(it)
        p = os.path.join(src, it["id"] + ".csv")
        if sp is None or not os.path.exists(p):
            continue
        ref = json.load(open(E.ref_path(it)))
        if ref.get("usable") is False or not ref.get("beats") or len(ref["beats"]) < 16:
            continue
        cols = [c for c in FIELDS if c in pd.read_csv(p, nrows=1).columns]
        df = pd.read_csv(p, usecols=cols)
        np.savez_compressed(os.path.join(dst, it["id"] + ".npz"),
                            **{c: df[c].values.astype(np.float32 if c != "time" else np.float64) for c in cols},
                            ref_beats=np.array(ref["beats"]), ref_downbeats=np.array(ref.get("downbeats") or []),
                            split=sp, set=it["set"])
        n += 1
    print("packed", n, "tracks into", dst)


def tracks(tag, split="dev"):
    for p in sorted(glob.glob(os.path.join(DATA, "work", "bench", tag, "*.npz"))):
        d = np.load(p)
        if split != "all" and str(d["split"]) != split:
            continue
        yield os.path.basename(p)[:-4], d


def score(ref_b, ref_d, est_b, est_d):
    import mir_eval
    rb = mir_eval.beat.trim_beats(np.asarray(ref_b, float))
    eb = mir_eval.beat.trim_beats(np.asarray(est_b, float))
    out = dict(f=mir_eval.beat.f_measure(rb, eb), f25=mir_eval.beat.f_measure(rb, eb, 0.025))
    if len(eb) > 4:
        c = mir_eval.beat.continuity(rb, eb)
        out.update(cmlt=c[1], amlt=c[3])
        near = np.array([eb[np.argmin(np.abs(eb - r))] - r for r in rb])
        ok = np.abs(near) < 0.07
        out["off_ms"] = float(np.median(near[ok]) * 1000) if ok.any() else np.nan
        out["jit_ms"] = float(np.median(np.abs(near[ok] - np.median(near[ok]))) * 1000) if ok.sum() > 4 else np.nan
        # Share of reference beats after 20 s that are hit within 70 ms: the steady-state rate.
        late = rb > 20
        out["steady"] = float(ok[late].mean()) if late.any() else np.nan
    else:
        out.update(cmlt=0.0, amlt=0.0, off_ms=np.nan, jit_ms=np.nan, steady=0.0)
    if len(ref_d) > 4:
        rd = mir_eval.beat.trim_beats(np.asarray(ref_d, float))
        out["down_f"] = mir_eval.beat.f_measure(rd, mir_eval.beat.trim_beats(np.asarray(est_d, float))) if len(est_d) else 0.0
    return out


def run_tracker(cls, d):
    tr = cls(fps=FPS)
    t = d["time"]
    keys = [k for k in FIELDS if k in d.files and k not in ("beat_fired", "downbeat_fired", "bpm")]
    cols = {k: d[k] for k in keys}
    beats, downs = [], []
    last = -1e9
    for i in range(len(t)):
        fr = {k: float(cols[k][i]) for k in keys}
        out = tr.step(i, fr) or []
        for b in out:
            tb, isd = (b if isinstance(b, (tuple, list)) else (b, False))
            if tb < t[i] - 1.0 / FPS - 1e-6:
                continue  # in the past: rejected
            if tb <= last + 0.1:
                continue  # duplicates / implausibly dense beats
            last = tb
            beats.append(tb)
            if isd:
                downs.append(tb)
    return np.array(beats), np.array(downs)


def _one(args):
    tag, name, spec = args
    d = np.load(os.path.join(DATA, "work", "bench", tag, name + ".npz"))
    if spec == "engine":
        t = d["time"]
        eb, ed = t[d["beat_fired"] > 0.5], t[d["downbeat_fired"] > 0.5]
    else:
        mod, cls = spec.rsplit(".", 1)
        eb, ed = run_tracker(getattr(importlib.import_module(mod), cls), d)
    r = score(d["ref_beats"], d["ref_downbeats"], eb, ed)
    r.update(id=name, set=str(d["set"]))
    return r


def summarize(rows):
    out = {}
    groups = {"ALL": rows}
    for r in rows:
        groups.setdefault(r["set"], []).append(r)
    for g, rs in groups.items():
        out[g] = {k: round(float(np.nanmean([r.get(k, np.nan) for r in rs])), 4)
                  for k in ("f", "f25", "cmlt", "amlt", "steady", "jit_ms", "off_ms", "down_f")}
        out[g]["n"] = len(rs)
    return out


def bench(tag, spec, split="dev", procs=4):
    names = [n for n, _ in tracks(tag, split)]
    with Pool(int(procs)) as p:
        rows = p.map(_one, [(tag, n, spec) for n in names])
    s = summarize(rows)
    for g, v in s.items():
        print(f"{g:14s} " + " ".join(f"{k} {v[k]}" for k in v))
    return s, rows


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "build":
        build(sys.argv[2])
    elif cmd == "score":
        bench(sys.argv[2], sys.argv[3], *(sys.argv[4:5] or ["dev"]))
    elif cmd == "engine":
        bench(sys.argv[2], "engine", *(sys.argv[3:4] or ["dev"]))
