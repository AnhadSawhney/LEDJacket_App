"""Train LJMusicNet on DATA/model_data/*.npz.

python train.py [--epochs 30] [--out DATA/models/ljnet] [--chunk 20] [--channels 96 --hidden 128]
Holds out ~10 % of tracks (by hash of id) for validation and prints per-head metrics.
"""
import argparse
import glob
import hashlib
import json
import os
import random
import time

import numpy as np
import torch
import torch.nn.functional as Fn

from model import HEADS, LJMusicNet, head_slices

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA = os.environ.get("LJ_MUSIC_DATA", os.path.abspath(os.path.join(REPO, "..", "..", "LEDJacket_music_data")))


def is_val(tid):
    return int(hashlib.md5(tid.encode()).hexdigest(), 16) % 10 == 0


class Track:
    def __init__(self, path):
        d = np.load(path)
        self.id = os.path.basename(path)[:-4]
        self.x = d["x"].astype(np.float32)
        self.onsets = d["onsets"].astype(np.float32)
        self.stem_now = d["stem_now"].astype(np.float32)
        self.future = d["future"].astype(np.float32)
        self.future_ok = d["future_ok"].astype(np.float32)
        self.bass_pc = d["bass_pc"].astype(np.int64)
        self.lead_pc = d["lead_pc"].astype(np.int64)
        self.have = json.loads(str(d["have"]))
        self.n = len(self.x)


def batch(tracks, bs, T, rng):
    xs, tg = [], {k: [] for k in ("onsets", "stem_now", "future", "future_ok", "bass_pc", "lead_pc", "m_drums",
                                   "m_beats", "m_stems", "m_future", "m_notes")}
    for _ in range(bs):
        t = rng.choice(tracks)
        a = rng.randint(0, max(0, t.n - T))
        sl = slice(a, a + T)
        pad = T - (min(t.n, a + T) - a)

        def P(arr):
            v = arr[sl]
            if pad:
                v = np.concatenate([v, np.zeros((pad,) + v.shape[1:], v.dtype)])
            return v
        xs.append(P(t.x))
        tg["onsets"].append(P(t.onsets))
        tg["stem_now"].append(P(t.stem_now))
        tg["future"].append(P(t.future))
        tg["future_ok"].append(P(t.future_ok))
        tg["bass_pc"].append(P(t.bass_pc) if not pad else np.concatenate([t.bass_pc[sl], np.full(pad, -100)]))
        tg["lead_pc"].append(P(t.lead_pc) if not pad else np.concatenate([t.lead_pc[sl], np.full(pad, -100)]))
        valid = np.ones(T, np.float32)
        if pad:
            valid[-pad:] = 0
        for k, key in (("m_drums", "drums"), ("m_beats", "beats"), ("m_stems", "stems"), ("m_future", "future"),
                       ("m_notes", "notes")):
            tg[k].append(valid * (1.0 if t.have.get(key) else 0.0))
    out = {k: torch.from_numpy(np.stack(v)) for k, v in tg.items()}
    return torch.from_numpy(np.stack(xs)), out


POS_WEIGHT = torch.tensor([6.0, 8.0, 4.0, 8.0, 20.0])
LOSS_W = {"onsets": 1.0, "stem_now": 0.5, "future": 0.5, "pc": 0.3}


def losses(y, tg, dev):
    hs = head_slices()
    on = torch.cat([y[..., hs[k][0]] for k in ("kick", "snare", "hat", "beat", "downbeat")], -1)
    m_on = torch.stack([tg["m_drums"]] * 3 + [tg["m_beats"]] * 2, -1).to(dev)
    l_on = (Fn.binary_cross_entropy_with_logits(on, tg["onsets"].to(dev), pos_weight=POS_WEIGHT.to(dev),
                                                reduction="none") * m_on).sum() / m_on.sum().clamp(min=1)
    m_s = tg["m_stems"].to(dev)[..., None]
    l_stem = (Fn.smooth_l1_loss(y[..., hs["stem_now"][0]], tg["stem_now"].to(dev), reduction="none") * m_s).sum() / (
        m_s.sum() * 4).clamp(min=1)
    fo = tg["future_ok"].to(dev).repeat(1, 1, 3) * tg["m_future"].to(dev)[..., None]
    l_fut = (Fn.smooth_l1_loss(y[..., hs["future"][0]], tg["future"].to(dev), reduction="none") * fo).sum() / fo.sum().clamp(min=1)
    mn = tg["m_notes"].to(dev)
    bp = tg["bass_pc"].to(dev).clone()
    lp = tg["lead_pc"].to(dev).clone()
    bp[mn == 0] = -100
    lp[mn == 0] = -100
    l_pc = (Fn.cross_entropy(y[..., hs["bass_pc"][0]].reshape(-1, 13), bp.reshape(-1), ignore_index=-100) +
            Fn.cross_entropy(y[..., hs["lead_pc"][0]].reshape(-1, 13), lp.reshape(-1), ignore_index=-100))
    if torch.isnan(l_pc):
        l_pc = torch.zeros((), device=dev)
    total = LOSS_W["onsets"] * l_on + LOSS_W["stem_now"] * l_stem + LOSS_W["future"] * l_fut + LOSS_W["pc"] * l_pc
    return total, dict(onsets=l_on.item(), stem=l_stem.item(), future=l_fut.item(), pc=l_pc.item())


