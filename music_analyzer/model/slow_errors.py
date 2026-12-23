"""Where the slow net's drop alarms land on the held-out Yadati tracks (false-alarm breakdown)."""
import collections
import glob
import json
import os
import sys

import numpy as np
import torch

import slow_train as S

torch.set_num_threads(2)
name = sys.argv[1] if len(sys.argv) > 1 else "slow_v0"
ck = torch.load(os.path.join(S.DATA, "models", name, "best.pt"), weights_only=False)
net = S.SlowNet(ck["n_in"], ck["hidden"])
net.load_state_dict(ck["state"])
net.eval()
lab = {}
for l in open(os.path.join(S.DATA, "groundtruth", "yadati", "labels.jsonl"), encoding="utf-8"):
    r = json.loads(l)
    lab["yd_" + str(r["id"])] = r
te = [t for t in (S.load(p) for p in glob.glob(os.path.join(S.DATA, "training", "slow_data", "yd_*.npz"))) if t["split"] == "test"]
ys = S.predict(net, te, "cpu")
cat, miss, offs = collections.Counter(), 0, []
for t, y in zip(te, ys):
    est = S.pick(1 / (1 + np.exp(-y[:, 6])), t["beat_t"], ck["thr"])
    ev = lab[t["id"]]["events"]
    drops = np.array([e["t"] for e in ev if e["type"] == "drop"])
    if not len(drops):
        cat["track has no labelled drop"] += len(est)
        continue
    for e in est:
        d = drops - e
        j = int(np.argmin(np.abs(d)))
        if abs(d[j]) <= 3:
            cat["hit"] += 1
            offs.append(-d[j])
        elif abs(d[j]) <= 8:
            cat["3-8 s early" if d[j] > 0 else "3-8 s late"] += 1
        else:
            near = [x["type"] for x in ev if abs(x["t"] - e) <= 4 and x["type"] != "drop"]
            cat["at " + near[0] if near else ("after last drop" if e > drops.max() else
                                              "before first drop" if e < drops.min() else "between drops")] += 1
    miss += sum(1 for d in drops if not len(est) or np.min(np.abs(est - d)) > 3)
print(json.dumps(dict(cat.most_common()), indent=1))
print("missed drops", miss, "of", sum(len([e for e in lab[t["id"]]["events"] if e["type"] == "drop"]) for t in te))
print("hit offset median %.2f s, quartiles %.2f .. %.2f" % (np.median(offs), *np.percentile(offs, [25, 75])))

# Measured step at each alarm: loudness and low-band level, 8 beats after minus 8 beats before.
step = collections.defaultdict(list)
for t, y in zip(te, ys):
    est = S.pick(1 / (1 + np.exp(-y[:, 6])), t["beat_t"], ck["thr"])
    drops = np.asarray(t["drops_s"], float)
    f, bt = t["feat"], t["beat_t"]

    def st(time):
        i = int(np.argmin(np.abs(bt - time)))
        if i < 8 or i + 8 > len(bt):
            return None
        return (40 * (f[i:i + 8, 65].mean() - f[i - 8:i, 65].mean()), f[i:i + 8, :10].mean() - f[i - 8:i, :10].mean())
    for e in est:
        k = "hit" if len(drops) and np.min(np.abs(drops - e)) <= 3 else "false alarm"
        s = st(e)
        if s:
            step[k].append(s)
    for d in drops:
        if not len(est) or np.min(np.abs(est - d)) > 3:
            s = st(d)
            if s:
                step["missed drop"].append(s)
for k, v in step.items():
    v = np.array(v)
    print(f"{k:12s} n={len(v):3d}  loudness step median {np.median(v[:,0]):+.1f} dB (quartiles {np.percentile(v[:,0],25):+.1f}..{np.percentile(v[:,0],75):+.1f}), "
          f"low-band step median {np.median(v[:,1]):+.2f}, share with loudness step > 2 dB: {np.mean(v[:,0]>2):.2f}")
