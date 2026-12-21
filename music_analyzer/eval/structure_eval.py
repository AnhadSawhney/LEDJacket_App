"""Score the engine's structure output (the slow net running live in C++, on the engine's
own beat tracker) against Raveform expert labels on the held-out fold.

python structure_eval.py <model.ljnet> <model.ljslow> [max_tracks] [fold] [music_offline --set args...]
Tune on fold 1, report on fold 0 (the slow net's held-out fold).
Per track: per-beat section accuracy, and drop / energy-entry F-measure (+-3 s) of the
engine's drop_fired / entry_fired events. Compare with slow_train.py's rv_* numbers, which
use the expert beat grid and offline features.
"""
import glob
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "model"))
import features as F  # noqa: E402
import slow_dataset as D  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
EXE = os.path.join(REPO, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")
RV = D.RV


def one(seg, ljnet, ljslow, extra=()):
    import mir_eval
    import soundfile as sf
    au = [a for a in glob.glob(os.path.join(RV, "audio", seg["id"] + ".*")) if not a.endswith(".part")]
    if not au:
        return None
    mono = F.load_mono48(au[0])
    if abs(len(mono) / F.SR - seg["duration"]) > 3.0:
        return None
    tmp = tempfile.mkdtemp()
    wav, out = os.path.join(tmp, "a.wav"), os.path.join(tmp, "s.csv")
    sf.write(wav, mono, F.SR, subtype="FLOAT")
    subprocess.run([EXE, wav, "--quiet", "--model", ljnet, "--structure", ljslow, "--structure-csv", out, *extra], check=True,
                   stdout=subprocess.DEVNULL)
    r = np.genfromtxt(out, delimiter=",", names=True, usecols=range(15))
    os.remove(wav)
    secs = seg["sections"]
    lab = np.full(len(r), -1)
    for sc in secs:
        m = (r["beat_time"] >= sc["start"]) & (r["beat_time"] < sc["end"])
        lab[m] = D.RV_SEC.get(sc["name"], -1)
    ok = lab >= 0
    acc = float((r["section"][ok] == lab[ok]).mean()) if ok.any() else np.nan
    entries = np.array([sc["start"] for sc in secs if sc["name"] == "drop"])
    drops = np.array([sc["start"] for i, sc in enumerate(secs) if sc["name"] == "drop" and i and secs[i - 1]["name"] == "buildup"])
    est_d = r["beat_time"][r["drop_fired"] > 0]
    est_e = r["beat_time"][r["entry_fired"] > 0]
    fd = mir_eval.onset.f_measure(drops, est_d, window=3.0) if len(drops) else None
    fe = mir_eval.onset.f_measure(entries, est_e, window=3.0) if len(entries) else None
    return dict(id=seg["id"], acc=acc, n=int(ok.sum()), drop=fd, entry=fe)


def main(ljnet, ljslow, max_tracks=60, fold=0, *extra):
    segs = [s for s in json.load(open(os.path.join(RV, "raveform", "structures", "segments.json"), encoding="utf-8")) if s["fold"] == int(fold)]
    segs = segs[:int(max_tracks)]
    with ThreadPoolExecutor(4) as ex:
        res = [x for x in ex.map(lambda s: one(s, ljnet, ljslow, extra), segs) if x]
    acc = np.nansum([x["acc"] * x["n"] for x in res]) / sum(x["n"] for x in res)
    d = np.array([x["drop"] for x in res if x["drop"] is not None])
    e = np.array([x["entry"] for x in res if x["entry"] is not None])
    print(json.dumps(dict(tracks=len(res), section_acc=round(float(acc), 3),
                          drop=dict(zip("fpr", np.round(d.mean(0), 3).tolist())) if len(d) else None, n_drop_tracks=len(d),
                          entry=dict(zip("fpr", np.round(e.mean(0), 3).tolist())) if len(e) else None)))


if __name__ == "__main__":
    main(*sys.argv[1:])
