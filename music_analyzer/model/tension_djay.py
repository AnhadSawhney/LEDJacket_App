"""Library songs for the tension net with djay Pro's sections as labels.

tension_data.py and tension_pseudo.py mark library songs by rule or by an earlier net. djay's drops agree better with
Anhad's own marks, so every library song djay analysed gets a copy named dj_<id> with the same features and djay's
drops, section changes and build-ups. The trainer then uses that copy in place of <id> and pl_<id>, which stay on disk.
Songs Anhad reviewed (an_) keep his marks and are never copied. Works on both the clean and the engine's beats.

python tension_djay.py            (rebuilds every dj_ file)
"""
import collections
import glob
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tension_data as T  # noqa: E402

SECTIONS = os.path.abspath(os.path.join(HERE, "..", "..", "..", "music_data", "structure", "djay_sections.jsonl"))
CLASS = {"Intro": 1, "Buildup": 2, "Drop": 3, "Break": 4, "Breakdown": 4, "Outro": 5}   # the rest has no counterpart
WEIGHT = 0.7


def build(src, dst, secs):
    d = np.load(src, allow_pickle=True)
    bt = d["beat_t"].astype(float)
    n = len(bt)
    period = float(np.median(np.diff(bt)))
    sec = np.full(n, -100, np.int64)
    for i, (t, name, _) in enumerate(secs):
        end = secs[i + 1][0] if i + 1 < len(secs) else 1e9
        sec[(bt >= t - period / 2) & (bt < end - period / 2)] = CLASS.get(name, -100)
    starts = [(t, name) for i, (t, name, _) in enumerate(secs) if i and name != secs[i - 1][1]]
    drop_t = [t for t, name in starts if name == "Drop"]
    # A chorus is sometimes what a listener calls the drop, so nothing is claimed there or in the countdown into it.
    maybe_t = [t for t, name in starts if name == "Chorus"]
    di, ri, mi = (T.nearest(bt, x, period) for x in (drop_t, [t for t, _ in starts], maybe_t))
    ones = np.ones(n, np.float32)
    m = dict(drop=ones.copy(), rel=ones.copy(), ttd=ones.copy(), ttr=ones.copy(), build=(sec > 0).astype(np.float32))
    for j in mi:
        m["drop"][max(0, j - 1):j + 2] = 0
        prev = max([k for k in di + mi if k < j], default=-1)
        m["ttd"][prev + 1:j + 1] = 0
    # An event without a beat (the engine's tracker was not locked yet) leaves its countdown unknown.
    for key, ts in (("ttd", drop_t), ("ttr", [t for t, _ in starts])):
        for t in ts:
            if np.abs(bt - t).min() > period:
                m[key][bt <= t] = 0
    np_out = dst + ".partial"
    with open(np_out, "wb") as fh:
        np.savez_compressed(fh, feat=d["feat"], beat_t=d["beat_t"], section=sec, drop=T.marks(n, di), rel=T.marks(n, ri),
                            build=(sec == 2).astype(np.float32), ttd=T.to_go(n, di), ttr=T.to_go(n, ri),
                            weight=np.float32(WEIGHT), split="train", drops_s=np.asarray(drop_t, np.float32),
                            **{"m_" + k: v for k, v in m.items()})
    os.replace(np_out, dst + ".npz")
    off = [float(np.abs(bt - t).min() / period) for t in drop_t]
    return len(drop_t), len(di), off


def sections():
    """id -> djay's sections, for every song it cut into more than one."""
    rows = [json.loads(line) for line in open(SECTIONS, encoding="utf-8")]
    return {s["id"]: s["sections"] for s in rows if len(s["sections"]) > 1}


def main():
    djay = sections()
    for folder in (T.OUT, T.OUT + "_eng"):
        have = {os.path.basename(p)[:-4] for p in glob.glob(os.path.join(folder, "*.npz"))}
        mine = {i[3:] for i in have if i.startswith("an_")}
        # Songs only djay knows: tension_more.py has their features.
        more = folder.replace("tension_data", "tension_feats")
        jobs = {k: p for p in glob.glob(os.path.join(more, "*.npz")) for k in [os.path.basename(p)[:-4]] if k in djay and k not in mine}
        for i in sorted(have):
            tid = i[3:] if i.startswith("pl_") else i
            if tid in djay and tid not in mine:
                jobs[tid] = os.path.join(folder, i + ".npz")
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(lambda k: build(jobs[k], os.path.join(folder, "dj_" + k), djay[k]), jobs))
        off = np.array([o for r in res for o in r[2]] or [0])
        kinds = collections.Counter(i[:3] if i[:3] in ("an_", "rv_", "yd_", "ec_", "pl_") else "plain" for i in have if not i.startswith("dj_"))
        print(os.path.basename(folder), dict(kinds), "| with djay's marks:", len(jobs), "songs,", sum(r[1] for r in res), "of",
              sum(r[0] for r in res), "drops on a beat, songs without a drop", sum(not r[0] for r in res),
              "| distance to the beat, median %.2f, 90%% within %.2f beats" % (np.median(off), np.percentile(off, 90)), flush=True)


if __name__ == "__main__":
    main()
