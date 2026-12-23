"""Train and score the slow (structure) net on DATA/slow_data/*.npz (see slow_dataset.py).

One step per beat, causal GRU, whole songs. Heads: section (6), drop at this beat,
bars until the next drop, hype. Scoring: drop F-measure within +-3 s of expert labels on
the held-out Yadati tracks, with the threshold picked on validation tracks.

python slow_train.py [--epochs 60] [--hidden 128] [--out DATA/models/slow_v0]
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import random

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401


LIB_W = 0.3  # weight of the library's rule-made section/drop labels


class SlowNet(nn.Module):
    def __init__(self, n_in, hidden=128, proj=96, p_drop=0.0):
        super().__init__()
        self.do = nn.Dropout(p_drop)
        self.inp = nn.Linear(n_in, proj)
        self.gru = nn.GRU(proj, hidden, batch_first=True)
        self.out = nn.Linear(hidden, 6 + 1 + 1 + 1 + 1)  # section, drop, bars-to-drop, hype, entry

    def forward(self, x):
        h, _ = self.gru(self.do(torch.relu(self.inp(x))))
        return self.out(self.do(h))


def load(path):
    d = np.load(path, allow_pickle=True)
    t = {k: d[k] for k in d.files}
    t["id"] = os.path.basename(path)[:-4]
    t["split"] = str(d["split"])
    if t["split"] == "train" and int(hashlib.md5(t["id"].encode()).hexdigest(), 16) % 10 == 0:
        t["split"] = "val"
    return t


def batch(tracks, bs, rng, max_len=1200):
    items = []
    for _ in range(bs):
        # Yadati (expert drops) and the library are sampled half and half.
        src = rng.choice(("yd_", "rv_", "lib"))
        pool = [t for t in tracks if (t["id"][:3] if t["id"][:3] in ("yd_", "rv_") else "lib") == src] or tracks
        t = rng.choice(pool)
        n = len(t["feat"])
        a = 0 if rng.random() < 0.7 or n < 200 else rng.randrange(0, n - 100)  # sometimes join mid-song
        items.append((t, a, min(n, a + max_len)))
    L = max(b - a for _, a, b in items)
    nf = items[0][0]["feat"].shape[1]
    x = np.zeros((bs, L, nf), np.float32)
    sec = np.full((bs, L), -100, np.int64)
    drop = np.zeros((bs, L), np.float32)
    ttd = np.zeros((bs, L), np.float32)
    hype = np.zeros((bs, L), np.float32)
    m = np.zeros((bs, L), np.float32)
    md = np.zeros((bs, L), np.float32)
    mh = np.zeros((bs, L), np.float32)
    ent = np.zeros((bs, L), np.float32)
    me = np.zeros((bs, L), np.float32)
    for i, (t, a, b) in enumerate(items):
        n = b - a
        f = t["feat"][a:b].copy()
        f[:, :64] += rng.uniform(-0.3, 0.3)                       # level / EQ jitter
        f[:, :64] += np.linspace(rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 64, dtype=np.float32)
        if rng.random() < 0.5:                                    # hide a random band of mel bins
            w = rng.randrange(4, 14); b0 = rng.randrange(0, 64 - w)
            f[:, b0:b0 + w] = f[:, :64].mean()
        x[i, :n] = f
        sec[i, :n] = t["section"][a:b]
        drop[i, :n] = t["drop"][a:b]
        ttd[i, :n] = t["ttd"][a:b] / 16.0
        hype[i, :n] = t["hype"][a:b]
        m[i, :n] = 1
        md[i, :n] = 1.0 if (len(t["drops_s"]) or (t["section"] >= 0).any()) else 0.0
        if t["id"][:3] not in ("yd_", "rv_"):
            md[i, :n] *= LIB_W                                    # rule-made labels count less than expert ones
        mh[i, :n] = float(t["m_hype"])
        ent[i, :n] = t["entry"][a:b]
        me[i, :n] = float(t["m_entry"])
    return [torch.from_numpy(v) for v in (x, sec, drop, ttd, hype, m, md, mh, ent, me)]


def loss_fn(y, sec, drop, ttd, hype, m, md, mh, ent, me):
    l_sec = Fn.cross_entropy(y[..., :6].reshape(-1, 6), sec.reshape(-1), ignore_index=-100)
    pw = torch.tensor(40.0, device=y.device)
    l_drop = (Fn.binary_cross_entropy_with_logits(y[..., 6], drop, pos_weight=pw, reduction="none") * md).sum() / md.sum().clamp(min=1)
    l_ttd = (Fn.smooth_l1_loss(torch.sigmoid(y[..., 7]), ttd, reduction="none", beta=0.1) * md).sum() / md.sum().clamp(min=1)
    l_hype = (Fn.mse_loss(torch.sigmoid(y[..., 8]), hype.clamp(0, 1), reduction="none") * mh).sum() / mh.sum().clamp(min=1)
    l_ent = (Fn.binary_cross_entropy_with_logits(y[..., 9], ent, pos_weight=pw, reduction="none") * me).sum() / me.sum().clamp(min=1)
    return (l_sec + 2.0 * l_drop + 4.0 * l_ttd + 2.0 * l_hype + 2.0 * l_ent,
            dict(sec=l_sec.item(), drop=l_drop.item(), ttd=l_ttd.item(), hype=l_hype.item(), entry=l_ent.item()))


def pick(p, t, thr, gap=8.0):
    est, last = [], -1e9
    for i in range(len(p)):
        if p[i] >= thr and (i == 0 or p[i] >= p[i - 1]) and (i == len(p) - 1 or p[i] > p[i + 1]) and t[i] - last > gap:
            est.append(t[i])
            last = t[i]
    return np.array(est)


@torch.no_grad()
def predict(net, tracks, dev):
    net.eval()
    out = []
    for t in tracks:
        y = net(torch.from_numpy(t["feat"])[None].to(dev))[0].cpu().numpy()
        out.append(y)
    net.train()
    return out


def drop_scores(tracks, ys, thrs, col=6, key="drops_s"):
    import mir_eval
    res = {}
    for thr in thrs:
        v = []
        for t, y in zip(tracks, ys):
            if not len(t[key]):
                continue
            est = pick(1 / (1 + np.exp(-y[:, col])), t["beat_t"], thr)
            v.append(mir_eval.onset.f_measure(np.asarray(t[key], float), est, window=3.0))
        res[thr] = tuple(np.mean(v, 0)) if v else (0, 0, 0)
    return res


def section_acc(tracks, ys):
    c = n = 0
    for t, y in zip(tracks, ys):
        m = t["section"] >= 0
        c += (y[m, :6].argmax(1) == t["section"][m]).sum()
        n += m.sum()
    return c / max(n, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--steps", type=int, default=100)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--dropout", type=float, default=0.3)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--out", default=os.path.join(DATA, "models", "slow_v0"))
    ap.add_argument("--cpu", action="store_true", help="train on the CPU (the net is tiny)")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tracks = [load(p) for p in sorted(glob.glob(os.path.join(DATA, "training", "slow_data", "*.npz")))]
    tr = [t for t in tracks if t["split"] == "train"]
    va = [t for t in tracks if t["split"] == "val"]
    te = [t for t in tracks if t["split"] == "test"]
    print(f"{len(tr)} train / {len(va)} val / {len(te)} test tracks, {sum(len(t['feat']) for t in tr)} train beats", flush=True)
    dev = "cuda" if torch.cuda.is_available() and not a.cpu else "cpu"
    if a.cpu:
        torch.backends.cudnn.enabled = False
    net = SlowNet(tr[0]["feat"].shape[1], a.hidden, p_drop=a.dropout).to(dev)
    print("params", sum(p.numel() for p in net.parameters()), flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.epochs * a.steps)
    rng = random.Random(0)
    thrs = (0.3, 0.5, 0.7, 0.8, 0.9, 0.95)
    best = -1
    for ep in range(a.epochs):
        agg = {}
        for _ in range(a.steps):
            b = [v.to(dev) for v in batch(tr, a.bs, rng)]
            loss, parts = loss_fn(net(b[0]), *b[1:])
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
            for k, v in parts.items():
                agg[k] = agg.get(k, 0) + v / a.steps
        if ep % 3 == 2 or ep == a.epochs - 1:
            yv = predict(net, va, dev)
            sv = drop_scores(va, yv, thrs)
            thr = max(sv, key=lambda k: sv[k][0])
            yt = predict(net, te, dev)
            yd = [(t, y) for t, y in zip(te, yt) if t["id"].startswith("yd_")]
            rv = [(t, y) for t, y in zip(te, yt) if t["id"].startswith("rv_")]
            st = drop_scores([a_ for a_, _ in yd], [b_ for _, b_ in yd], (thr,))[thr]
            rvd = drop_scores([a_ for a_, _ in rv], [b_ for _, b_ in rv], (thr,))[thr] if rv else (0, 0, 0)
            se = drop_scores(va, yv, thrs, 9, "entries_s")
            e_thr = max(se, key=lambda k: se[k][0])
            rve = drop_scores([a_ for a_, _ in rv], [b_ for _, b_ in rv], (e_thr,), 9, "entries_s")[e_thr] if rv else (0, 0, 0)
            rv_sec = round(float(section_acc([a_ for a_, _ in rv], [b_ for _, b_ in rv])), 3) if rv else 0
            rec = dict(ep=ep, train={k: round(v, 3) for k, v in agg.items()}, val_sec_acc=round(float(section_acc(va, yv)), 3),
                       val_drop_f=round(float(sv[thr][0]), 3), thr=thr,
                       test_drop=dict(f=round(float(st[0]), 3), p=round(float(st[1]), 3), r=round(float(st[2]), 3)),
                       rv_drop=dict(f=round(float(rvd[0]), 3), p=round(float(rvd[1]), 3), r=round(float(rvd[2]), 3)),
                       rv_entry=dict(f=round(float(rve[0]), 3), p=round(float(rve[1]), 3), r=round(float(rve[2]), 3)),
                       rv_sec_acc=rv_sec)
            print(json.dumps(rec), flush=True)
            if sv[thr][0] > best:
                best = sv[thr][0]
                torch.save(dict(state=net.state_dict(), n_in=tr[0]["feat"].shape[1], hidden=a.hidden, thr=thr, rec=rec),
                           os.path.join(a.out, "best.pt"))
    print("best (chosen on validation):", json.dumps(torch.load(os.path.join(a.out, "best.pt"), weights_only=False)["rec"]))


if __name__ == "__main__":
    main()
