"""Training data for the dedicated beat model: DATA/beat_data/<id>.npz with
  x      (n, 64) float16  engine input features (features.features), 100 fps
  beats  float32          beat times (s)
  downs  float32          downbeat times (s)
  src    str              where the beats come from

python beat_data.py [library] [edmcue] [msx] [raveform] [more K N] [rekordbox]
Sources (each skips the tracks eval.py holds out):
  library   the user's library: offline teacher grid (sections.grid), x from model_data
  msx       mshoxxDB: beats from the MIDI tempo map (eval.py reference), x from model_data
  edmcue    EDM-CUE: the DJ's rekordbox tempo with Beat This! phase (eval.py reference)
  raveform  Raveform EDM: offline Beat This!, replaced by a fitted constant-tempo grid
            when the track keeps one tempo (sub-frame precise instead of 20 ms steps)
"""
import glob
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "eval"))
import features as F  # noqa: E402
import eval as E  # noqa: E402

DATA = E.DATA
OUT = os.path.join(DATA, "training", "beat_data")


def save(id_, x, beats, downs, src):
    np.savez_compressed(os.path.join(OUT, id_ + ".npz"), x=x.astype(np.float16), beats=np.asarray(beats, np.float32),
                        downs=np.asarray(downs, np.float32), src=src)


def constant_grid(beats, downs, tol=0.025, need=0.9):
    """Least-squares constant-tempo grid through the beats, if it explains them."""
    b = np.asarray(beats, float)
    if len(b) < 32:
        return None
    P = float(np.median(np.diff(b)))
    k = np.round((b - b[0]) / P)
    for _ in range(3):
        P, t0 = np.polyfit(k, b, 1)
        k = np.round((b - t0) / P)
    res = b - (t0 + k * P)
    if np.mean(np.abs(res) < tol) < need:
        return None
    g = t0 + np.arange(int(np.floor((b[0] - t0) / P)), int(np.ceil((b[-1] - t0) / P)) + 1) * P
    g = g[g >= 0]
    d = np.asarray(downs, float)
    if len(d):
        idx = np.argmin(np.abs(g[:, None] - d[None, :]), 0)
        ph = int(np.bincount(idx % 4, minlength=4).argmax())
    else:
        ph = 0
    return g, g[ph::4]


def do_library():
    import sections as S
    n = 0
    for p in glob.glob(os.path.join(DATA, "training", "model_data", "*.npz")):
        tid = os.path.basename(p)[:-4]
        if tid.startswith(("yd_", "msx_")) or int(hashlib.md5(tid.encode()).hexdigest(), 16) % 10 == 0:
            continue
        o = os.path.join(OUT, "lib_" + tid + ".npz")
        if os.path.exists(o):
            continue
        T = os.path.join(DATA, "training", "teacher", tid)
        ld = lambda f: json.load(open(os.path.join(T, f))) if os.path.exists(os.path.join(T, f)) else None
        b, d = S.grid(ld("beats.json"), ld("structure.json"))
        if len(b) < 16:
            continue
        save("lib_" + tid, np.load(p)["x"], b, d, "teacher grid")
        n += 1
    print("library", n)


def do_ref_set(prefix, setname, out_prefix):
    n = 0
    for it in E.items():
        if not it["set"].startswith(setname) or it["set"].endswith("test"):
            continue
        o = os.path.join(OUT, out_prefix + it["id"] + ".npz")
        if os.path.exists(o) or not os.path.exists(E.ref_path(it)):
            continue
        ref = json.load(open(E.ref_path(it)))
        if not ref.get("beats") or ref.get("usable") is False:
            continue
        x = F.features(F.load_mono48(it["audio"]))
        save(out_prefix + it["id"], x, ref["beats"], ref.get("downbeats", []), ref.get("beats_source", setname))
        n += 1
    print(setname, n)


def do_raveform(k=0, n_workers=1):
    segs = json.load(open(os.path.join(DATA, "groundtruth", "raveform", "raveform", "structures", "segments.json"), encoding="utf-8"))
    n = fit = 0
    for j, s in enumerate(segs):
        if s["fold"] == 0 or j % n_workers != k:
            continue
        o = os.path.join(OUT, "rv_" + s["id"] + ".npz")
        if os.path.exists(o):
            continue
        au = [a for a in glob.glob(os.path.join(DATA, "groundtruth", "raveform", "audio", s["id"] + ".*")) if not a.endswith(".part")]
        if not au:
            continue
        try:
            mono = F.load_mono48(au[0])
        except Exception as e:
            print("skip", s["id"], e)
            continue
        import soundfile as sf
        tmp = os.path.join(DATA, "work", "cache", "rv_tmp_%d.wav" % k)
        sf.write(tmp, mono, F.SR, subtype="PCM_16")
        b, d = E.teacher_beats(tmp)
        g = constant_grid(b, d)
        if g is not None:
            b, d = g
            fit += 1
        save("rv_" + s["id"], F.features(mono), b, d, "beat_this grid" if g is not None else "beat_this")
        n += 1
        if n % 50 == 0:
            print("raveform", n, "constant grid", fit, flush=True)
    print("raveform", n, "constant grid", fit)


