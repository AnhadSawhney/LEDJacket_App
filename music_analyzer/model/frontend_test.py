"""Which spectrogram should the beat net see? Same songs, same net, same steps; only the input differs.

  python frontend_test.py make [workers]        features of every variant for the test songs (reads audio)
  python frontend_test.py train <variant> [seed] [steps]
  python frontend_test.py cost                  what each variant costs per second of audio

Works in WORK (LJ_FRONT, default D:/LEDJacket_Data/LEDJacket_music/work/frontend). Every variant is causal at 100 frames/s: a frame uses only
samples up to its own end. A long window sees a hit later at full strength, so timing is part of what is tested.
"""
import glob
import hashlib
import json
import os
import random
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import features as F  # noqa: E402
import lj_data  # noqa: E402

WORK = os.environ.get("LJ_FRONT", "D:/LEDJacket_Data/LEDJacket_music/work/frontend")
BEATS = os.environ.get("LJ_FRONT_BEATS", "D:/LEDJacket_Data/LEDJacket_music/training/beat_data")
SR, HOP, SECONDS = 48000, 480, 100


def edges_mel(n, lo, hi):
    return F.mel_to_hz(np.linspace(F.hz_to_mel(lo), F.hz_to_mel(hi), n + 2))


def edges_log(n, lo, hi):
    return np.geomspace(lo, hi, n + 2)


# name -> list of (window, band edges); the parts are put side by side
VARIANTS = {
    "mel64": [(2048, edges_mel(64, 30, 16000))],                  # what ships
    "mel64_8k": [(2048, edges_mel(64, 30, 8000))],                # same number of bands, highs cut
    "mel64_4k": [(2048, edges_mel(64, 30, 4000))],
    "mel128": [(2048, edges_mel(128, 30, 16000))],                # twice the bands
    "mel64_short": [(1024, edges_mel(64, 30, 16000))],            # twice as sharp in time
    "log80": [(4096, edges_log(80, 30, 12000))],                  # about 9 bands per octave, long window
    "multi88": [(4096, edges_log(32, 30, 400)),                   # fine in the bass,
                (2048, edges_log(24, 350, 2500)),
                (512, edges_log(32, 2000, 12000))],               # sharp in time in the highs
    "multi64_8k": [(4096, edges_log(24, 30, 400)), (2048, edges_log(20, 350, 2500)), (512, edges_log(20, 2000, 8000))],
}


def bank(nfft, pts):
    f = np.arange(nfft // 2 + 1) * SR / nfft
    fb = np.zeros((len(pts) - 2, len(f)), np.float32)
    for i in range(len(fb)):
        lo, c, hi = pts[i:i + 3]
        fb[i] = np.maximum(0, np.minimum((f - lo) / max(c - lo, 1e-6), (hi - f) / max(hi - c, 1e-6)))
        if fb[i].sum() == 0:                                      # narrower than a bin: interpolate between its neighbours
            x = c * nfft / SR
            k = int(x)
            fb[i, k], fb[i, k + 1] = 1 - (x - k), x - k
        fb[i] /= fb[i].sum()
    return fb


def spectra(mono, nfft):
    n = len(mono) // HOP
    pad = np.concatenate([np.zeros(nfft, np.float32), mono])
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(nfft) / nfft)).astype(np.float32)
    fr = np.lib.stride_tricks.sliding_window_view(pad, nfft)[HOP::HOP][:n]
    for a in range(0, n, 1000):
        s = np.fft.rfft(fr[a:a + 1000] * win, axis=1) * (2.0 / win.sum())
        yield (s.real ** 2 + s.imag ** 2).astype(np.float32)


def all_variants(mono):
    banks = {}
    for name, parts in VARIANTS.items():
        for k, (nfft, pts) in enumerate(parts):
            banks.setdefault(nfft, []).append(((name, k), bank(nfft, pts).T))
    got = {}
    for nfft, bs in banks.items():
        rows = {key: [] for key, _ in bs}
        for p in spectra(mono, nfft):
            for key, fb in bs:
                rows[key].append(np.log(p @ fb + F.EPS))
        got.update({k: np.concatenate(v) for k, v in rows.items()})
    return {n: F.gain_normalize(np.concatenate([got[(n, k)] for k in range(len(parts))], 1)) for n, parts in VARIANTS.items()}


