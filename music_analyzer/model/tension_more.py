"""Tension features for library songs that only djay has analysed (no teacher labels, so tension_data.py skips them).

Writes feat + beat_t per beat, on djay's grid to training/tension_feats and on the realtime engine's beats to
training/tension_feats_eng. tension_djay.py then turns both into dj_ training files. Resumable.

python tension_more.py <any tension.ljslow> [workers]
"""
import glob
import json
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tension_data as T  # noqa: E402
import tension_djay as J  # noqa: E402
import tension_engine_data as E  # noqa: E402

DATA = T.B.DATA
GRIDS = os.path.join(DATA, "analysis", "djay", "grids")
CLEAN, ENG = os.path.join(DATA, "training", "tension_feats"), os.path.join(DATA, "training", "tension_feats_eng")


def write(folder, tid, feat, bt):
    tmp = os.path.join(folder, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, feat=feat.astype(np.float32), beat_t=np.asarray(bt, np.float32))
    with zipfile.ZipFile(tmp) as z:                            # the external drive has garbled files without any error
        if z.testzip():
            raise OSError("damaged while writing")
    os.replace(tmp, os.path.join(folder, tid + ".npz"))


def clean(a):
    tid, path = a
    try:
        g = json.load(open(os.path.join(GRIDS, tid + ".json")))
        feat, bt = T.review_features(path, g["beats"], g.get("downbeats") or [])
        write(CLEAN, tid, feat, bt)
    except Exception as e:
        return tid + " " + repr(e)[:160]


def engine(a):
    tid, path = a
    try:
        t, feat = E.engine_rows(path, sys.argv[1])
        if len(t) < 32:
            return tid + " too few beats"
        write(ENG, tid, feat, t)
    except Exception as e:
        return tid + " " + repr(e)[:160]


def main():
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    for d in (CLEAN, ENG):
        os.makedirs(d, exist_ok=True)
    audio = {}
    for p in glob.glob(os.path.join(DATA, "songs", "library*", "audio", "*.*")):
        if not p.endswith(".part"):
            audio.setdefault(os.path.splitext(os.path.basename(p))[0], p)
    have = {os.path.basename(p)[:-4].split("_", 1)[-1] for p in glob.glob(os.path.join(T.OUT, "*.npz"))}
    reviewed = set(json.load(open(os.path.join(T.GT, "beat_review_v2.json"))))
    ids = [i for i in J.sections() if i in audio and i not in have and i not in reviewed]
    print(len(ids), "songs", flush=True)

    def todo(folder):
        return [(i, audio[i]) for i in ids if not os.path.exists(os.path.join(folder, i + ".npz"))]

    with ThreadPoolExecutor(workers) as ex:
        bad = [r for r in ex.map(engine, todo(ENG)) if r]
    print("engine beats done, problems", len(bad), bad[:3], flush=True)
    with Pool(workers) as p:
        bad = [r for r in p.imap_unordered(clean, todo(CLEAN), chunksize=4) if r]
    print("djay beats done, problems", len(bad), bad[:3], flush=True)


if __name__ == "__main__":
    main()
