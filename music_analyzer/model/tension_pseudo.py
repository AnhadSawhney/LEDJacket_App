"""Drop and release labels for the whole library, from a look-ahead teacher.

Anhad's hand-marked drops are the only labels in his genres on exact beats, and there are few
of them. Saying where a drop WAS is much easier than saying when it WILL come: with the
whole song in view the jump after a build is plain. So a bidirectional copy of the tension
net (the teacher, never shipped) is trained on the same data, marks drops and releases in
every library song that has a trusted beat grid, and the causal net then learns its
countdown from those marks (tension_data/pl_<id>.npz, weight PL_W).

Songs Anhad has reviewed are left out: they have his own label, and the held-out half must
stay unseen. Songs whose tempo is still in dispute are left out too.

python tension_pseudo.py train [--epochs 40]     teacher -> DATA/models/tension_teacher
python tension_pseudo.py label                   write pl_*.npz from the feature cache
                                                 (tension_guess.py features)
"""
import argparse
import glob
import json
import os
import random
import sys

import numpy as np
import torch
import torch.nn as nn

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "eval"))
import tension_data as T  # noqa: E402
import tension_train as M  # noqa: E402

OUT = os.path.join(M.DATA, "models", "tension_teacher")
CACHE = os.path.join(M.DATA, "training", "tension_review")
PL_W = 0.5


class Teacher(nn.Module):
    def __init__(self, n_in, hidden=128, proj=96, p_drop=0.0):
        super().__init__()
        self.do = nn.Dropout(p_drop)
        self.inp = nn.Linear(n_in, proj)
        self.gru = nn.GRU(proj, hidden, batch_first=True, bidirectional=True, num_layers=2, dropout=p_drop)
        self.out = nn.Linear(2 * hidden, M.N_OUT)

    def forward(self, x):
        h, _ = self.gru(self.do(torch.relu(self.inp(x))))
        return self.out(self.do(h))


def nms_prf(tracks, ys, col, key, thr, gap, tol=1):
    tp = fp = fn = 0
    for t, y in zip(tracks, ys):
        ref = list(np.flatnonzero(t[key] >= 1.0))
        est = M.nms(M.sig(y[:, col]), thr, gap)
        hit = sum(any(abs(e - r) <= tol for e in est) for r in ref)
        tp += hit
        fn += len(ref) - hit
        fp += sum(not any(abs(e - r) <= tol for r in ref) for e in est)
    p, r = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return round(2 * p * r / max(p + r, 1e-9), 3), round(p, 3), round(r, 3)


def an_found(tracks, ys, thr):
    f = t1 = 0
    for t, y in zip(tracks, ys):
        j = int(np.argmax(t["drop"]))
        p = M.sig(y[:, M.O_DROP])
        pk = M.nms(p, thr, 16)
        f += any(abs(i - j) <= 1 for i in pk)
        t1 += bool(pk) and abs(pk[0] - j) <= 1
    return round(f / max(len(tracks), 1), 3), round(t1 / max(len(tracks), 1), 3)


