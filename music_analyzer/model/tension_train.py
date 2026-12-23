"""Train and score the tension-and-release net on DATA/tension_data/*.npz (tension_data.py).

One step per beat, causal GRU, whole songs; the same 95 per-beat features and the same
shape as the slow net, so the C++ runtime is shared. Outputs per beat:

  0..5    section (silence / intro / build / drop / break / outro)
  6       a drop starts at this beat
  7       any release (section change) at this beat
  8       inside a build-up
  9..26   beats until the next drop, 18 classes (tension_data.TT_EDGES)
  27..44  beats until the next release, same classes
With --aux, 14 more (see aux_labels):
  45..52  which bar of the 8-bar phrase this beat is in
  53..56  which beat of the bar
  57      how far through the build-up, 0..1
  58      the next beat is the gap (near silence) that comes just before a drop

Scores, all causal:
  an    Anhad's held-out drops: is the top peak / a top-3 peak / any peak on his beat, and the
        countdown at 16, 8, 4, 2, 1 bars out
  rv    Raveform fold 0: drop and release F-measure within one beat, countdown accuracy
  yd    Yadati test third: drop F-measure within 3 s (comparable with slow_train.py)

python tension_train.py [--epochs 60] [--out DATA/models/tension_v1]
"""
import argparse
import glob
import hashlib
import json
import os
import random

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as Fn

import tension_data as T

DATA = T.B.DATA
N_TT = T.N_TT
O_DROP, O_REL, O_BUILD, O_TTD, O_TTR, N_OUT = 6, 7, 8, 9, 9 + N_TT, 9 + 2 * N_TT
N_AUX = 14
AUX_KEYS = ("phrase", "bar", "bprog", "gap", "m_bprog", "m_gap")
SRC_P = (("an_", 0.15), ("rv_", 0.25), ("yd_", 0.1), ("ec_", 0.05), ("dj_", 0.35), ("lib", 0.1))
KEYS = ("section", "drop", "rel", "build", "ttd", "ttr", "m_drop", "m_rel", "m_build", "m_ttd", "m_ttr")
CLOCK = (16, 32, 64, 128)  # phrase clocks, in beats
BAR0 = 78                  # first of the four bar-position features (slow_dataset.beat_features)
BAR_ROT = 0.35             # share of training excerpts whose bar position is rotated


def clock(n, offset):
    """A free-running beat counter as sin/cos at phrase lengths. Its phase is arbitrary (the net
    is trained and scored with a random offset), so the net has to notice where changes fall on
    it, and can then hold that phase instead of counting 32 beats in its own state."""
    i = np.arange(n, dtype=np.float64) + offset
    return np.concatenate([[np.sin(2 * np.pi * i / p), np.cos(2 * np.pi * i / p)] for p in CLOCK]).T.astype(np.float32)


def with_clock(feat, offset):
    return np.concatenate([feat, clock(len(feat), offset)], 1)


def eval_offset(tid):
    return int(hashlib.md5(tid.encode()).hexdigest(), 16) % 128


class TensionNet(nn.Module):
    def __init__(self, n_in, hidden=128, proj=96, p_drop=0.0, n_out=N_OUT):
        super().__init__()
        self.do = nn.Dropout(p_drop)
        self.inp = nn.Linear(n_in, proj)
        self.gru = nn.GRU(proj, hidden, batch_first=True)
        self.out = nn.Linear(hidden, n_out)

    def forward(self, x):
        h, _ = self.gru(self.do(torch.relu(self.inp(x))))
        return self.out(self.do(h))


def src_of(tid):
    return tid[:3] if tid[:3] in ("an_", "rv_", "yd_", "ec_", "ht_", "dj_") else "lib"


