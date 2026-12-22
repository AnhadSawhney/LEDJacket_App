"""Blind spot check of the grids that djay_settle.py settled. Served by beat_review.py at /check.

  python djay_check.py [n]     # draw n random songs (20) from those settled in favour of rekordbox

The page shows the two grids as A and B in a random order, without saying whose they are or which one was accepted.
The sample and the accepted labels are kept in groundtruth/djay_check.json, so each answer can be compared with them.
Answers are saved like any other review answer.
"""
import json
import os
import random
import sys

import beat_review as br

SAMPLE = os.path.join(br.DATA, "groundtruth", "djay_check.json")


def sample():
    return json.load(open(SAMPLE)) if os.path.exists(SAMPLE) else {}


def flip(g, swapped):
    return {"A": "B", "B": "A"}.get(g, g) if swapped else g


def listing():
    s, a = sample(), br.answers()
    return {"items": list(s), "status": {t: "check" for t in s}, "auto": 0,
            "answers": {t: dict(a[t], grid=flip(a[t].get("grid"), s[t]["swap"])) for t in s if t in a}}


def blind(tid, r):
    """The track's data with the grids possibly swapped and everything that gives them away removed."""
    if sample()[tid]["swap"]:
        r = dict(r, A=r["B"], B=r["A"], Ad=r["Bd"], Bd=r["Ad"], fa=r["fb"], fb=r["fa"])
    return dict(r, rawA=0, rawB=0, web={}, status="check", agree=[], why="")


def unblind(r):
    """An answer from the check page, turned back into the real A and B."""
    s = sample().get(r.get("id"))
    if s and s["swap"]:
        r["grid"] = flip(r.get("grid"), True)
    if r.get("labels") and r.get("grid") in ("A", "B"):
        r["labels"]["source"] = "rekordbox" if r["grid"] == "A" else "beat_this"
    r["status"] = "check"
    return r


def result():
    a, out = br.answers(), []
    for t, s in sample().items():
        if t not in a or a[t].get("status") != "check":
            continue
        fp = os.path.join(br.LAB, t + ".json")
        if a[t].get("grid") not in ("A", "B") or not os.path.exists(fp):
            out.append({"id": t, "grid": None})
            continue
        L = json.load(open(fp))
        out.append({"id": t, "grid": a[t]["grid"], "beats": round(br.fmeasure(L["beats"], s["beats"]), 3),
                    "bars": round(br.fmeasure(L["downbeats"], s["downbeats"]), 3)})
    k = [x for x in out if x["grid"]]
    return {"n": len(sample()), "done": len(out), "unclear": len(out) - len(k), "rekordbox": sum(x["grid"] == "A" for x in k),
            "beats": sum(x["beats"] >= 0.9 for x in k), "both": sum(x["beats"] >= 0.9 and x["bars"] >= 0.9 for x in k), "songs": out}


def main():
    if sample():
        sys.exit("a sample exists already: " + SAMPLE)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    rec, a = json.load(open(br.SETTLED)), br.answers()
    pool = sorted(t for t, r in rec.items() if r["grid"] == "A" and t not in a)
    rng = random.Random(20261222)
    out = {}
    for t in rng.sample(pool, n):
        L = json.load(open(os.path.join(br.LAB, t + ".json")))
        out[t] = {"swap": rng.random() < 0.5, "beats": L["beats"], "downbeats": L["downbeats"]}
    json.dump(out, open(SAMPLE, "w"))
    print(n, "of", len(pool), "songs drawn;", sum(x["swap"] for x in out.values()), "swapped")


if __name__ == "__main__":
    main()
