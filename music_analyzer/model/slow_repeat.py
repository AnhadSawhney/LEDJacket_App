"""Are the slow net's 'false' drop alarms repeats of the labelled drop section?
For each alarm far from any labelled drop, compare the 16 beats after it with the 16 beats after the
track's labelled drops (correlation of the per-beat spectra, beat by beat), against the same
comparison for random positions in the same track."""
import glob, os, sys
import numpy as np, torch
import slow_train as S

torch.set_num_threads(2)
rng = np.random.default_rng(0)
ck = torch.load(os.path.join(S.DATA, "models", sys.argv[1] if len(sys.argv) > 1 else "slow_v0", "best.pt"), weights_only=False)
net = S.SlowNet(ck["n_in"], ck["hidden"]); net.load_state_dict(ck["state"]); net.eval()
te = [t for t in (S.load(p) for p in glob.glob(os.path.join(S.DATA, "training", "slow_data", "yd_*.npz"))) if t["split"] == "test" and len(t["drops_s"])]
ys = S.predict(net, te, "cpu")
N = 16

def seg(f, i):
    s = f[i:i + N, :64]
    return None if len(s) < N else (s - s.mean(1, keepdims=True)).ravel()

def sim(a, b):
    return float(np.corrcoef(a, b)[0, 1])

fa, rnd, dd = [], [], []
for t, y in zip(te, ys):
    f, bt = t["feat"], t["beat_t"]
    drops = np.asarray(t["drops_s"], float)
    di = [int(np.argmin(np.abs(bt - d))) for d in drops]
    ref = [s for s in (seg(f, i) for i in di) if s is not None]
    if not ref:
        continue
    for a in range(len(ref)):
        for b in range(a + 1, len(ref)):
            dd.append(sim(ref[a], ref[b]))
    for e in S.pick(1 / (1 + np.exp(-y[:, 6])), bt, ck["thr"]):
        if np.min(np.abs(drops - e)) <= 8:
            continue
        s = seg(f, int(np.argmin(np.abs(bt - e))))
        if s is not None:
            fa.append(max(sim(s, r) for r in ref))
    for _ in range(4):
        i = int(rng.integers(0, max(1, len(f) - N)))
        if min(abs(i - j) for j in di) > 32:
            s = seg(f, i)
            if s is not None:
                rnd.append(max(sim(s, r) for r in ref))
fa, rnd, dd = map(np.array, (fa, rnd, dd))
thr = np.percentile(rnd, 90)
print(f"labelled drop vs another labelled drop in the same track: median similarity {np.median(dd):.2f} (n={len(dd)})")
print(f"random position vs labelled drop: median {np.median(rnd):.2f}, 90th percentile {thr:.2f} (n={len(rnd)})")
print(f"false alarm vs labelled drop: median {np.median(fa):.2f} (n={len(fa)}); share above the random 90th percentile: {np.mean(fa > thr):.2f}")