def load(path):
    d = np.load(path, allow_pickle=True)
    t = {k: d[k] for k in d.files}
    t["id"] = os.path.basename(path)[:-4]
    t["src"] = src_of(t["id"])
    t["eng"] = os.path.basename(os.path.dirname(path)).endswith("_eng")   # beats from the realtime engine
    t["split"] = str(d["split"])
    t["weight"] = float(d["weight"])
    t["ttd_c"] = T.tt_class(t["ttd"])
    t["ttr_c"] = T.tt_class(t["ttr"])
    if t["split"] == "train" and t["src"] != "an_" and int(hashlib.md5(t["id"].encode()).hexdigest(), 16) % 10 == 0:
        t["split"] = "val"
    return t


def aux_labels(t, period):
    """Phrase position and build-up parts, from marks the song already has. `period` is the song's beat (s) on its
    labelled grid: where the engine ran at another tempo nothing is claimed. Sections of a whole number of 8-bar
    phrases give both the bar in the phrase and the beat in the bar, sections of whole bars only the latter."""
    bt, n = t["beat_t"].astype(np.float64), len(t["feat"])
    t["phrase"], t["bar"] = np.full(n, -100, np.int64), np.full(n, -100, np.int64)
    t["bprog"], t["m_bprog"] = np.zeros(n, np.float32), np.zeros(n, np.float32)
    t["gap"], t["m_gap"] = np.zeros(n, np.float32), np.zeros(n, np.float32)
    if t["src"] not in ("dj_", "rv_") or n < 64 or abs(np.median(np.diff(bt)) / period - 1) > 0.03:
        return t
    s = bt[t["rel"] >= 1.0]
    if not len(s):
        return t
    edges = [(bt[0] - 1, s[0], s[0], True, True)]                     # counted back from the first change
    for a, b in zip(s[:-1], s[1:]):
        k = (b - a) / period
        r = round(k)
        good = abs(k - r) < 0.3
        edges.append((a, b, a, good and r % 32 == 0, good and r % 4 == 0))
    edges.append((s[-1], bt[-1] + 1, s[-1], True, True))
    for a, b, zero, ph, br in edges:
        i = np.flatnonzero((bt >= a - period / 2) & (bt < b - period / 2))
        c = np.round((bt[i] - zero) / period).astype(int)
        if ph:
            t["phrase"][i] = (c % 32) // 4
        if br:
            t["bar"][i] = c % 4
    lvl = t["feat"][:, 65] * 40.0                                     # level in dB, up to a constant
    for j in np.flatnonzero(t["drop"] >= 1.0):
        if j < 24:
            continue
        t["m_gap"][j - 17:j] = 1.0
        ref = np.median(lvl[j - 20:j - 4])
        k = j - 1
        while k > j - 9 and lvl[k] < ref - 6.0:
            t["gap"][k - 1] = 1.0                                     # said one beat before it happens
            k -= 1
    if t["src"] == "dj_":
        b = np.concatenate([[0], (t["section"] == 2).astype(int), [0]])
        for a, e in zip(np.flatnonzero(np.diff(b) == 1), np.flatnonzero(np.diff(b) == -1)):
            t["bprog"][a:e] = (np.arange(e - a) + 1) / (e - a)
            t["m_bprog"][a:e] = 1.0
    return t


def aux_loss(y, b):
    y = y[..., N_OUT:]
    ph = Fn.cross_entropy(y[..., :8].reshape(-1, 8), b["phrase"].reshape(-1), ignore_index=-100)
    br = Fn.cross_entropy(y[..., 8:12].reshape(-1, 4), b["bar"].reshape(-1), ignore_index=-100)
    pr = ((torch.sigmoid(y[..., 12]) - b["bprog"]) ** 2 * b["m_bprog"]).sum() / b["m_bprog"].sum().clamp(min=1)
    g = Fn.binary_cross_entropy_with_logits(y[..., 13], b["gap"], pos_weight=torch.tensor(8.0, device=y.device), reduction="none")
    g = (g * b["m_gap"]).sum() / b["m_gap"].sum().clamp(min=1)
    return 0.5 * ph + 0.25 * br + 1.0 * pr + 0.25 * g, dict(phrase=ph.item(), bar=br.item(), bprog=pr.item(), gap=g.item())


