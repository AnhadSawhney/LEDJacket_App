"""Training data for the dedicated beat model: DATA/beat_data/<id>.npz with
  x      (n, 64) float16  engine input features (features.features), 100 fps
  beats  float32          beat times (s)
  downs  float32          downbeat times (s)
  src    str              where the beats come from

python beat_data.py [library] [edmcue] [msx] [raveform]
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
OUT = os.path.join(DATA, "beat_data")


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
    for p in glob.glob(os.path.join(DATA, "model_data", "*.npz")):
        tid = os.path.basename(p)[:-4]
        if tid.startswith(("yd_", "msx_")) or int(hashlib.md5(tid.encode()).hexdigest(), 16) % 10 == 0:
            continue
        o = os.path.join(OUT, "lib_" + tid + ".npz")
        if os.path.exists(o):
            continue
        T = os.path.join(DATA, "teacher", tid)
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
        tmp = os.path.join(DATA, "cache", "rv_tmp_%d.wav" % k)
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