def do_more(k=0, n_workers=1):
    """library_more (extra tracks by the user's artists): offline Beat This!, constant grid when it fits."""
    import soundfile as sf
    n = fit = 0
    files = sorted(a for a in glob.glob(os.path.join(DATA, "songs", "library_more", "audio", "*.*"))
                   if a.endswith((".m4a", ".mp3", ".webm", ".opus")))
    for j, a in enumerate(files):
        if j % n_workers != k:
            continue
        tid = os.path.splitext(os.path.basename(a))[0]
        o = os.path.join(OUT, "lm_" + tid + ".npz")
        if os.path.exists(o) or os.path.exists(os.path.join(OUT, "lib_" + tid + ".npz")):
            continue
        try:
            mono = F.load_mono48(a)
        except Exception as e:
            print("skip", tid, e)
            continue
        tmp = os.path.join(DATA, "work", "cache", "lm_tmp_%d.wav" % k)
        sf.write(tmp, mono, F.SR, subtype="PCM_16")
        b, d = E.teacher_beats(tmp)
        if len(b) < 16:
            continue
        g = constant_grid(b, d)
        if g is not None:
            b, d = g
            fit += 1
        save("lm_" + tid, F.features(mono), b, d, "beat_this grid" if g is not None else "beat_this")
        n += 1
        if n % 50 == 0:
            print("more", n, "constant grid", fit, flush=True)
    print("more", n, "constant grid", fit)


# rekordbox's grids sit 12 ms before the beats as labelled here (onset alignment on
# 119 library tracks: rekordbox +14 ms to the low-band onset peak, Beat This! +2, EDM-CUE DJ grids +2).
# Not a decoder effect: WAV copies of 10 tracks get the same grid as the .m4a to the millisecond.
RB_SHIFT = {"m4a": 0.012, "mp3": 0.012, "wav": 0.012}


def do_rekordbox():
    """Replace lib_/lm_ beats with the rekordbox grid where rekordbox and Beat This! agree on tempo and phase.

    rekordbox's constant-tempo grid is tighter (onset-lag IQR 5 ms vs 10 ms) but it misreads some half-time
    tracks (86 BPM for 140) and a few phases, so it is only taken where the two independent analyses agree.
    The downbeat phase comes from Beat This!. Writes beat_data/rekordbox_fusion.json with every verdict.
    """
    sys.path.insert(0, HERE)
    from rekordbox_grids import OUT as RB, fmeasure
    fj = os.path.join(OUT, "rekordbox_fusion.json")
    old = json.load(open(fj)) if os.path.exists(fj) else {}
    rv = os.path.join(DATA, "groundtruth", "beat_review.json")
    review = json.load(open(rv)) if os.path.exists(rv) else {}
    excl = os.path.join(DATA, "training", "beat_data_excluded")  # unconfirmed tracks set aside for training
    labs = os.path.join(DATA, "groundtruth", "beat_review_labels")
    verdict = {}
    for g in sorted(glob.glob(os.path.join(RB, "*.json"))):
        tid = os.path.basename(g)[:-5]
        p = next((q for q in (os.path.join(dd, pre + tid + ".npz") for dd in (OUT, excl) for pre in ("lib_", "lm_"))
                  if os.path.exists(q)), None)
        if p is None:
            continue
        d = dict(np.load(p))
        lab = os.path.join(labs, tid + ".json")
        if os.path.exists(lab):  # beat_review.py v2: a grid the user picked (or one settled by folding)
            L = json.load(open(lab))
            save(os.path.basename(p)[:-4], d["x"], L["beats"], L["downbeats"], "review " + L["source"])
            verdict[tid] = "review " + L["source"]
            continue
        if str(d["src"]).startswith("review"):
            verdict[tid] = old.get(tid, "review")
            continue
        if str(d["src"]).startswith("rekordbox"):
            verdict[tid] = old.get(tid, "already")
            continue
        if review.get(tid) == "B" and os.path.dirname(p) == excl:  # heard: Beat This! is right, train on it again
            os.replace(p, os.path.join(OUT, os.path.basename(p)))
            verdict[tid] = "review B"
            continue
        r = json.load(open(g))
        rb = np.array(r["beats"]) + RB_SHIFT.get(r["path"].rsplit(".", 1)[-1].lower(), 0.0)
        bt = d["beats"].astype(float)
        ratio = np.median(np.diff(bt)) / np.median(np.diff(rb))
        f = fmeasure(bt, rb[(rb >= bt[0] - 0.1) & (rb <= bt[-1] + 0.1)])
        heard = review.get(tid)  # beat_review.py answers: A rekordbox right, B Beat This right, H/N neither
        if heard in ("B", "H", "N"):
            verdict[tid] = "review " + heard
            continue
        if heard != "A" and (r["bpm_changes"] > 0 or abs(ratio - 1) > 0.03 or f < 0.9):
            verdict[tid] = "disagree ratio %.2f F %.2f" % (ratio, f)
            continue
        downs = d["downs"].astype(float)
        if len(downs):
            idx = np.argmin(np.abs(rb[:, None] - downs[None, :]), 0)
            ph = int(np.bincount(idx % 4, minlength=4).argmax())
        else:
            ph = 0
        save(os.path.basename(p)[:-4], d["x"], rb, rb[ph::4], "rekordbox grid")
        verdict[tid] = "rekordbox F %.3f" % f
    json.dump(verdict, open(os.path.join(OUT, "rekordbox_fusion.json"), "w"), indent=0)
    v = list(verdict.values())
    print("rekordbox fusion:", sum(x.startswith("rekordbox") for x in v), "replaced,",
          sum(x.startswith("disagree") for x in v), "disagree,", sum(x == "already" for x in v), "already")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    what = sys.argv[1:] or ["library", "msx", "edmcue", "raveform"]
    if "library" in what:
        do_library()
    if "msx" in what:
        do_ref_set("ms_", "mshoxxdb", "")
    if "edmcue" in what:
        do_ref_set("ec_", "edmcue", "")
    if "raveform" in what:
        kn = [int(v) for v in what if v.isdigit()]
        do_raveform(*(kn or [0, 1]))
    if "more" in what:
        kn = [int(v) for v in what if v.isdigit()]
        do_more(*(kn or [0, 1]))
    if "rekordbox" in what:
        do_rekordbox()
