"""The tension net's training data as the realtime engine sees it.

tension_data.py puts every track on its labelled beat grid. In the jacket the beats come
from the engine's own tracker: a little early or late, sometimes on the wrong bar phase,
now and then at half or double tempo. A net trained only on clean grids loses a lot there
(eval/tension_engine.py). This script runs music_offline on every track of tension_data,
takes the per-beat feature rows the engine really computed, and moves the labels onto those
beats by time. Output: DATA/tension_data_eng/<id>.npz, same layout as tension_data.

python tension_engine_data.py <any tension.ljslow> [workers]     (resumable)
"""
import csv
import glob
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import slow_dataset as S  # noqa: E402
import tension_data as T  # noqa: E402

DATA = T.B.DATA
SRC = T.OUT
OUT = os.path.join(DATA, "training", "tension_data_eng")
APP = os.path.abspath(os.path.join(HERE, "..", ".."))
EXE = os.path.join(APP, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")
ARGS = ["--quiet", "--model", os.path.join(DATA, "models", "v2", "mid.ljnet"),
        "--beat-model", os.path.join(DATA, "models", "beat_v3b", "beat.ljnet")]


def audio_paths():
    """id -> audio file, for every source."""
    out = {}
    for seg in json.load(open(os.path.join(S.RV, "raveform", "structures", "segments.json"), encoding="utf-8")):
        au = [a for a in glob.glob(os.path.join(S.RV, "audio", seg["id"] + ".*")) if not a.endswith(".part")]
        if au:
            out[S.rv_id(seg)] = au[0]
    for line in open(os.path.join(T.GT, "yadati", "labels.jsonl"), encoding="utf-8"):
        r = json.loads(line)
        out["yd_" + str(r["id"])] = T.B.lib_path(r["path"])
    for p in glob.glob(os.path.join(DATA, "songs", "library", "audio", "*.*")):
        tid = os.path.splitext(os.path.basename(p))[0]
        if not p.endswith(".part"):
            out.setdefault(tid, p)
    for p in glob.glob(os.path.join(T.GT, "rekordbox_grids", "*.json")):
        tid = os.path.basename(p)[:-5]
        for pre in ("an_", "pl_"):
            if os.path.exists(os.path.join(SRC, pre + tid + ".npz")):
                out[pre + tid] = T.B.lib_path(json.load(open(p))["path"])
    return out


def engine_rows(path, ljslow):
    with tempfile.TemporaryDirectory() as td:
        wav, tc = os.path.join(td, "a.wav"), os.path.join(td, "t.csv")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "48000", wav], check=True)
        subprocess.run([EXE, wav] + ARGS + ["--tension", ljslow, "--tension-csv", tc], capture_output=True, timeout=900)
        with open(tc) as fh:
            rd = csv.reader(fh)
            head = next(rd)
            f0 = head.index("f0")
            rows = [r for r in rd]
    t = np.array([float(r[0]) for r in rows])
    feat = np.array([[float(v) for v in r[f0:f0 + S.N_FEAT]] for r in rows], np.float32)
    return t, feat


def build(tid, path, ljslow):
    d = np.load(os.path.join(SRC, tid + ".npz"), allow_pickle=True)
    t, feat = engine_rows(path, ljslow)
    n = len(t)
    if n < 32:
        return "too few beats"
    bt = d["beat_t"]
    near = np.clip(np.searchsorted(bt, t), 1, len(bt) - 1)
    near = np.where(np.abs(bt[near - 1] - t) <= np.abs(bt[near] - t), near - 1, near)   # nearest labelled beat
    period = float(np.median(np.diff(t)))
    inside = (t >= bt[0] - period) & (t <= bt[-1] + period)

    def events(key):
        idx = []
        for ti in bt[d[key] >= 1.0]:
            j = int(np.argmin(np.abs(t - ti)))
            if abs(t[j] - ti) <= period:
                idx.append(j)
        return sorted(set(idx))

    di, ri = events("drop"), events("rel")
    m = {k: (d[k][near] * inside).astype(np.float32) for k in ("m_drop", "m_rel", "m_build", "m_ttd", "m_ttr")}
    # A labelled event the engine has no beat for (tracker not locked yet) leaves its countdown unknown.
    for key, mk in (("drop", "m_ttd"), ("rel", "m_ttr")):
        lost = [ti for ti in bt[d[key] >= 1.0] if np.abs(t - ti).min() > period]
        for ti in lost:
            m[mk][t <= ti] = 0.0
    sec = np.where(inside, d["section"][near], -100)
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(
            fh, feat=feat, beat_t=t.astype(np.float32), section=sec.astype(np.int64),
            drop=T.marks(n, di), rel=T.marks(n, ri), build=(d["build"][near] * inside).astype(np.float32),
            ttd=T.to_go(n, di), ttr=T.to_go(n, ri), weight=d["weight"], split=d["split"], drops_s=d["drops_s"], **m)
    os.replace(tmp, os.path.join(OUT, tid + ".npz"))
    return n


def main():
    ljslow = sys.argv[1]
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    paths = audio_paths()
    ids = [os.path.basename(p)[:-4] for p in sorted(glob.glob(os.path.join(SRC, "*.npz")))]
    # Anhad's songs first, then the rest shuffled so every source fills in evenly. A library song the
    # look-ahead teacher has marked (pl_) is done once, with those marks.
    pl = {i[3:] for i in ids if i.startswith("pl_")}
    rest = [i for i in ids if not i.startswith("an_") and i not in pl]
    np.random.RandomState(0).shuffle(rest)
    ids = [i for i in ids if i.startswith("an_")] + rest
    todo = [i for i in ids if not os.path.exists(os.path.join(OUT, i + ".npz"))]
    print(len(ids), "tracks,", len(todo), "to do,", sum(i not in paths for i in todo), "without audio", flush=True)
    todo = [i for i in todo if i in paths]

    def job(tid):
        try:
            return tid, build(tid, paths[tid], ljslow)
        except Exception as e:
            return tid, "FAILED " + repr(e)[:160]

    bad = 0
    with ThreadPoolExecutor(workers) as ex:
        for k, (tid, res) in enumerate(ex.map(job, todo)):
            if not isinstance(res, (int, np.integer)):
                bad += 1
                print(tid, res, flush=True)
            if k % 25 == 24:
                print(k + 1, "of", len(todo), "problems", bad, flush=True)
    print("done", len(todo), "problems", bad, flush=True)


if __name__ == "__main__":
    main()
