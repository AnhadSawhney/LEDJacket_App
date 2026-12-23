"""How often does the realtime engine know its place in the bar and in the 8-bar phrase?

  python phrase_engine.py <tension.ljslow> [songs per set] [workers]

Songs the tension net never trained on: Raveform's test songs (people marked the sections) and djay's validation songs.
Compares the bar and phrase counters the visuals read, and the beat tracker's own bar position (the net's input), with
the marks. The first 64 beats of each song don't count.
"""
import csv
import glob
import json
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "model"))
import tension_train as M  # noqa: E402
import tension_engine as E  # noqa: E402

LIB = os.environ.get("LJ_AUDIO", "D:/LEDJacket_Data/LEDJacket_music")


def audio(i):
    if i.startswith("rv_"):
        p = i[3:]
        while True:                                            # ids carry a segment number: rv_<youtube id>_2
            h = [q for q in glob.glob(LIB + "/groundtruth/raveform/audio/" + glob.escape(p) + ".*") if not q.endswith((".json", ".part"))]
            if h or "_" not in p:
                return h[0] if h else None
            p = p.rsplit("_", 1)[0]
    for d in ("library", "library_more"):
        h = glob.glob(LIB + "/songs/%s/audio/%s.*" % (d, i[3:]))
        if h:
            return h[0]


def run(t, model):
    p = audio(t["id"])
    if not p:
        return dict(id=t["id"], error="no audio")
    with tempfile.TemporaryDirectory() as td:
        wav, tc = os.path.join(td, "a.wav"), os.path.join(td, "t.csv")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", p, "-ac", "1", "-ar", "48000", wav], check=True)
        subprocess.run([E.EXE, wav] + E.ARGS + ["--tension", model, "--tension-csv", tc], capture_output=True, timeout=600)
        rows = list(csv.DictReader(open(tc)))
    col = lambda k: np.array([float(r[k]) for r in rows])  # noqa: E731
    bt, now, mine = t["beat_t"].astype(float), col("beat_time"), []
    P = np.median(np.diff(bt))
    for i in range(64, len(rows)):
        j = int(np.argmin(np.abs(bt - now[i])))
        if abs(bt[j] - now[i]) > 0.2 * P or t["bar"][j] < 0:
            continue
        # The row comes out when the beat ends, so the counters already show the next beat; o/f describe this one.
        own = int(np.argmax([float(rows[i]["f%d" % k]) for k in range(78, 82)]))
        b, q = int(rows[i]["beat_in_bar"]), int(rows[i]["bar_in_phrase"])
        now32 = (q * 4 + b - 1) % 32
        true = t["phrase"][j] * 4 + t["bar"][j] if t["phrase"][j] >= 0 else -1
        mine.append((own == t["bar"][j], now32 % 4 == t["bar"][j], now32 == true if true >= 0 else np.nan,
                     float(rows[i]["phrase_conf"]) > 0.6))
    return dict(id=t["id"], v=np.array(mine, float)) if len(mine) >= 32 else dict(id=t["id"], error="too few comparable beats")


def main():
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    w = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    for src, split in (("rv_", "test"), ("dj_", "val")):
        ts = [t for t in map(M.load, sorted(glob.glob(os.path.join(M.DATA, "training", "tension_data", src + "*.npz")))) if t["split"] == split]
        ts = random.Random(0).sample(ts, min(n, len(ts)))
        for t in ts:
            M.aux_labels(t, float(np.median(np.diff(t["beat_t"]))))

        def safe(t):
            try:
                return run(t, sys.argv[1])
            except Exception as e:
                return dict(id=t["id"], error=repr(e)[:200])

        with ThreadPoolExecutor(w) as ex:
            res = list(ex.map(safe, ts))
        ok = [np.nanmean(r["v"], 0) for r in res if "v" in r]
        m = np.nanmean(ok, 0) if ok else [float("nan")] * 4
        print(json.dumps(dict(set=src, songs=len(ok), skipped=len(res) - len(ok), tracker_bar=round(m[0], 3), engine_bar=round(m[1], 3),
                              engine_place_in_phrase=round(m[2], 3), sure=round(m[3], 3))), flush=True)
        for r in [r for r in res if "error" in r][:3]:
            print("  ", r)


if __name__ == "__main__":
    main()
