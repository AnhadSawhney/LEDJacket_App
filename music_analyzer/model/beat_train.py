"""Train the dedicated causal beat model on DATA/beat_data/*.npz (beat_data.py).

python beat_train.py [--out DATA/models/beat_v1] [--shift 3] [--hidden 160] [--steps 30000]

BeatNet: the engine's 64 log-mel features at 100 fps
  -> causal Conv1d(64 -> C, k=5) + ReLU -> causal Conv1d(C -> C, k=3, dilation=2) + ReLU
  -> GRU(C -> H) -> GRU(H -> H) -> Linear(H -> 2): beat, downbeat logits.
Trained with labels shifted `shift` frames earlier (Beat This! Live's trick): the output
at frame t says "a beat starts at frame t + shift". That gives the tracker time to see
the peak of each beat's activation before the beat plays.

Augmentation: tempo (time axis resampled 0.9-1.1x, labels scaled to match), spectral tilt,
band masking, level offset and noise. Sources are mixed so the user's library and EDM
datasets each get a fair share of every batch.
"""
import argparse
import glob
import hashlib
import os
import sys
import random
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
FPS = 100


class CausalConv(nn.Module):
    def __init__(self, cin, cout, k, dilation=1):
        super().__init__()
        self.pad = (k - 1) * dilation
        self.conv = nn.Conv1d(cin, cout, k, dilation=dilation)

    def forward(self, x):
        return self.conv(Fn.pad(x, (self.pad, 0)))


class BeatNet(nn.Module):
    def __init__(self, n_mel=64, channels=96, hidden=160):
        super().__init__()
        self.c1 = CausalConv(n_mel, channels, 5)
        self.c2 = CausalConv(channels, channels, 3, dilation=2)
        self.gru = nn.GRU(channels, hidden, num_layers=2, batch_first=True)
        self.out = nn.Linear(hidden, 2)
        self.n_mel, self.channels, self.hidden = n_mel, channels, hidden

    def forward(self, x, h0=None):  # (B, T, M)
        y = torch.relu(self.c1(x.transpose(1, 2)))
        y = torch.relu(self.c2(y))
        y, h = self.gru(y.transpose(1, 2), h0)
        return self.out(y), h


def source(tid):
    return tid.split("_")[0] if "_" in tid else "lib"


def is_val(tid):
    return int(hashlib.md5(("bv_" + tid).encode()).hexdigest(), 16) % 20 == 0


class Track:
    def __init__(self, p):
        d = np.load(p)
        self.id = os.path.basename(p)[:-4]
        self.x = d["x"].astype(np.float16)  # float16 in RAM; chunks are cast when batched
        self.beats = d["beats"].astype(np.float64)
        self.downs = d["downs"].astype(np.float64)
        self.n = len(self.x)
        # Labels are only trusted between the first and last beat (+- one period).
        if len(self.beats) > 1:
            P = np.median(np.diff(self.beats))
            self.lo, self.hi = max(0.0, self.beats[0] - P), self.beats[-1] + P
        else:
            self.lo = self.hi = 0.0


def targets(times, n, t0, rate, shift, lo, hi):
    """Frame targets for events at `times` (s, source clock) in a chunk starting at source
    time t0 and played at `rate` (source seconds per output frame * FPS). Main frame 1,
    neighbours 0.5; mask 0 outside the labelled span."""
    y = np.zeros(n + 2, np.float32)
    lo_t, hi_t = t0 - 0.1, t0 + (n + shift + 2) / FPS * rate
    sel = times[np.searchsorted(times, lo_t):np.searchsorted(times, hi_t)]
    i = np.ceil((sel - t0) / rate * FPS).astype(int) - 1 - shift + 1  # +1: y has a guard frame at 0
    for off, v in ((-1, 0.5), (1, 0.5), (0, 1.0)):
        j = np.clip(i + off, 0, n + 1)
        y[j] = np.maximum(y[j], v)
    y = y[1:n + 1]
    tt = t0 + (np.arange(n) + shift) / FPS * rate
    m = ((tt >= lo) & (tt <= hi)).astype(np.float32)
    return y, m


