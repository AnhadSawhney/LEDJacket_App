"""Targets for the tension-and-release net (tension_train.py), one row per beat.

A "release" is the beat where the music lets go of what it was building: a new section
starts. A "drop" is the strong kind, the start of a main high-energy section after
something else. The net's job is to say, at every beat, how many beats are left until the
next one of each, so other parts of the analyzer and the visuals can be cued ahead of time.

Per-beat features are the 95 of slow_dataset.beat_features, so the C++ front end of the
slow net is reused unchanged. Written to DATA/tension_data/<id>.npz:

  feat, beat_t            as in slow_data
  drop, rel, build        1 at a drop beat / any release beat / inside a build-up
  ttd, ttr                beats until the next drop / release (TT_NONE when there is none)
  m_drop, m_rel, m_build, m_ttd, m_ttr   where each target is known (per beat, 0 or 1)
  section                 6-way section label, -100 where unknown
  weight                  how much the track's labels are trusted
  split                   train / test

Sources:
  rv_  Raveform (expert beat grid and sections): every section start is a release, starts of
       'drop' sections that follow something else are drops. Fold 0 is the test split.
  yd_  Yadati (expert drops and build-ups, to about a second): drops and build-ups only.
  an_  Anhad's review answers (beat_review.py): his beat grid and the one drop he marked.
       Targets are known only near that drop. Half the tracks are held out as the test set.
  (no prefix) the library with the teacher's rule-made sections, weight 0.3. Tracks Anhad
       has reviewed are left out here, so his held-out half is never seen in training.

python tension_data.py            build / refresh everything
"""
import glob
import hashlib
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_dataset as B  # noqa: E402
import features as F  # noqa: E402
import slow_dataset as S  # noqa: E402

FPS = 100
SLOW = os.path.join(B.DATA, "training", "slow_data")
OUT = os.path.join(B.DATA, "training", "tension_data")
GT = os.path.join(B.DATA, "groundtruth")
TT_NONE = 9999
LIB_W = 0.3
# Beats-to-go classes: every beat up to two bars, then wider and wider.
TT_EDGES = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 17, 25, 33, 49, 65, 97, 129])
TT_REP = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 10.5, 14.5, 20.5, 28.5, 40.5, 56.5, 80.5, 112.5, 160.0], np.float32)
N_TT = len(TT_EDGES)


def tt_class(k):
    """Class of a beats-to-go count (array); TT_NONE lands in the last class."""
    return (np.searchsorted(TT_EDGES, np.asarray(k), side="right") - 1).astype(np.int64)


def to_go(n, idx):
    """Beats until the next index in idx (sorted), for every beat 0..n-1."""
    out = np.full(n, TT_NONE, np.int64)
    nxt = TT_NONE
    marks = set(int(i) for i in idx)
    for i in range(n - 1, -1, -1):
        if i in marks:
            nxt = i
        if nxt != TT_NONE:
            out[i] = nxt - i
    return out


def nearest(bt, times, tol):
    idx = []
    for t in times:
        j = int(np.argmin(np.abs(bt - t)))
        if abs(bt[j] - t) <= tol:
            idx.append(j)
    return sorted(set(idx))


def marks(n, idx, smear=0.0):
    y = np.zeros(n, np.float32)
    for j in idx:
        y[j] = 1.0
        if smear:
            for o in (-1, 1):
                if 0 <= j + o < n:
                    y[j + o] = max(y[j + o], smear)
    return y