def aux_scores(tracks, ys):
    """Shares of beats, after the first 64 of a song, with the right bar of the phrase / beat of the bar; mean error of
    the build-up's progress against always saying a half; gap recall and precision at 0.5."""
    c = dict(phrase=[], bar=[], prog=[], half=[])
    tp = fp = fn = 0
    for t, y in zip(tracks, ys):
        a = y[:, N_OUT:]
        late = np.arange(len(a)) >= 64
        for key, lo, hi in (("phrase", 0, 8), ("bar", 8, 12)):
            m = late & (t[key] >= 0)
            c[key].append((a[m, lo:hi].argmax(1) == t[key][m]))
        m = t["m_bprog"] > 0
        c["prog"].append(np.abs(sig(a[m, 12]) - t["bprog"][m]))
        c["half"].append(np.abs(0.5 - t["bprog"][m]))
        m = t["m_gap"] > 0
        p, g = a[m, 13] > 0, t["gap"][m] > 0
        tp, fp, fn = tp + int((p & g).sum()), fp + int((p & ~g).sum()), fn + int((~p & g).sum())
    out = {k: round(float(np.concatenate(v).mean()), 3) if sum(map(len, v)) else None for k, v in c.items()}
    return dict(out, gap_recall=round(tp / max(tp + fn, 1), 3), gap_precision=round(tp / max(tp + fp, 1), 3), gaps=tp + fn)


def count_down(marks):
    """Class of the beats left until the next mark, for every beat."""
    j = np.flatnonzero(marks >= 1.0)
    i = np.arange(len(marks))
    k = np.searchsorted(j, i)
    return T.tt_class(np.where(k < len(j), np.append(j, 0)[k] - i, T.TT_NONE))


def stretch(t, rng):
    """The same song with the run-up to one drop longer or shorter: a block of 16 or 32 beats that ends
    1 to 3 four-bar phrases before the drop, and holds no event itself, is repeated or cut out.
    The bar and phrase position stay right; the net can no longer count on a usual length."""
    drops = np.flatnonzero(t["drop"] >= 1.0)
    if not len(drops):
        return t
    e = int(rng.choice(list(drops))) - 16 * rng.randrange(1, 4)
    s = e - rng.choice((16, 32))
    if s < 16 or max(t["drop"][s:e].max(), t["rel"][s:e].max()) > 0:
        return t
    n = len(t["feat"])
    mid = [np.arange(s, e)] * rng.choice((0, 2, 2, 3))    # cut out, or played two or three times
    ix = np.concatenate([np.arange(s)] + mid + [np.arange(e, n)])
    t = {k: v[ix] if k == "feat" or k in KEYS else v for k, v in t.items()}
    t["ttd_c"], t["ttr_c"] = count_down(t["drop"]), count_down(t["rel"])
    return t