def train(epochs, steps=100, bs=16, lr=2e-3):
    os.makedirs(OUT, exist_ok=True)
    tracks = [M.load(p) for p in sorted(glob.glob(os.path.join(M.DATA, "training", "tension_data", "*.npz")))
              if not os.path.basename(p).startswith("pl_")]
    sets = {s: [t for t in tracks if t["split"] == s] for s in ("train", "val", "test")}
    pools = {}
    for t in sets["train"]:
        pools.setdefault(t["src"], []).append(t)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    n_in = tracks[0]["feat"].shape[1] + 2 * len(M.CLOCK)
    net = Teacher(n_in, p_drop=0.3).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=lr, total_steps=epochs * steps)
    rng = random.Random(0)
    best = -1
    for ep in range(epochs):
        for _ in range(steps):
            x, b = M.batch(pools, bs, rng)
            b = {k: v.to(dev) for k, v in b.items()}
            loss, _ = M.loss_fn(net(x.to(dev)), b)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
        if ep % 4 == 3 or ep == epochs - 1:
            yv = M.predict(net, sets["val"], dev)
            rv = [(t, y) for t, y in zip(sets["val"], yv) if t["src"] == "rv_"]
            vt, vy = [a for a, _ in rv], [b for _, b in rv]
            # The drop threshold is the one that keeps false marks rare: best F among precision >= 0.85.
            cand = [(nms_prf(vt, vy, M.O_DROP, "drop", th, 16), th) for th in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95)]
            good = [c for c in cand if c[0][1] >= 0.85] or cand
            (f, p, r), thr = max(good, key=lambda c: c[0][0])
            candr = [(nms_prf(vt, vy, M.O_REL, "rel", th, 8), th) for th in (0.5, 0.6, 0.7, 0.8, 0.9)]
            (fr, pr_, rr), thr_r = max(candr, key=lambda c: c[0][0])
            yt = M.predict(net, sets["test"], dev)
            an = [(t, y) for t, y in zip(sets["test"], yt) if t["src"] == "an_"]
            rt = [(t, y) for t, y in zip(sets["test"], yt) if t["src"] == "rv_"]
            rec = dict(ep=ep, thr=thr, thr_rel=thr_r, val_drop=(f, p, r), val_rel=(fr, pr_, rr),
                       rv_drop=nms_prf([a for a, _ in rt], [b for _, b in rt], M.O_DROP, "drop", thr, 16),
                       rv_rel=nms_prf([a for a, _ in rt], [b for _, b in rt], M.O_REL, "rel", thr_r, 8),
                       an_found_top1=an_found([a for a, _ in an], [b for _, b in an], thr))
            print(json.dumps(rec), flush=True)
            if f + fr > best:
                best = f + fr
                torch.save(dict(state=net.state_dict(), n_in=n_in, rec=rec, thr=thr, thr_rel=thr_r), os.path.join(OUT, "best.pt"))
    print("best:", json.dumps(torch.load(os.path.join(OUT, "best.pt"), weights_only=False)["rec"]), flush=True)


def label():
    import beat_review as R
    ck = torch.load(os.path.join(OUT, "best.pt"), map_location="cpu", weights_only=False)
    net = Teacher(ck["n_in"])
    net.load_state_dict(ck["state"])
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(2)       # many threads on a busy machine only wait for each other
    net.eval().to(dev)
    reviewed = set(json.load(open(os.path.join(T.GT, "beat_review_v2.json"))))
    web = R.load_web()
    review_list = set(R.ITEMS)
    n = skipped = drops = rels = 0
    for old in glob.glob(os.path.join(T.OUT, "pl_*.npz")):
        os.remove(old)
    for p in sorted(glob.glob(os.path.join(CACHE, "*.npz"))):
        tid = os.path.basename(p)[:-4]
        if tid in reviewed or (tid in review_list and R.resolve(tid, web)["status"] == "tempo"):
            skipped += 1
            continue
        d = np.load(p)
        feat, bt = d["feat"], d["beat_t"]
        if len(feat) < 64:
            continue
        with torch.no_grad():
            y = net(torch.from_numpy(M.with_clock(feat, 0))[None].to(dev))[0].cpu().numpy()
        di = sorted(M.nms(M.sig(y[:, M.O_DROP]), ck["thr"], 16))
        ri = sorted(set(M.nms(M.sig(y[:, M.O_REL]), ck["thr_rel"], 8)) | set(di))
        ones = np.ones(len(feat), np.float32)
        T.save("pl_" + tid, "train", PL_W, feat, bt, np.full(len(feat), -100, np.int64), di, ri, np.zeros(len(feat)),
               dict(rel=ones, ttr=ones), drops_s=bt[di])
        n += 1
        drops += len(di)
        rels += len(ri)
    print("labelled", n, "songs; skipped", skipped, "; drops per song %.2f, releases per song %.2f" % (drops / max(n, 1), rels / max(n, 1)), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("train", "label"))
    ap.add_argument("--epochs", type=int, default=40)
    a = ap.parse_args()
    train(a.epochs) if a.what == "train" else label()
