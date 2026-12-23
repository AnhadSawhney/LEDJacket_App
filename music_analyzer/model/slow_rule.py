"""Event-logic test: a drop = model alarm AND a build in the bars before it AND a measured low-band step.
Thresholds are picked on validation tracks and reported on the held-out Yadati tracks."""
import glob, itertools, os, sys
import numpy as np, torch, mir_eval
import slow_train as S

torch.set_num_threads(2)
name = sys.argv[1] if len(sys.argv) > 1 else "slow_v0"
ck = torch.load(os.path.join(S.DATA, "models", name, "best.pt"), weights_only=False)
net = S.SlowNet(ck["n_in"], ck["hidden"]); net.load_state_dict(ck["state"]); net.eval()
tracks = [S.load(p) for p in glob.glob(os.path.join(S.DATA, "training", "slow_data", "yd_*.npz"))]
sets = {k: [t for t in tracks if t["split"] == k and len(t["drops_s"])] for k in ("val", "test")}
pred = {k: S.predict(net, v, "cpu") for k, v in sets.items()}

def sm(z):
    e = np.exp(z - z.max(1, keepdims=True)); return e / e.sum(1, keepdims=True)

def events(t, y, thr, b_thr, l_thr, look=16):
    p = 1 / (1 + np.exp(-y[:, 6])); pb = sm(y[:, :6])[:, 2]; f = t["feat"]
    out = []
    for e in S.pick(p, t["beat_t"], thr):
        i = int(np.argmin(np.abs(t["beat_t"] - e)))
        build = pb[max(0, i - look):i].mean() if i else 0
        low = f[i:i + 4, :10].mean() - f[max(0, i - 8):i, :10].mean() if i else 0  # 4 beats = 1 bar of confirmation
        if build >= b_thr and low >= l_thr:
            out.append(e)
    return np.array(out)

def score(k, *a):
    v = [mir_eval.onset.f_measure(np.asarray(t["drops_s"], float), events(t, y, *a), window=3.0) for t, y in zip(sets[k], pred[k])]
    return np.mean(v, 0)

grid = list(itertools.product((0.3, 0.5, 0.7, 0.8, 0.9), (0.0, 0.1, 0.2, 0.3, 0.45), (-9, 0.0, 0.3, 0.6)))
base = max((g for g in grid if g[1] == 0 and g[2] == -9), key=lambda g: score("val", *g)[0])
best = max(grid, key=lambda g: score("val", *g)[0])
for nm, g in (("model alone", base), ("with build + low-band rule", best)):
    print(nm, "thr/build/low =", g, "val F %.3f" % score("val", *g)[0], "test F %.3f P %.3f R %.3f" % tuple(score("test", *g)))