def batch(pools, bs, rng, max_len=1200, p_stretch=0.0):
    items = []
    for _ in range(bs):
        r, acc = rng.random(), 0.0
        for s, p in SRC_P:
            acc += p
            if r < acc and pools.get(s):
                break
        t = rng.choice(pools[s] if pools.get(s) else pools["rv_"])
        if rng.random() < p_stretch:
            t = stretch(t, rng)
        n = len(t["feat"])
        a = 0 if rng.random() < 0.7 or n < 200 else rng.randrange(0, n - 100)  # sometimes join mid-song
        items.append((t, a, min(n, a + max_len)))
    L = max(b - a for _, a, b in items)
    nf = items[0][0]["feat"].shape[1] + 2 * len(CLOCK)
    x = np.zeros((bs, L, nf), np.float32)
    out = {k: np.zeros((bs, L), np.int64 if k in ("section", "ttd", "ttr") else np.float32) for k in KEYS}
    out["section"][:] = -100
    for i, (t, a, b) in enumerate(items):
        n = b - a
        f = t["feat"][a:b].copy()
        f[:, :64] += rng.uniform(-0.3, 0.3)                       # level / EQ jitter
        f[:, :64] += np.linspace(rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 64, dtype=np.float32)
        if rng.random() < 0.5:                                    # hide a random band of mel bins
            w = rng.randrange(4, 14); b0 = rng.randrange(0, 64 - w)
            f[:, b0:b0 + w] = f[:, :64].mean()
        if rng.random() < BAR_ROT:                                # the engine's bar phase is wrong on about a fifth of songs
            c0 = 0 if rng.random() < 0.6 else rng.randrange(n)    # for the whole excerpt, or slipping part-way through
            f[c0:, BAR0:BAR0 + 4] = np.roll(f[c0:, BAR0:BAR0 + 4], rng.randrange(1, 4), axis=1)
        x[i, :n] = with_clock(f, rng.randrange(128))
        out["section"][i, :n] = t["section"][a:b]
        out["ttd"][i, :n] = t["ttd_c"][a:b]
        out["ttr"][i, :n] = t["ttr_c"][a:b]
        for k in ("drop", "rel", "build"):
            out[k][i, :n] = t[k][a:b]
        for k in ("m_drop", "m_rel", "m_build", "m_ttd", "m_ttr"):
            out[k][i, :n] = t[k][a:b] * t["weight"]
    if "phrase" in items[0][0]:
        for k in AUX_KEYS:
            out[k] = np.full((bs, L), -100, np.int64) if k in ("phrase", "bar") else np.zeros((bs, L), np.float32)
            for i, (t, a, b) in enumerate(items):
                out[k][i, :b - a] = t[k][a:b]
    return torch.from_numpy(x), {k: torch.from_numpy(v) for k, v in out.items()}


def loss_fn(y, b):
    def bce(col, key, pw):
        m = b["m_" + key]
        l = Fn.binary_cross_entropy_with_logits(y[..., col], b[key], pos_weight=torch.tensor(pw, device=y.device), reduction="none")
        return (l * m).sum() / m.sum().clamp(min=1)

    def ce(lo, key):
        m = b["m_" + key]
        l = Fn.cross_entropy(y[..., lo:lo + N_TT].reshape(-1, N_TT), b[key].reshape(-1), reduction="none").reshape(m.shape)
        return (l * m).sum() / m.sum().clamp(min=1)

    parts = dict(sec=Fn.cross_entropy(y[..., :6].reshape(-1, 6), b["section"].reshape(-1), ignore_index=-100),
                 drop=bce(O_DROP, "drop", 30.0), rel=bce(O_REL, "rel", 12.0), build=bce(O_BUILD, "build", 2.0),
                 ttd=ce(O_TTD, "ttd"), ttr=ce(O_TTR, "ttr"))
    total = 0.5 * parts["sec"] + 2.0 * parts["drop"] + 1.0 * parts["rel"] + 0.5 * parts["build"] + 1.0 * parts["ttd"] + 0.5 * parts["ttr"]
    return total, {k: v.item() for k, v in parts.items()}


@torch.no_grad()
def predict(net, tracks, dev):
    net.eval()
    out = [net(torch.from_numpy(with_clock(t["feat"], eval_offset(t["id"])))[None].to(dev))[0].cpu().numpy() for t in tracks]
    net.train()
    return out


def sig(v):
    return 1 / (1 + np.exp(-v))


def fire(y, col, lo, thr, refr=4):
    """The causal event rule the engine uses: the event output is at or above thr while the
    countdown's most likely class is 'now'. At most one event per `refr` beats."""
    p = sig(y[:, col])
    now = y[:, lo:lo + N_TT].argmax(1) == 0
    est, last = [], -10 ** 9
    for i in np.flatnonzero((p >= thr) & now):
        if i - last >= refr:
            est.append(int(i))
            last = i
    return est