def job(a):
    tid, path = a
    try:
        d = np.load(os.path.join(BEATS, tid + ".npz"))
        mono = F.load_mono48(path)
        t0 = max(0.0, min(30.0, len(mono) / SR - SECONDS))        # skip the start, where little happens
        t0 = round(t0 * 100) / 100
        mono = mono[int(round(t0 * SR)):int(round((t0 + SECONDS) * SR))]
        b, dn = d["beats"] - t0, d["downs"] - t0
        end = len(mono) / SR
        for name, x in all_variants(mono).items():
            out = os.path.join(WORK, name, tid + ".npz")
            np.savez(out + ".tmp.npz", x=x.astype(np.float16), beats=b[(b >= 0) & (b < end)], downs=dn[(dn >= 0) & (dn < end)])
            os.replace(out + ".tmp.npz", out)
        return None
    except Exception as e:
        return tid + " " + repr(e)[:150]


def pick():
    """rv_: expert beats, lm_/lib: settled grids. 700 songs, a fifth of them (by hash) for scoring only."""
    root = lj_data.DATA
    paths = {}
    for d in ("groundtruth/raveform/audio", "songs/library/audio", "songs/library_more/audio"):
        for p in glob.glob(os.path.join(root, d, "*.*")):
            if not p.endswith((".part", ".json")):
                paths.setdefault(os.path.splitext(os.path.basename(p))[0], p)
    out = []
    for pre, n in (("rv_", 300), ("lm_", 400)):
        ids = sorted(os.path.basename(p)[:-4] for p in glob.glob(os.path.join(BEATS, pre + "*.npz")))
        ids = [(i, paths.get(i[3:])) for i in ids]
        ids = [r for r in ids if r[1]]
        random.Random(3).shuffle(ids)
        out += ids[:n]
    return out


def make(workers):
    from multiprocessing import Pool
    for v in VARIANTS:
        os.makedirs(os.path.join(WORK, v), exist_ok=True)
    last = list(VARIANTS)[-1]
    todo = [r for r in pick() if not os.path.exists(os.path.join(WORK, last, r[0] + ".npz"))]
    print(len(todo), "songs to do", flush=True)
    t0 = time.time()
    bad = []
    with Pool(workers) as p:
        for k, r in enumerate(p.imap_unordered(job, todo)):
            bad += [r] if r else []
            if k % 100 == 99:
                print(k + 1, "of", len(todo), "%.0f s" % (time.time() - t0), "problems", len(bad), flush=True)
    print("done, problems", len(bad), bad[:3], flush=True)


def held_out(tid):
    return int(hashlib.md5(("ft_" + tid).encode()).hexdigest(), 16) % 5 == 0


def peaks_f(p, times, tol, thr, shift):
    """F-measure of activation peaks against beat times; a peak at frame t means a beat at t + shift frames."""
    k = np.flatnonzero((p[1:-1] > thr) & (p[1:-1] >= p[:-2]) & (p[1:-1] > p[2:])) + 1
    est = (k + shift + 1) / 100.0
    est, ref = est[est > 3.0], times[times > 3.0]
    used = np.zeros(len(ref), bool)
    tp = 0
    for e in est:
        if len(ref):
            j = int(np.argmin(np.abs(ref - e)))
            if abs(ref[j] - e) <= tol and not used[j]:
                used[j] = True
                tp += 1
    return 2 * tp / max(1, len(est) + len(ref))