def make_batch(by_src, weights, bs, T, shift, rng, augment=True):
    xs, yb, yd, ms = [], [], [], []
    srcs = list(weights)
    for _ in range(bs):
        s = rng.choices(srcs, [weights[k] for k in srcs])[0]
        t = rng.choice(by_src[s])
        rate = rng.uniform(0.9, 1.1) if augment else 1.0
        need = int(T * rate) + 2
        a = rng.randint(0, max(0, t.n - need))
        src_idx = a + np.arange(T) * rate
        i0 = np.floor(src_idx).astype(int)
        f = (src_idx - i0)[:, None].astype(np.float32)
        i0 = np.clip(i0, 0, t.n - 1)
        i1 = np.clip(i0 + 1, 0, t.n - 1)
        x = t.x[i0].astype(np.float32) * (1 - f) + t.x[i1].astype(np.float32) * f
        valid = (a + np.arange(T) * rate) < t.n - 1
        t0 = a / FPS
        b, m = targets(t.beats, T, t0, rate, shift, t.lo, t.hi)
        d, _ = targets(t.downs, T, t0, rate, shift, t.lo, t.hi)
        m = m * valid
        if augment:
            tilt = rng.uniform(-3, 3) * np.linspace(-1, 1, x.shape[1])[None, :]
            x = x + tilt + rng.uniform(-2, 2)
            if rng.random() < 0.5:
                w = rng.randint(4, 16)
                b0 = rng.randint(0, x.shape[1] - w)
                x[:, b0:b0 + w] = x[:, b0:b0 + w].min()
            x = x + rng.gauss(0, 0.3) * np.random.randn(*x.shape).astype(np.float32) * 0.5
            x = np.clip(x, -20, 20)
        xs.append(x)
        yb.append(b)
        yd.append(d)
        ms.append(m)
    f = lambda v: torch.from_numpy(np.stack(v).astype(np.float32))
    return f(xs), f(yb), f(yd), f(ms)


def peak_f(p, y, m, thr=0.5):
    """Rough per-frame peak F against target frames (+-2 frames), for monitoring."""
    tp = fp = fn = 0
    for pi, yi, mi in zip(p, y, m):
        pk = np.where((pi[1:-1] > thr) & (pi[1:-1] >= pi[:-2]) & (pi[1:-1] > pi[2:]) & (mi[1:-1] > 0))[0] + 1
        tg = np.where((yi == 1) & (mi > 0))[0]
        used = np.zeros(len(tg), bool)
        for k in pk:
            dd = np.abs(tg - k)
            j = int(np.argmin(dd)) if len(tg) else -1
            if j >= 0 and dd[j] <= 2 and not used[j]:
                used[j] = True
                tp += 1
            else:
                fp += 1
        fn += int((~used).sum())
    return 2 * tp / max(1, 2 * tp + fp + fn)