def nms(p, thr, gap=8):
    """Offline pick, strongest first, at least `gap` beats apart (for ranking guesses)."""
    out = []
    for i in np.argsort(-p):
        if p[i] < thr:
            break
        if all(abs(i - k) >= gap for k in out):
            out.append(int(i))
    return out


def prf(tracks, ys, col, lo, key, thr, tol=1):
    tp = fp = fn = 0
    for t, y in zip(tracks, ys):
        ref = list(np.flatnonzero(t[key] >= 1.0))
        est = fire(y, col, lo, thr)
        used = set()
        for r in ref:
            c = [e for e in est if abs(e - r) <= tol and e not in used]
            if c:
                used.add(min(c, key=lambda e: abs(e - r)))
                tp += 1
            else:
                fn += 1
        fp += len(est) - len(used)
    p = tp / max(tp + fp, 1)
    r = tp / max(tp + fn, 1)
    return 2 * p * r / max(p + r, 1e-9), p, r


def best_thr(tracks, ys, col, lo, key, tol=1):
    return max((0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9), key=lambda th: prf(tracks, ys, col, lo, key, th, tol)[0])


def lock(tracks, ys, lo, key, cap=128):
    """How far ahead the countdown is right: for each event, the number of beats straight before
    it on which the most likely class was the true one. Median, and the share of events called
    at least 1, 4, 8 and 16 bars ahead."""
    leads = []
    for t, y in zip(tracks, ys):
        c = y[:, lo:lo + N_TT].argmax(1)
        m = t["m_" + key]
        for j in np.flatnonzero(t[key] >= 1.0):
            if m[j] <= 0:
                continue
            k = 0
            while k < cap and j - k - 1 >= 0 and m[j - k - 1] > 0 and c[j - k - 1] == int(T.tt_class(k + 1)):
                k += 1
            leads.append(k)
    if not leads:
        return {}
    v = np.array(leads)
    return dict(n=len(v), median_beats=float(np.median(v)), bar1=round(float((v >= 4).mean()), 3), bar4=round(float((v >= 16).mean()), 3),
                bar8=round(float((v >= 32).mean()), 3), bar16=round(float((v >= 64).mean()), 3))


def false_soon(tracks, ys, lo, key, far=32, soon=16):
    """Share of beats with nothing due for more than `far` beats where the net says `soon` or less."""
    n = bad = 0
    for t, y in zip(tracks, ys):
        ok = (t["m_" + key] > 0) & (t[key.replace("drop", "ttd").replace("rel", "ttr")] > far)
        c = y[ok, lo:lo + N_TT].argmax(1)
        bad += int((T.TT_REP[c] <= soon).sum())
        n += int(ok.sum())
    return round(bad / max(n, 1), 4)


def an_scores(tracks, ys, thr):
    """Anhad's marked drop against the drop output. Only one drop per track is known, so this is
    recall: `found` with the causal rule, `top1`/`top3` for the offline ranking the review tool uses."""
    top1 = top3 = hit = hit_bar = 0
    for t, y in zip(tracks, ys):
        j = int(np.argmax(t["drop"]))
        p = sig(y[:, O_DROP])
        pk = nms(p, 0.05)
        near = [abs(i - j) <= 1 for i in pk]
        top1 += bool(near[:1] and near[0])
        top3 += any(near[:3])
        ev = fire(y, O_DROP, O_TTD, thr)
        hit += any(abs(i - j) <= 1 for i in ev)
        hit_bar += any(abs(i - j) <= 4 for i in ev)
    n = max(len(tracks), 1)
    return dict(n=len(tracks), top1=round(top1 / n, 3), top3=round(top3 / n, 3), found=round(hit / n, 3), found_bar=round(hit_bar / n, 3))


