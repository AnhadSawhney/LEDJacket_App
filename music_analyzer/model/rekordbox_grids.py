"""Read rekordbox beat grids for tracks under the data dir and save them as beat truth.

rekordbox analyses tracks we import (File > Import > Import Folder) and stores the grid in its
ANLZ .DAT files (PQTZ tag). This reads the database read-only through pyrekordbox and writes
DATA/groundtruth/rekordbox_grids/<id>.json = {bpm, beats, downbeats, path}.

  python rekordbox_grids.py export          # write JSONs for every analysed track
  python rekordbox_grids.py compare         # agreement with the Beat This labels in beat_data/lib_*.npz
"""
import glob
import json
import logging
import os
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
OUT = os.path.join(DATA, "groundtruth", "rekordbox_grids")


def export():
    from pyrekordbox import Rekordbox6Database
    db = Rekordbox6Database()
    os.makedirs(OUT, exist_ok=True)
    n = skipped = 0
    for c in db.get_content():
        p = (c.FolderPath or "").replace("\\", "/")
        if "LEDJacket_music" not in p:
            continue
        try:
            a = db.read_anlz_file(c, "DAT")
            t = a.get_tag("PQTZ") if a is not None else None
        except Exception:
            t = None
        if t is None:
            skipped += 1
            continue
        num, bpm, tm = t.get()
        tm = np.asarray(tm, float)
        num = np.asarray(num)
        if len(tm) < 16:
            skipped += 1
            continue
        tid = os.path.splitext(os.path.basename(p))[0]
        if not p.lower().endswith((".m4a", ".mp3")):
            tid += "_" + p.rsplit(".", 1)[-1].lower()  # e.g. the WAV timing-check copies
        json.dump({"path": p, "bpm": float(np.median(bpm)), "bpm_changes": int(np.sum(np.diff(bpm) != 0)),
                   "beats": tm.round(4).tolist(), "downbeats": tm[num == 1].round(4).tolist()},
                  open(os.path.join(OUT, tid + ".json"), "w"))
        n += 1
    print("wrote", n, "grids to", OUT, "| not analysed yet:", skipped)


def fmeasure(ref, est, win=0.07):
    if len(ref) == 0 or len(est) == 0:
        return 0.0
    j = np.clip(np.searchsorted(est, ref), 1, len(est) - 1)
    d = np.minimum(np.abs(est[j] - ref), np.abs(est[j - 1] - ref))
    hit = np.sum(d <= win)
    return 2 * hit / (len(ref) + len(est))


def compare():
    rows = []
    for f in sorted(glob.glob(os.path.join(OUT, "*.json"))):
        tid = os.path.basename(f)[:-5]
        lib = os.path.join(DATA, "training", "beat_data", "lib_" + tid + ".npz")
        if not os.path.exists(lib):
            continue
        g = json.load(open(f))
        rb = np.array(g["beats"])
        bt = np.load(lib)["beats"].astype(float)
        if len(bt) < 16:
            continue
        lo, hi = max(rb[0], bt[0]), min(rb[-1], bt[-1])
        rbi, bti = rb[(rb >= lo) & (rb <= hi)], bt[(bt >= lo) & (bt <= hi)]
        ratio = (np.median(np.diff(bti)) / np.median(np.diff(rbi)))
        j = np.clip(np.searchsorted(rbi, bti), 1, len(rbi) - 1)
        d = np.where(np.abs(rbi[j] - bti) < np.abs(rbi[j - 1] - bti), rbi[j] - bti, rbi[j - 1] - bti)
        rows.append((tid, g["bpm"], ratio, fmeasure(bti, rbi), fmeasure(bti, rbi, 0.025), np.median(d) * 1000))
    if not rows:
        print("no overlap yet")
        return
    r = np.array([x[1:] for x in rows], float)
    same = np.abs(r[:, 1] - 1) < 0.03
    print(f"{len(rows)} tracks | same tempo {same.mean():.2f}, double/half {np.mean(np.abs(r[:, 1] - 2) < 0.06) + np.mean(np.abs(r[:, 1] - 0.5) < 0.03):.2f}")
    print(f"F(70ms) median {np.median(r[:, 2]):.3f} mean {r[:, 2].mean():.3f} | F(25ms) median {np.median(r[:, 3]):.3f}"
          f" | offset rb-beatthis median {np.median(r[same, 4]):+.1f} ms (IQR {np.percentile(r[same, 4], 25):+.1f}..{np.percentile(r[same, 4], 75):+.1f})")
    bad = sorted(rows, key=lambda x: x[3])[:8]
    for x in bad:
        print("  low:", x[0], "rb bpm %.1f ratio %.2f F %.2f off %+.0f ms" % (x[1], x[2], x[3], x[5]))


if __name__ == "__main__":
    {"export": export, "compare": compare}[sys.argv[1] if len(sys.argv) > 1 else "export"]()