def save(tid, split, weight, feat, beat_t, section, drop_idx, rel_idx, build, m, smear=0.0, drops_s=()):
    n = len(feat)
    os.makedirs(OUT, exist_ok=True)
    ones = np.ones(n, np.float32)
    zeros = np.zeros(n, np.float32)
    tmp = os.path.join(OUT, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(
            fh, feat=feat.astype(np.float32), beat_t=np.asarray(beat_t, np.float32), section=section.astype(np.int64),
            drop=marks(n, drop_idx, smear), rel=marks(n, rel_idx, smear), build=build.astype(np.float32),
            ttd=to_go(n, drop_idx), ttr=to_go(n, rel_idx),
            m_drop=m.get("drop", ones), m_rel=m.get("rel", zeros), m_build=m.get("build", zeros),
            m_ttd=m.get("ttd", ones), m_ttr=m.get("ttr", zeros),
            weight=np.float32(weight), split=split, drops_s=np.asarray(drops_s, np.float32))
    os.replace(tmp, os.path.join(OUT, tid + ".npz"))


def from_raveform(seg):
    tid = S.rv_id(seg)
    p = os.path.join(SLOW, tid + ".npz")
    if not os.path.exists(p):
        return tid, "no features"
    d = np.load(p, allow_pickle=True)
    bt = d["beat_t"]
    n = len(bt)
    period = float(np.median(np.diff(bt)))
    secs = seg["sections"]
    rel_t = [sc["start"] for i, sc in enumerate(secs) if i and sc["name"] != "end"]
    drop_t = [sc["start"] for i, sc in enumerate(secs) if sc["name"] == "drop" and i and secs[i - 1]["name"] != "drop"]
    ones = np.ones(n, np.float32)
    save(tid, str(d["split"]), 1.0, d["feat"], bt, d["section"], nearest(bt, drop_t, period), nearest(bt, rel_t, period),
         np.zeros(n), dict(rel=ones, ttr=ones), drops_s=drop_t)
    return tid, n


def from_yadati(row):
    tid = "yd_" + str(row["id"])
    p = os.path.join(SLOW, tid + ".npz")
    if not os.path.exists(p):
        return tid, "no features"
    d = np.load(p, allow_pickle=True)
    bt = d["beat_t"]
    n = len(bt)
    period = float(np.median(np.diff(bt)))
    ev = sorted(row.get("events", []), key=lambda e: e["t"])
    drop_t = [e["t"] for e in ev if e["type"] == "drop"]
    build = np.zeros(n, np.float32)
    start = None
    for e in ev:
        if e["type"] == "buildup_start":
            start = e["t"]
        elif e["type"] == "buildup_end" and start is not None:
            build[(bt >= start) & (bt < e["t"])] = 1.0
            start = None
    save(tid, str(d["split"]), 1.0, d["feat"], bt, d["section"], nearest(bt, drop_t, 2 * period), [], build,
         dict(build=np.ones(n, np.float32)), smear=0.5, drops_s=drop_t)
    return tid, n


def from_library(path):
    tid = os.path.basename(path)[:-4]
    d = np.load(path, allow_pickle=True)
    bt = d["beat_t"]
    n = len(bt)
    sec = d["section"]
    if not (sec >= 0).any():
        return tid, "skip (no sections)"
    period = float(np.median(np.diff(bt)))
    ch = np.flatnonzero((sec[1:] != sec[:-1]) & (sec[1:] > 0) & (sec[:-1] >= 0)) + 1
    ones = np.ones(n, np.float32)
    save(tid, "train", LIB_W, d["feat"], bt, sec, nearest(bt, d["entries_s"], 2 * period), ch.tolist(),
         (sec == 2).astype(np.float32), dict(rel=ones, ttr=ones, build=ones), drops_s=d["entries_s"])
    return tid, n


def review_features(path, beats, downbeats):
    """Per-beat features of an audio file on a given beat grid (seconds)."""
    mono = F.load_mono48(path)
    x = F.features(mono)
    mix_db = B.frame_energy_db(mono)[:len(x)]
    b = np.asarray(beats, float)
    b = b[(b >= 0) & (b < len(x) / FPS - 0.05)]
    ph = int(np.argmin(np.abs(b - downbeats[0]))) % 4 if len(downbeats) else 0
    bf = b * FPS
    return S.beat_features(x, mix_db, bf, (np.arange(len(bf)) - ph) % 4), b[:-1]


def an_split(tid):
    return "test" if int(hashlib.md5(("an_" + tid).encode()).hexdigest(), 16) % 2 == 0 else "train"


def from_review(a):
    """One of Anhad's answers: his grid, and the drop he marked. Known only around that drop."""
    tid = "an_" + a["id"]
    lab = json.load(open(os.path.join(GT, "beat_review_labels", a["id"] + ".json")))
    g = json.load(open(os.path.join(GT, "rekordbox_grids", a["id"] + ".json")))
    feat, bt = review_features(B.lib_path(g["path"]), lab["beats"], lab["downbeats"])
    n = len(feat)
    j = int(np.argmin(np.abs(bt - a["drop"])))
    win = np.zeros(n, np.float32)
    win[max(0, j - 64):j + 17] = 1.0          # no other drop within 16 bars before or 4 after
    before = np.zeros(n, np.float32)
    before[max(0, j - 128):j + 1] = 1.0       # the countdown into it
    only = np.zeros(n, np.float32)
    only[j] = 1.0                             # it is a release; other releases nearby are unknown
    save(tid, an_split(a["id"]), 1.0, feat, bt, np.full(n, -100, np.int64), [j], [j], np.zeros(n),
         dict(drop=win, ttd=before, rel=only), drops_s=[a["drop"]])
    return tid, n


def answers():
    p = os.path.join(GT, "beat_review_v2.json")
    a = json.load(open(p)) if os.path.exists(p) else {}
    return [v for v in a.values() if v.get("drop") is not None and not v.get("no_drop") and v.get("grid") in ("A", "B")
            and os.path.exists(os.path.join(GT, "beat_review_labels", v["id"] + ".json"))]


def _job(a):
    kind, arg = a
    try:
        return {"rv": from_raveform, "yd": from_yadati, "lib": from_library, "an": from_review}[kind](arg)
    except Exception as e:
        return str(arg)[:60], "FAILED " + repr(e)


def main():
    os.makedirs(OUT, exist_ok=True)
    ans = answers()
    reviewed = {a["id"] for a in ans}
    jobs = []
    sj = os.path.join(S.RV, "raveform", "structures", "segments.json")
    for seg in json.load(open(sj, encoding="utf-8")):
        jobs.append(("rv", seg))
    for line in open(os.path.join(GT, "yadati", "labels.jsonl"), encoding="utf-8"):
        jobs.append(("yd", json.loads(line)))
    for p in sorted(glob.glob(os.path.join(SLOW, "*.npz"))):
        tid = os.path.basename(p)[:-4]
        if tid.startswith(("yd_", "rv_")):
            continue
        if tid in reviewed:  # his own label replaces the teacher's for this track
            old = os.path.join(OUT, tid + ".npz")
            if os.path.exists(old):
                os.remove(old)
            continue
        jobs.append(("lib", p))
    # Answers change as he reviews: rebuild a track when its answer is newer than its file.
    for a in ans:
        o = os.path.join(OUT, "an_" + a["id"] + ".npz")
        if not os.path.exists(o) or abs(float(np.load(o)["drops_s"][0]) - a["drop"]) > 1e-3:
            jobs.append(("an", a))
    jobs = [j for j in jobs if j[0] == "an" or not os.path.exists(os.path.join(OUT, {
        "rv": lambda s: S.rv_id(s), "yd": lambda r: "yd_" + str(r["id"]), "lib": lambda p: os.path.basename(p)[:-4]}[j[0]](j[1]) + ".npz"))]
    print(len(jobs), "tracks to build,", len(ans), "review answers with a drop", flush=True)
    bad = 0
    with Pool(6) as p:
        for i, (tid, res) in enumerate(p.imap_unordered(_job, jobs, chunksize=4)):
            if not isinstance(res, (int, np.integer)):
                bad += 1
                print(tid, res, flush=True)
            if i % 200 == 199:
                print(i + 1, "of", len(jobs), flush=True)
    print("done", len(jobs), "problems", bad, flush=True)


if __name__ == "__main__":
    main()