def yd_f(tracks, ys, thr):
    import mir_eval
    v = []
    for t, y in zip(tracks, ys):
        if len(t["drops_s"]):
            est = t["beat_t"][fire(y, O_DROP, O_TTD, thr)]
            v.append(mir_eval.onset.f_measure(np.asarray(t["drops_s"], float), np.asarray(est, float), window=3.0)[0])
    return round(float(np.mean(v)), 3) if v else 0.0


def report(net, sets, dev):
    ys = {k: predict(net, v, dev) for k, v in sets.items()}

    def pick(split, src, eng=False):
        z = [(t, y) for t, y in zip(sets[split], ys[split]) if t["src"] == src and (eng is None or t["eng"] == eng)]
        return [a for a, _ in z], [b for _, b in z]

    vt, vy = pick("val", "rv_", None)
    thr = best_thr(vt, vy, O_DROP, O_TTD, "drop")
    thr_r = best_thr(vt, vy, O_REL, O_TTR, "rel")
    rec = dict(thr=thr, thr_rel=thr_r, val_drop_f=round(prf(vt, vy, O_DROP, O_TTD, "drop", thr)[0], 3),
               val_lock=lock(vt, vy, O_TTD, "drop").get("bar4", 0))
    rt, ry = pick("test", "rv_")
    rec["rv_drop"] = [round(v, 3) for v in prf(rt, ry, O_DROP, O_TTD, "drop", thr)]
    rec["rv_rel"] = [round(v, 3) for v in prf(rt, ry, O_REL, O_TTR, "rel", thr_r)]
    rec["rv_lock_drop"] = lock(rt, ry, O_TTD, "drop")
    rec["rv_lock_rel"] = lock(rt, ry, O_TTR, "rel")
    rec["rv_false_soon"] = false_soon(rt, ry, O_TTD, "drop")
    yt, yy = pick("test", "yd_")
    rec["yd_drop_f3s"] = yd_f(yt, yy, thr)
    at, ay = pick("test", "an_")
    rec["an"] = an_scores(at, ay, thr)
    rec["an_lock"] = lock(at, ay, O_TTD, "drop")
    # The same on the engine's own beats (tension_engine_data.py), when those exist.
    et, ey = pick("test", "an_", True)
    if et:
        rec["an_eng"] = an_scores(et, ey, thr)
        rec["an_eng_lock"] = lock(et, ey, O_TTD, "drop")
    et, ey = pick("test", "rv_", True)
    if ys["test"][0].shape[1] > N_OUT:
        rec["rv_aux"] = aux_scores(rt, ry)
        rec["rv_eng_aux"] = aux_scores(et, ey)
        vj = pick("val", "dj_")
        rec["dj_aux"] = aux_scores(*vj)
        rec["dj_eng_aux"] = aux_scores(*pick("val", "dj_", True))
    if et:
        rec["rv_eng_drop"] = [round(v, 3) for v in prf(et, ey, O_DROP, O_TTD, "drop", thr)]
        rec["rv_eng_lock"] = lock(et, ey, O_TTD, "drop")
    return rec


