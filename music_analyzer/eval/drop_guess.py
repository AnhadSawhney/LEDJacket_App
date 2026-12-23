"""Drop-start guesses for the beat review tool, from the realtime engine's structure net.

  python drop_guess.py [check N] [workers W]

Runs music_offline (fast net + beat model + structure net) on each disputed track and keeps the times where
the section turns to "drop", strongest first in time order. Writes groundtruth/drop_guess.json:
  {id: {"drops": [s, ...], "p": [max p_drop, ...]}}
"check N" instead runs N tracks that have teacher drop labels and reports how often the first guess is
within one bar of a labelled drop. Resumable.
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
APP = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXE = os.path.join(APP, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")
ARGS = ["--quiet", "--model", os.path.join(DATA, "models", "v2", "mid.ljnet"),
        "--beat-model", os.path.join(DATA, "models", "beat_v3b", "beat.ljnet"),
        "--structure", os.path.join(DATA, "models", "slow_v5", "structure.ljslow")]
OUT = os.path.join(DATA, "groundtruth", "drop_guess.json")
RB = os.path.join(DATA, "groundtruth", "rekordbox_grids")


def run(tid):
    path = lib_path(json.load(open(os.path.join(RB, tid + ".json")))["path"])
    with tempfile.TemporaryDirectory() as td:
        wav, sc = os.path.join(td, "a.wav"), os.path.join(td, "s.csv")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "48000", wav], check=True)
        subprocess.run([EXE, wav] + ARGS + ["--structure-csv", sc], capture_output=True, timeout=600)
        rows = list(csv.DictReader(open(sc)))
    t = np.array([float(r["beat_time"]) for r in rows])
    sec = np.array([r["section"] for r in rows])
    pd = np.array([float(r["p_drop"]) for r in rows])
    is_drop = np.array([s in ("drop", "3") for s in sec])
    starts = [i for i in range(1, len(t)) if is_drop[i] and not is_drop[i - 1]]
    segs = []
    for i in starts:
        j = i
        while j < len(t) and is_drop[j]:
            j += 1
        if t[min(j, len(t) - 1)] - t[i] >= 8:  # ignore blips shorter than about 4 bars
            segs.append((float(t[i]), float(pd[i:j].max())))
    return {"drops": [round(s, 3) for s, _ in segs], "p": [round(p, 3) for _, p in segs]}


def safe(tid):
    try:
        return run(tid)
    except Exception as e:
        return {"drops": [], "p": [], "error": str(e)[:200]}


def main():
    workers = int(sys.argv[sys.argv.index("workers") + 1]) if "workers" in sys.argv else 4
    db = json.load(open(OUT)) if os.path.exists(OUT) else {}
    if "check" in sys.argv:
        n = int(sys.argv[sys.argv.index("check") + 1])
        ids = []
        for f in sorted(os.listdir(os.path.join(DATA, "training", "slow_data"))):
            tid = f[:-4]
            if os.path.exists(os.path.join(RB, tid + ".json")) and len(np.load(os.path.join(DATA, "training", "slow_data", f))["drops_s"]):
                ids.append(tid)
            if len(ids) == n:
                break
        with ThreadPoolExecutor(workers) as ex:
            res = dict(zip(ids, ex.map(safe, ids)))
        hit = first = anyh = m = 0
        for tid, r in res.items():
            td = np.load(os.path.join(DATA, "training", "slow_data", tid + ".npz"))["drops_s"]
            if not r["drops"]:
                m += 1
                continue
            hit += np.min(np.abs(td - r["drops"][0])) < 1.0
            first += abs(td[0] - r["drops"][0]) < 1.0
            anyh += any(np.min(np.abs(td - x)) < 1.0 for x in r["drops"][:3])
        n = len(res)
        print(f"{n} tracks: first guess is a drop {hit/n:.2f}, is the first drop {first/n:.2f}, "
              f"any of 3 {anyh/n:.2f}, no guess {m/n:.2f}", flush=True)
        return
    fusion = json.load(open(os.path.join(DATA, "training", "beat_data", "rekordbox_fusion.json")))
    ids = [t for t, v in fusion.items() if (v.startswith("disagree") or v.startswith("review")) and t not in db
           and not os.path.exists(os.path.join(DATA, "training", "slow_data", t + ".npz"))]
    print(len(ids), "tracks to run", flush=True)
    done = 0
    with ThreadPoolExecutor(workers) as ex:
        for tid, r in zip(ids, ex.map(safe, ids)):
            db[tid] = r
            done += 1
            if done % 25 == 0:
                json.dump(db, open(OUT, "w"))
                print(done, "of", len(ids), flush=True)
    json.dump(db, open(OUT, "w"))
    print("done", len(db), flush=True)


if __name__ == "__main__":
    main()
