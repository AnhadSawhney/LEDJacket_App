"""Pick the songs whose djay Pro sections look wrong, worst first, for the section editor (section_review.py).

  python section_queue.py [--levels]     --levels first measures the loudness at every drop (slow, kept in djay/levels.json)

Reads djay/songs.json (sections merged from djay's cue points), writes groundtruth/section_queue.json.
"""
import glob
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
LEVELS = os.path.join(DATA, "analysis", "djay", "levels.json")


def songs():
    out = {}
    for k, s in json.load(open(os.path.join(DATA, "analysis", "djay", "songs.json"))).items():
        f = [lib_path(x) for x in s.get("files", []) if "/djay/in/library/" in x.replace("\\", "/")]
        f = [x for x in f if os.path.exists(x)]
        if f and s.get("bpm"):
            out[os.path.splitext(os.path.basename(f[0]))[0]] = dict(s, key_id=k, file=f[0])
    return out


def level(a):
    """Per drop: how loud its first 8 bars are against the song's middle level, and how much the bass jumps, in the song's spread."""
    t, bar, drops = a
    for d in ("beat_data", "beat_data_excluded"):
        for pre in ("lib_", "lm_"):
            p = os.path.join(DATA, "training", d, pre + t + ".npz")
            if os.path.exists(p):
                x = np.load(p)["x"].astype(np.float32)
                lo, al = x[:, :12].mean(1), x.mean(1)
                mean = lambda v, u, w: float(v[int(max(0, u) * 100):int(w * 100)].mean()) if len(v[int(max(0, u) * 100):int(w * 100)]) else 0.0
                sd = float(al.std()) + 1e-6
                return t, [[round((mean(al, u, u + 8 * bar) - float(np.median(al))) / sd, 2),
                            round((mean(lo, u, u + 8 * bar) - mean(lo, u - 4 * bar, u)) / sd, 2)] for u in drops]
    return t, None


def drops_of(s):
    return [t for t, n in s.get("sections", []) if n == "Drop"]


def main():
    S = songs()
    if "--levels" in sys.argv:
        with ProcessPoolExecutor(5) as P:
            L = dict(P.map(level, [(t, 240 / s["bpm"], drops_of(s)) for t, s in S.items() if drops_of(s)], chunksize=20))
        json.dump(L, open(LEVELS, "w"))
    L = json.load(open(LEVELS)) if os.path.exists(LEVELS) else {}
    his = {}
    for p in glob.glob(os.path.join(DATA, "groundtruth", "beat_review_labels", "*.json")):
        d = json.load(open(p)).get("drop")
        if d:
            his[os.path.basename(p)[:-5]] = d
    ab = {}
    for name in ("ab2.jsonl",):
        p = os.path.join(DATA, "analysis", "djay", name)
        if os.path.exists(p):
            for line in open(p):
                if line.endswith("\n"):
                    r = json.loads(line)
                    if "ab" in r:
                        ab[r["id"]] = [[x[0], x[2]] for x in r["ab"]]
    Q = []
    for t, s in S.items():
        sec, dr, bar, dur = s.get("sections") or [], drops_of(s), 240 / s["bpm"], s.get("duration") or 0
        if dur > 900 or dur < 45:  # mixes and clips have no single structure
            continue
        why, w = [], 0

        def add(text, weight):
            nonlocal w
            why.append(text)
            w += weight
        if t in his and (not dr or min(abs(his[t] - x) for x in dr) > 0.3):
            add("djay has no drop where you marked one", 100)
        if not sec:
            add("djay found no sections", 90)
        if len(dr) >= 5:
            add(f"{len(dr)} drops", 80)
        if sec and not dr:
            add("no drop found", 50)
        if len(sec) and len(sec) <= 3 and dur > 120:
            add(f"only {len(sec)} sections", 45)
        ts = [x for x, _ in sec]
        gap = np.diff(ts) / bar if len(ts) > 1 else np.array([99.0])
        if gap.min() < 1.9:
            add("a section shorter than 2 bars", 40)
        lv = L.get(t) or []
        # -0.4 flags 1 of the 87 drops Anhad confirmed; 0 would flag 31 of them.
        weak = [u for u, (a, b) in zip(dr, lv) if a < -0.4 and b < 0]
        if weak:
            add("drop at " + ", ".join(f"{int(u // 60)}:{int(u % 60):02d}" for u in weak) + " is quiet and the bass does not come in", 35 + 5 * len(weak))
        if not why:
            continue
        a = ab.get(s["key_id"])
        letters = [x[1] for x in a] if a and [round(x[0], 1) for x in a] == [round(x, 1) for x in ts] else None
        Q.append({"id": t, "rank": w, "reasons": why, "sections": sec, "letters": letters, "bpm": s["bpm"], "duration": dur, "file": s["file"],
                  "title": s.get("title"), "artist": s.get("artist"), "his_drop": his.get(t)})
    Q.sort(key=lambda x: (-x["rank"], x["id"]))
    out = os.path.join(DATA, "groundtruth", "section_queue.json")
    json.dump(Q, open(out + ".tmp", "w", encoding="utf-8"))
    os.replace(out + ".tmp", out)
    import collections
    c = collections.Counter("quiet drop" if "quiet" in r else "5+ drops" if r.endswith("drops") else "few sections" if r.startswith("only") else r for q in Q for r in q["reasons"])
    print(len(S), "songs,", len(Q), "in the queue,", sum(q["letters"] is not None for q in Q), "with letters;", dict(c))


if __name__ == "__main__":
    main()