def train(name, seed=0, steps=4000, steady=0):
    import torch
    import torch.nn.functional as Fn
    import beat_train as B
    torch.manual_seed(seed)
    np.random.seed(seed)
    tr = [B.Track(p) for p in sorted(glob.glob(os.path.join(WORK, name, "*.npz")))]
    tr = [t for t in tr if len(t.beats) >= 16 and t.n > 1300]
    te = [t for t in tr if held_out(t.id)]
    tr = [t for t in tr if not held_out(t.id)]
    by = {}
    for t in tr:
        by.setdefault(B.source(t.id), []).append(t)
    w = {k: 0.5 for k in by}
    net = B.BeatNet(n_mel=tr[0].x.shape[1]).cuda()
    opt = torch.optim.AdamW(net.parameters(), lr=5e-4, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=5e-4, total_steps=steps, pct_start=0.05)
    pw = torch.tensor([8.0, 30.0], device="cuda")
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(3)
    rngs = [random.Random(1000 * seed + i) for i in range(6)]
    pend = [pool.submit(B.make_batch, by, w, 32, 1200, 3, r) for r in rngs]
    ema, norms = {k: v.detach().clone() for k, v in net.state_dict().items()}, []
    t0 = time.time()
    for step in range(steps):
        x, yb, yd, m = [v.cuda() for v in pend.pop(0).result()]
        pend.append(pool.submit(B.make_batch, by, w, 32, 1200, 3, rngs[step % 6]))
        out, _ = net(x)
        l = Fn.binary_cross_entropy_with_logits(out, torch.stack([yb, yd], -1), pos_weight=pw, reduction="none")
        m[:, :200] = 0
        loss = (l * m[..., None]).sum() / (m.sum() * 2 + 1)
        opt.zero_grad()
        loss.backward()
        limit = min(1.0, 2.0 * float(np.median(norms))) if steady and len(norms) >= 50 else 1.0
        norms = (norms + [float(torch.nn.utils.clip_grad_norm_(net.parameters(), limit))])[-200:]
        opt.step()
        sched.step()
        if steady:                                             # as beat_train.py --steady
            d = min(0.999, (step + 2) / (step + 11))
            with torch.no_grad():
                for k, v in net.state_dict().items():
                    ema[k].lerp_(v, 1 - d)
    if steady:
        net.load_state_dict(ema)
    net.eval()
    res = {}
    with torch.no_grad():
        ps = [(t, torch.sigmoid(net(torch.from_numpy(t.x.astype(np.float32))[None].cuda())[0])[0].cpu().numpy()) for t in te]
    for src in ("all", "rv", "lm"):
        z = [(t, p) for t, p in ps if src == "all" or B.source(t.id) == src]
        for key, col, attr, tol in (("beat70", 0, "beats", 0.07), ("beat20", 0, "beats", 0.02), ("down70", 1, "downs", 0.07)):
            # the threshold is the best one for each variant, so none is held back by its calibration
            res[src + "_" + key] = round(max(float(np.mean([peaks_f(p[:, col], getattr(t, attr), tol, th, 3) for t, p in z]))
                                             for th in (0.3, 0.5, 0.7, 0.85)), 4)
    rec = dict(variant=name, steady=steady, seed=seed, steps=steps, train=len(tr), test=len(te), bands=tr[0].x.shape[1],
               params=sum(p.numel() for p in net.parameters()), loss=round(loss.item(), 4), seconds=int(time.time() - t0), **res)
    print(json.dumps(rec), flush=True)
    with open(os.path.join(WORK, "results.jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def cost():
    for name, parts in VARIANTS.items():
        fft = sum(2.5 * n * np.log2(n) for n, _ in parts)
        mel = sum(2 * int((bank(n, p) > 0).sum()) for n, p in parts)
        bands = sum(len(p) - 2 for _, p in parts)
        net = 2 * (bands * 96 * 5 + 96 * 96 * 3 + 3 * (96 + 160) * 160 + 3 * 320 * 160)
        print("%-12s bands %3d  spectrogram %.1f  net %.1f  million operations per second" % (name, bands, (fft + mel) / 1e4, net / 1e4))


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(int(sys.argv[2]) if len(sys.argv) > 2 else 4)
    elif sys.argv[1] == "train":
        train(sys.argv[2], *map(int, sys.argv[3:6]))
    else:
        cost()