def save_atomic(obj, path):
    """Write next to the file, then swap: a power cut never leaves half a checkpoint."""
    torch.save(obj, path + ".tmp")
    os.replace(path + ".tmp", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--steps", type=int, default=100)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--dropout", type=float, default=0.3)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--out", default=os.path.join(DATA, "models", "tension_v1"))
    ap.add_argument("--data", default="tension_data", help="comma list of folders under DATA (add tension_data_eng)")
    ap.add_argument("--stretch", type=float, default=0.0, help="share of excerpts with a run-up made longer or shorter")
    ap.add_argument("--skip", default="", help="comma list of sources to leave out, e.g. ec_")
    ap.add_argument("--all-an", action="store_true", help="train on every one of Anhad's drops (no held-out score)")
    ap.add_argument("--aux", action="store_true", help="also learn phrase position and build-up parts")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--resume", action="store_true", help="carry on from <out>/resume.pt when there is one")
    ap.add_argument("--expect", type=int, default=0, help="number of data files; stop when any is missing or unreadable")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    files = [p for d in a.data.split(",") for p in sorted(glob.glob(os.path.join(DATA, "training", d, "*.npz")))]
    if a.expect and len(files) != a.expect:
        raise SystemExit("only %d of %d songs could be read" % (len(files), a.expect))
    # djay's marks (tension_djay.py) replace the automatic ones of the same song.
    dj = {(os.path.dirname(p), os.path.basename(p)[3:]) for p in files if os.path.basename(p).startswith("dj_")}
    tracks = [load(p) for p in files if (os.path.dirname(p), os.path.basename(p).removeprefix("pl_")) not in dj]
    # Where the look-ahead teacher has marked a song (tension_pseudo.py), its marks replace the rule-made ones.
    pl = {t["id"][3:] for t in tracks if t["id"].startswith("pl_")}
    tracks = [t for t in tracks if t["id"] not in pl and t["src"] not in a.skip.split(",")]
    if a.aux:
        clean = {t["id"]: float(np.median(np.diff(t["beat_t"]))) for t in tracks if not t["eng"]}
        for t in tracks:
            aux_labels(t, clean.get(t["id"], 1e9))
    if a.all_an:
        for t in tracks:
            if t["src"] == "an_":
                t["split"] = "train"
    sets = {s: [t for t in tracks if t["split"] == s] for s in ("train", "val", "test")}
    pools = {}
    for t in sets["train"]:
        pools.setdefault(t["src"], []).append(t)
    print({k: len(v) for k, v in sets.items()}, {k: len(v) for k, v in pools.items()}, flush=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    n_in = tracks[0]["feat"].shape[1] + 2 * len(CLOCK)
    torch.manual_seed(a.seed)
    np.random.seed(a.seed)
    n_out = N_OUT + (N_AUX if a.aux else 0)
    net = TensionNet(n_in, a.hidden, p_drop=a.dropout, n_out=n_out).to(dev)
    print("params", sum(p.numel() for p in net.parameters()), flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=a.epochs * a.steps)
    rng = random.Random(a.seed)
    best = -1
    start = 0
    rp = os.path.join(a.out, "resume.pt")
    if a.resume and os.path.exists(rp):
        r = torch.load(rp, map_location=dev, weights_only=False)
        net.load_state_dict(r["net"])
        opt.load_state_dict(r["opt"])
        sched.load_state_dict(r["sched"])
        start, best = r["ep"], r["best"]
        rng = random.Random(start)
        print("carrying on from epoch", start, flush=True)
    for ep in range(start, a.epochs):
        agg = {}
        for _ in range(a.steps):
            x, b = batch(pools, a.bs, rng, p_stretch=a.stretch)
            b = {k: v.to(dev) for k, v in b.items()}
            y = net(x.to(dev))
            loss, parts = loss_fn(y, b)
            if a.aux:
                more, p2 = aux_loss(y, b)
                loss = loss + more
                parts.update(p2)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
            for k, v in parts.items():
                agg[k] = agg.get(k, 0) + v / a.steps
        if ep % 3 == 2 or ep == a.epochs - 1:
            rec = report(net, sets, dev)
            rec["ep"] = ep
            rec["train"] = {k: round(v, 3) for k, v in agg.items()}
            print(json.dumps(rec), flush=True)
            score = rec["val_drop_f"] + rec["val_lock"]
            if score > best:
                best = score
                save_atomic(dict(state=net.state_dict(), n_in=n_in, hidden=a.hidden, n_out=n_out, thr=rec["thr"], thr_rel=rec["thr_rel"], rec=rec),
                           os.path.join(a.out, "best.pt"))
            save_atomic(dict(net=net.state_dict(), opt=opt.state_dict(), sched=sched.state_dict(), ep=ep + 1, best=best), rp)
    print("best (chosen on validation):", json.dumps(torch.load(os.path.join(a.out, "best.pt"), weights_only=False)["rec"]))


if __name__ == "__main__":
    main()
