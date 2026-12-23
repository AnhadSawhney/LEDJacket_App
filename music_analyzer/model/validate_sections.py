"""Check the offline section labeller against human timed comments.

SoundCloud listeners pin comments to the moment they react to; comments that mention a
drop cluster just after real drops. For each track with teacher labels and comments:
  * offsets: comment time - nearest labelled drop start (shows the reaction delay)
  * precision: labelled drop starts with a drop comment in [-2, +10] s
  * recall: drop-comment clusters (>= 2 comments within 6 s) with a labelled drop start
    in [-10, +2] s of the cluster's first comment
python validate_sections.py [model_data dir]
"""
import glob
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_dataset import DATA  # noqa: E402

DROP_RE = re.compile(r"\bdrop|drops\b|dropped|bass drop|here it comes|wait for it", re.I)


def drop_comments(tid):
    p = os.path.join(DATA, "songs", "library", "comments", tid + ".json")
    if not os.path.exists(p):
        return None
    cs = json.load(open(p, encoding="utf-8"))
    return sorted(c["t"] for c in cs if c.get("t") is not None and ("drop" in c.get("kind", []) or DROP_RE.search(c.get("text", ""))))


def clusters(ts, gap=6.0, min_n=2):
    out, cur = [], []
    for t in ts:
        if cur and t - cur[-1] > gap:
            if len(cur) >= min_n:
                out.append(cur)
            cur = []
        cur.append(t)
    if len(cur) >= min_n:
        out.append(cur)
    return out


def main():
    md = sys.argv[1] if len(sys.argv) > 1 else os.path.join(DATA, "training", "model_data")
    offs, tp_p, n_p, tp_r, n_r, tracks = [], 0, 0, 0, 0, 0
    for f in sorted(glob.glob(os.path.join(md, "*.npz"))):
        tid = os.path.basename(f)[:-4]
        dc = drop_comments(tid)
        if not dc:
            continue
        try:
            d = np.load(f)
            ok = "drop_on" in d
        except Exception:
            continue
        if not ok:
            continue
        on = d["drop_on"]
        starts = (np.flatnonzero(np.diff(np.concatenate([[0], on])) > 0) + 1) / 100.0
        if not len(starts):
            continue
        tracks += 1
        for c in dc:
            k = np.argmin(np.abs(starts - c))
            offs.append(c - starts[k])
        for s in starts:
            n_p += 1
            tp_p += any(-2 <= c - s <= 10 for c in dc)
        for cl in clusters(dc):
            n_r += 1
            tp_r += any(-10 <= s - cl[0] <= 2 for s in starts)
    offs = np.array(offs)
    print(f"{tracks} tracks, {len(offs)} drop comments")
    if len(offs):
        near = offs[np.abs(offs) < 15]
        print("comment - drop offset: median %.2f s, IQR %.2f..%.2f, %.0f%% within 15 s" % (
            np.median(near), np.percentile(near, 25), np.percentile(near, 75), 100 * len(near) / len(offs)))
    print(f"labelled drops with a drop comment after them (precision): {tp_p}/{n_p} = {tp_p / max(n_p, 1):.2f}")
    print(f"comment clusters with a labelled drop (recall): {tp_r}/{n_r} = {tp_r / max(n_r, 1):.2f}")


if __name__ == "__main__":
    main()
