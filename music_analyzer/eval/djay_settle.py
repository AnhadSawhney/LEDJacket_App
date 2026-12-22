"""Settle disputed beat grids with djay Pro as the third opinion.

  python djay_settle.py            # settle every unanswered song where djay clearly backs one grid
  python djay_settle.py --undo     # take all of them back

A song is settled when djay's grid matches rekordbox's (A) or Beat This!'s (B) on the beats and on the downbeats
(F-measure 0.9 at 50 ms, both). On 74 songs Anhad had answered, that rule gave his beats 71 times and his beats and
downbeats 65 times. Songs he answered are never touched.

Writes groundtruth/djay_settled.json (which grid, how well it matched) and groundtruth/beat_review_labels/<id>.json with
source "djay_settled". beat_review.py leaves these songs out of its list.
"""
import collections
import json
import os
import sys

import numpy as np

import beat_review as br
import section_queue
import section_review

RECORD = br.SETTLED
MIN = 0.9


def undo():
    rec = json.load(open(RECORD)) if os.path.exists(RECORD) else {}
    n = 0
    for t in rec:
        fp = os.path.join(br.LAB, t + ".json")
        if os.path.exists(fp) and json.load(open(fp)).get("source") == "djay_settled":
            os.remove(fp)
            n += 1
    if os.path.exists(RECORD):
        os.remove(RECORD)
    print("took back", n, "of", len(rec))


def djay_grid(t, s):
    fp = os.path.join(section_review.GRIDS, t + ".json")
    if os.path.exists(fp):  # djay's own exported grid
        g = json.load(open(fp))
        b, d, bpm = np.array(g["beats"]), np.array(g["downbeats"]), br.bpm_of(np.array(g["beats"]))
    else:
        bpm = s["bpm"]
        b, d = section_review.grid_from_sections([x for x, _ in s["sections"]], bpm, s.get("duration") or 200)
    k = br.fold_bpm(bpm)[1]
    return br.fold_grid(b, d, k) if abs(k - 1) > 1e-6 else (b, d)


def main():
    songs, web, ans = section_queue.songs(), br.load_web(), br.answers()
    rec = json.load(open(RECORD)) if os.path.exists(RECORD) else {}
    c = collections.Counter()
    for t in br.get_items():
        if t in ans or t in rec:
            c["answered" if t in ans else "settled before"] += 1
            continue
        r = br.resolve(t, web)
        if r["status"] == "auto":
            continue
        fp = os.path.join(br.LAB, t + ".json")
        s = songs.get(t)
        if not s or not s.get("sections"):
            c["no djay sections"] += 1
            continue
        b, d = djay_grid(t, s)
        if os.path.exists(fp):  # labelled automatically before: keep that label, only stop asking if djay agrees with it
            old = json.load(open(fp))
            f, fd = br.fmeasure(old["beats"], b), br.fmeasure(old["downbeats"], d)
            ok = f >= MIN and fd >= MIN
            if ok:
                rec[t] = {"grid": "kept", "beats": round(f, 3), "downbeats": round(fd, 3), "status": r["status"]}
            c["old label confirmed" if ok else "still open"] += 1
            continue
        got = None
        for g in "AB":
            if len(r[g]) and len(r[g + "d"]):
                f, fd = br.fmeasure(r[g], b), br.fmeasure(r[g + "d"], d)
                if f >= MIN and fd >= MIN and (got is None or f + fd > got[1] + got[2]):
                    got = (g, f, fd)
        if got is None:
            c["still open"] += 1
            continue
        g, f, fd = got
        with open(fp, "w") as o:
            json.dump({"beats": np.round(r[g], 4).tolist(), "downbeats": np.round(r[g + "d"], 4).tolist(),
                       "bpm": r["fa"] if g == "A" else r["fb"], "source": "djay_settled", "grid": g}, o)
        rec[t] = {"grid": g, "beats": round(f, 3), "downbeats": round(fd, 3), "status": r["status"]}
        c["settled with " + ("rekordbox" if g == "A" else "Beat This!")] += 1
    with open(RECORD + ".tmp", "w") as o:
        json.dump(rec, o, indent=0)
    os.replace(RECORD + ".tmp", RECORD)
    print(dict(c), "| settled in all:", len(rec))


if __name__ == "__main__":
    undo() if "--undo" in sys.argv else main()