@torch.no_grad()
def evaluate(net, tracks, dev):
    """Whole-track streaming evaluation: event F-measure (+-50 ms, peak picked) per event
    head, stem / future MAE in dB, pitch-class accuracy."""
    import mir_eval
    net.eval()
    hs = head_slices()
    res = {k: [] for k in ("kick", "snare", "hat", "beat", "downbeat")}
    mae_stem, mae_fut, acc_b, acc_l = [], [], [], []
    for t in tracks:
        y, _ = net(torch.from_numpy(t.x)[None].to(dev))
        y = y[0].cpu().numpy()
        for k_i, k in enumerate(("kick", "snare", "hat", "beat", "downbeat")):
            need = "drums" if k_i < 3 else "beats"
            if not t.have.get(need):
                continue
            p = 1 / (1 + np.exp(-y[:, hs[k][0]][:, 0]))
            est = pick_peaks(p, 0.5, 5 if k_i < 3 else 25)
            ref = np.flatnonzero(np.diff(np.concatenate([[0], t.onsets[:, k_i]])) > 0)
            if len(ref) < 4:
                continue
            res[k].append(mir_eval.onset.f_measure(ref / 100.0, est / 100.0, window=0.05)[0])
        if t.have.get("stems"):
            mae_stem.append(np.abs(y[:, hs["stem_now"][0]] - t.stem_now).mean() * 10)
        if t.have.get("future"):
            ok = np.repeat(t.future_ok, 3, axis=1)
            mae_fut.append((np.abs(y[:, hs["future"][0]] - t.future) * ok).sum() / ok.sum() * 10)
        if t.have.get("notes"):
            acc_b.append((y[:, hs["bass_pc"][0]].argmax(1) == t.bass_pc).mean())
            acc_l.append((y[:, hs["lead_pc"][0]].argmax(1) == t.lead_pc).mean())
    net.train()
    out = {f"{k}_f": float(np.mean(v)) for k, v in res.items() if v}
    out.update(stem_mae_db=float(np.mean(mae_stem)) if mae_stem else None,
               future_mae_db=float(np.mean(mae_fut)) if mae_fut else None,
               bass_pc_acc=float(np.mean(acc_b)) if acc_b else None,
               lead_pc_acc=float(np.mean(acc_l)) if acc_l else None)
    return out


def pick_peaks(p, thr, min_gap):
    """Same rule as the C++ side: local maximum above thr, at least min_gap frames apart."""
    out, last = [], -10 ** 9
    for i in range(1, len(p) - 1):
        if p[i] >= thr and p[i] >= p[i - 1] and p[i] > p[i + 1] and i - last >= min_gap:
            out.append(i)
            last = i
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--steps", type=int, default=300, help="steps per epoch")
    ap.add_argument("--bs", type=int, default=24)
    ap.add_argument("--chunk", type=float, default=20.0)
    ap.add_argument("--channels", type=int, default=96)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--out", default=os.path.join(DATA, "models", "ljnet"))
    a = ap.parse_args()
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    files = sorted(glob.glob(os.path.join(DATA, "model_data", "*.npz")))
    tracks = [Track(f) for f in files]
    tr = [t for t in tracks if not is_val(t.id)]
    va = [t for t in tracks if is_val(t.id)] or tracks[:2]
    print(f"{len(tr)} train / {len(va)} val tracks, {sum(t.n for t in tr) / 360000:.1f} h train", flush=True)
    net = LJMusicNet(channels=a.channels, hidden=a.hidden).to(dev)
    print("params", net.n_params())
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, a.lr, total_steps=a.epochs * a.steps)
    rng = random.Random(0)
    T = int(a.chunk * 100)
    os.makedirs(a.out, exist_ok=True)
    best = None
    for ep in range(a.epochs):
        t0, agg = time.time(), {}
        for _ in range(a.steps):
            x, tg = batch(tr, a.bs, T, rng)
            y, _ = net(x.to(dev))
            loss, parts = losses(y, tg, dev)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
            for k, v in parts.items():
                agg[k] = agg.get(k, 0) + v / a.steps
        m = evaluate(net, va, dev)
        print(f"ep {ep} {time.time() - t0:.0f}s train {json.dumps({k: round(v, 3) for k, v in agg.items()})} "
              f"val {json.dumps({k: (round(v, 3) if v is not None else None) for k, v in m.items()})}", flush=True)
        score = sum(v for k, v in m.items() if k.endswith("_f"))
        if best is None or score > best:
            best = score
            torch.save({"state": net.state_dict(), "channels": a.channels, "hidden": a.hidden, "val": m},
                       os.path.join(a.out, "best.pt"))
    torch.save({"state": net.state_dict(), "channels": a.channels, "hidden": a.hidden},
               os.path.join(a.out, "last.pt"))


if __name__ == "__main__":
    main()