def save_atomic(obj, path):
    """Write next to the file, then swap: a power cut never leaves half a checkpoint."""
    torch.save(obj, path + ".tmp")
    os.replace(path + ".tmp", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(DATA, "models", "beat_v1"))
    ap.add_argument("--shift", type=int, default=3)
    ap.add_argument("--channels", type=int, default=96)
    ap.add_argument("--hidden", type=int, default=160)
    ap.add_argument("--steps", type=int, default=30000)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--T", type=int, default=1200)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--steady", action="store_true", help="limit each step to twice the usual gradient size and keep an averaged copy of the weights, which is the one scored and saved")
    ap.add_argument("--resume", action="store_true", help="carry on from <out>/resume.pt when there is one")
    ap.add_argument("--expect", type=int, default=0, help="number of data files; stop when any is missing or unreadable")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    rng = random.Random(0)
    tracks = []
    for p in sorted(glob.glob(os.path.join(DATA, "training", "beat_data", "*.npz"))):
        try:
            tracks.append(Track(p))
        except Exception as e:  # e.g. a file still being written
            print("skip", os.path.basename(p), e)
    if a.expect and len(tracks) != a.expect:
        sys.exit("only %d of %d songs could be read" % (len(tracks), a.expect))
    tracks = [t for t in tracks if len(t.beats) >= 16 and t.n > a.T + 50]
    train = [t for t in tracks if not is_val(t.id)]
    val = [t for t in tracks if is_val(t.id)]
    by_src, vby = {}, {}
    for t in train:
        by_src.setdefault(source(t.id), []).append(t)
    for t in val:
        vby.setdefault(source(t.id), []).append(t)
    base_w = {"lm": 0.35, "lib": 0.25, "rv": 0.22, "ec": 0.15, "ms": 0.03}  # lm: liked songs, most of the settled grids
    weights = {k: base_w.get(k, 0.1) for k in by_src}
    vweights = {k: base_w.get(k, 0.1) for k in vby}
    print({k: len(v) for k, v in by_src.items()}, "val", {k: len(v) for k, v in vby.items()}, flush=True)
    vrng = random.Random(1)
    vb = [make_batch(vby, vweights, 32, a.T, a.shift, vrng, augment=False) for _ in range(4)]
    net = BeatNet(channels=a.channels, hidden=a.hidden).to(dev)
    print(sum(p.numel() for p in net.parameters()), "params", flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.steps, pct_start=0.05)
    pw = torch.tensor([8.0, 30.0], device=dev)
    ema = {k: v.detach().clone() for k, v in net.state_dict().items()} if a.steady else None
    norms = []
    best = -1
    t_start = time.time()
    # Batches are built on CPU threads ahead of the GPU.
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(4)
    start = 0
    rp = os.path.join(a.out, "resume.pt")
    if a.resume and os.path.exists(rp):
        r = torch.load(rp, map_location=dev, weights_only=False)
        net.load_state_dict(r["net"])
        opt.load_state_dict(r["opt"])
        sched.load_state_dict(r["sched"])
        start, best = r["step"], r["best"]
        if ema is not None and r.get("ema"):
            ema, norms = r["ema"], r["norms"]
        print("carrying on from step", start, flush=True)
    rngs = [random.Random(100 + i + 8 * start) for i in range(8)]
    pending = [pool.submit(make_batch, by_src, weights, a.bs, a.T, a.shift, rngs[i % 8]) for i in range(8)]
    for step in range(start + 1, a.steps + 1):
        net.train()
        x, yb, yd, m = pending.pop(0).result()
        pending.append(pool.submit(make_batch, by_src, weights, a.bs, a.T, a.shift, rngs[step % 8]))
        x, yb, yd, m = x.to(dev), yb.to(dev), yd.to(dev), m.to(dev)
        out, _ = net(x)
        y = torch.stack([yb, yd], -1)
        l = Fn.binary_cross_entropy_with_logits(out, y, pos_weight=pw, reduction="none")
        # Ignore the first 2 s of each chunk: the GRU state starts empty.
        m2 = m.clone()
        m2[:, :200] = 0
        loss = (l * m2[..., None]).sum() / (m2.sum() * 2 + 1)
        opt.zero_grad()
        loss.backward()
        limit = min(1.0, 2.0 * float(np.median(norms))) if a.steady and len(norms) >= 50 else 1.0
        g = float(torch.nn.utils.clip_grad_norm_(net.parameters(), limit))
        if not np.isfinite(g):
            opt.zero_grad()
        elif a.steady:
            norms = (norms + [g])[-200:]
        opt.step()
        sched.step()
        if ema is not None:
            d = min(0.999, (step + 1) / (step + 10))
            with torch.no_grad():
                for k, v in net.state_dict().items():
                    ema[k].lerp_(v, 1 - d)
        if step % 1000 == 0 or step == a.steps:
            net.eval()
            live = None
            if ema is not None:
                live = {k: v.detach().clone() for k, v in net.state_dict().items()}
                net.load_state_dict(ema)
            fs, fd, vl = [], [], []
            with torch.no_grad():
                for x, yb, yd, m in vb:
                    o, _ = net(x.to(dev))
                    p = torch.sigmoid(o).cpu().numpy()
                    mm = m.numpy().copy()
                    mm[:, :200] = 0
                    fs.append(peak_f(p[..., 0], yb.numpy(), mm))
                    fd.append(peak_f(p[..., 1], yd.numpy(), mm))
            f_b, f_d = float(np.mean(fs)), float(np.mean(fd))
            print(f"step {step} loss {loss.item():.4f} val beat F {f_b:.3f} downbeat F {f_d:.3f} "
                  f"({time.time() - t_start:.0f} s)", flush=True)
            ck = dict(state=net.state_dict(), channels=a.channels, hidden=a.hidden, shift=a.shift, step=step,
                      val_beat_f=f_b, val_down_f=f_d)
            save_atomic(ck, os.path.join(a.out, "last.pt"))
            if f_b + 0.5 * f_d > best:
                best = f_b + 0.5 * f_d
                save_atomic(ck, os.path.join(a.out, "best.pt"))
            if live is not None:
                net.load_state_dict(live)
            save_atomic(dict(net=net.state_dict(), opt=opt.state_dict(), sched=sched.state_dict(), step=step, best=best, ema=ema, norms=norms), rp)


if __name__ == "__main__":
    main()
