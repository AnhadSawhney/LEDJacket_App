"""Prototype of a tempo-locked beat grid, run on recorded per-hop beat activations.

python grid_proto.py <engine csv dir> [set filter]
Reads music_offline CSVs written with --model (columns time, nn_beat, nn_downbeat),
runs GridLock causally hop by hop, and scores its beats against eval.py's references,
next to the engine's own beat_fired column.

GridLock
  * acquire: autocorrelation of the last 6 s of beat activation gives the period
    (fractional, parabolic peak); a comb over the same window gives the phase.
  * track: a 2-state Kalman filter over (next beat time, period). Each predicted beat is
    fired at its predicted time (no lookahead). Once the window around it has passed,
    the activation peak inside the window is the measurement; it nudges phase and period
    by an amount that shrinks as the filter grows confident. Peaks too far from the
    prediction are ignored; weak ones let the grid coast.
  * re-acquire: when several strong peaks in a row miss the grid, or the long-window
    autocorrelation keeps preferring another period.
  * downbeat: per bar position, a decaying sum of downbeat activation at the beats.
"""
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


class GridLock:
    def __init__(self, fr=100.0, lead=0.0, acf_win=6.0, min_bpm=95.0, max_bpm=190.0, r_ms=12.0, q_phase_ms=1.5,
                 q_period=2e-4, gate=3.5, win=0.2, miss_relock=4, min_peak=0.25, relock_after=8, switch_margin=0.05):
        self.fr, self.lead = fr, lead
        self.acf_n = int(acf_win * fr)
        self.min_lag, self.max_lag = 60.0 * fr / max_bpm, 60.0 * fr / min_bpm
        self.r = r_ms / 1000.0
        self.q = np.diag([(q_phase_ms / 1000.0) ** 2, q_period ** 2])
        self.gate, self.win, self.miss_relock, self.min_peak = gate, win, int(miss_relock), min_peak
        self.relock_after = int(relock_after)
        self.switch_margin = switch_margin
        self.hmm_beats = []
        self.disagree = 0
        self.hist = []
        self.dhist = []
        self.locked = False
        self.n = 0
        self.slots = np.zeros(4)
        self.k = 0  # beat index of the next beat
        self.fired_k = -1

    # -- acquisition
    def acf_period(self, a):
        a = a - a.mean()
        n = len(a)
        lags = np.arange(int(self.min_lag * 0.5), int(self.max_lag * 2) + 2)
        ac = np.array([np.dot(a[:n - L], a[L:]) / (n - L) for L in lags])
        # Score each candidate period by its own lag and its multiples (a beat comb).
        best = None
        for i, L in enumerate(lags):
            if L < self.min_lag or L > self.max_lag:
                continue
            s = ac[i]
            for m in (2, 3, 4):
                j = int(round(L * m)) - lags[0]
                if j < len(ac):
                    s += 0.5 * ac[j]
            if best is None or s > best[0]:
                best = (s, i)
        if best is None or best[0] <= 0:
            return None
        i = best[1]
        if 0 < i < len(ac) - 1:  # parabolic refinement
            y0, y1, y2 = ac[i - 1], ac[i], ac[i + 1]
            d = y0 - 2 * y1 + y2
            off = 0.5 * (y0 - y2) / d if d < 0 else 0.0
        else:
            off = 0.0
        return (lags[i] + np.clip(off, -0.5, 0.5)) / self.fr

    def acquire(self, t):
        a = np.array(self.hist[-self.acf_n:])
        if len(a) < self.acf_n or a.max() < self.min_peak:
            return
        P = self.acf_period(a)
        if P is None:
            return
        # Phase: comb of the activation at candidate beat times over the window.
        Ph = int(round(P * self.fr))
        best = (-1, 0)
        for ph in range(Ph):
            idx = len(a) - 1 - ph - np.round(np.arange(int(len(a) / (P * self.fr)) - 1) * P * self.fr).astype(int)
            idx = idx[idx >= 0]
            v = a[idx].mean()
            if v > best[0]:
                best = (v, ph)
        last_beat = t - best[1] / self.fr  # most recent beat in the window
        self.x = np.array([last_beat + P, P])
        self.C = np.diag([0.02 ** 2, (0.01 * P) ** 2])
        self.locked = True
        self.misses = 0
        self.k = 0
        self.fired_k = -1
        self.slots[:] = 0

    # -- tracking
    def fit(self, t_last, P, span=8.0):
        """How well a grid explains the recent beat activation: the mean peak activation at
        its beats minus that halfway between them. A half-tempo grid scores low because
        the beats it skips sit at its midpoints; an off-beat grid scores negative."""
        base = self.base_index()
        n = int(span / P)

        def peak(tt):
            i = int(round(tt * self.fr)) - base
            if i - 2 < 0 or i >= len(self.hist):
                return None
            return max(self.hist[i - 2:i + 3])
        on = [peak(t_last - k * P) for k in range(n)]
        mid = [peak(t_last - (k + 0.5) * P) for k in range(n)]
        on = [v for v in on if v is not None]
        mid = [v for v in mid if v is not None]
        return float(np.mean(on) - np.mean(mid)) if on and mid else 0.0

    def hmm_beat(self, t):
        """The bar-pointer HMM fired a beat at t: seed the grid from it, or check the grid against it."""
        self.hmm_beats.append(t)
        hb = self.hmm_beats[-9:]
        if len(hb) < 9:
            return
        ioi = np.diff(hb)
        P = float(np.median(ioi))
        steady = np.std(ioi) < 0.04 * P
        if not self.locked:
            if steady:
                # Least-squares line through the last 9 HMM beats: phase and period.
                k = np.arange(9)
                A = np.vstack([k, np.ones(9)]).T
                Pf, t0 = np.linalg.lstsq(A, np.array(hb), rcond=None)[0]
                self.x = np.array([t0 + 9 * Pf, Pf])
                while self.x[0] < t:
                    self.x[0] += Pf
                self.C = np.diag([0.015 ** 2, (0.004 * Pf) ** 2])
                self.locked = True
                self.misses = 0
                self.disagree = 0
                self.k = 0
                self.fired_k = -1
            return
        # Locked: does the HMM agree on period and phase?
        T, Pg = self.x
        ph = ((t - T) / Pg) % 1.0
        ph = min(ph, 1 - ph)
        if steady and (abs(P / Pg - 1) > 0.04 or ph > 0.2):
            self.disagree += 1
        else:
            self.disagree = max(0, self.disagree - 1)
        if self.disagree >= self.relock_after:
            # Switch only if the HMM's grid explains the recent beat activation clearly
            # better than ours does.
            mine = self.fit(T - Pg, Pg)
            theirs = self.fit(hb[-1], P)
            if theirs > mine + self.switch_margin:
                self.locked = False
                self.hmm_beat(t)
            else:
                self.disagree = 0

    def step(self, beat, down, hmm_fired=False):
        """One hop. Returns (beat_fired, downbeat_fired, bpm)."""
        self.hist.append(float(beat))
        self.dhist.append(float(down))
        if len(self.hist) > 4 * self.acf_n:
            del self.hist[:self.acf_n]
            del self.dhist[:self.acf_n]
            self.base = getattr(self, "base", 0) + self.acf_n
        t = (self.n) / self.fr
        self.n += 1
        if hmm_fired:
            self.hmm_beat(t)
        if not self.locked:
            return False, False, 0.0
        T, P = self.x
        fired = down_fired = False
        if t + self.lead >= T and self.fired_k < self.k:
            fired = True
            self.fired_k = self.k
            down_fired = int(np.argmax(self.slots)) == self.k % 4 and self.slots.max() > 0
        if t >= T + self.win * P:
            m = self.measure_abs(T, P)
            # downbeat evidence for this beat's bar slot
            di = int(round(T * self.fr)) - self.base_index()
            if 0 <= di < len(self.dhist):
                lo, hi = max(0, di - 3), min(len(self.dhist), di + 4)
                self.slots *= 0.97
                self.slots[self.k % 4] += max(self.dhist[lo:hi])
            S = self.C[0, 0] + (self.r / max(m[1], 0.3)) ** 2 if m else None
            if m is not None:
                e = m[0] - T
                if e * e <= self.gate ** 2 * S or abs(e) < 0.02:
                    Rm = (self.r / max(m[1], 0.3)) ** 2
                    Sx = self.C[0, 0] + Rm
                    K = self.C[:, 0] / Sx
                    self.x = self.x + K * e
                    self.C = self.C - np.outer(K, self.C[0, :])
                    self.misses = 0
                else:
                    self.misses += 1 if m[1] > 0.5 else 0
            if self.misses >= self.miss_relock:
                self.locked = False
                return fired, down_fired, 60.0 / P
            # predict the next beat
            F = np.array([[1.0, 1.0], [0.0, 1.0]])
            self.x = F @ self.x
            self.C = F @ self.C @ F.T + self.q
            self.k += 1
        return fired, down_fired, 60.0 / self.x[1]

    def base_index(self):
        return getattr(self, "base", 0)

    def measure_abs(self, T, P):
        base = self.base_index()
        i0 = int(np.ceil((T - self.win * P) * self.fr)) - base
        i1 = int(np.floor((T + self.win * P) * self.fr)) - base
        i0 = max(0, i0)
        seg = np.array(self.hist[i0:i1 + 1])
        if len(seg) < 3:
            return None
        ts = (np.arange(len(seg)) + i0 + base) / self.fr
        w = seg * np.exp(-0.5 * ((ts - T) / (0.5 * self.win * P)) ** 2)
        j = int(np.argmax(w))
        h = seg[j]
        if h < self.min_peak:
            return None
        if 0 < j < len(seg) - 1:
            y0, y1, y2 = seg[j - 1], seg[j], seg[j + 1]
            d = y0 - 2 * y1 + y2
            o = float(np.clip(0.5 * (y0 - y2) / d, -0.5, 0.5)) if d < 0 else 0.0
        else:
            o = 0.0
        return ts[j] + o / self.fr, h


def run_track(d, **kw):
    g = GridLock(**kw)
    beats, downs, bpm = [], [], []
    t = d["time"]
    for i in range(len(t)):
        f, df, b = g.step(d["nn_beat"][i], d["nn_downbeat"][i], d["beat_fired"][i] > 0.5)
        if f:
            beats.append(t[i])
        if df:
            downs.append(t[i])
        bpm.append(b)
    return np.array(beats), np.array(downs), np.array(bpm)


def score(ref, est_b, est_d):
    import mir_eval
    rb = mir_eval.beat.trim_beats(np.array(ref["beats"]))
    eb = mir_eval.beat.trim_beats(est_b)
    out = dict(f=mir_eval.beat.f_measure(rb, eb))
    if len(eb) > 4:
        c = mir_eval.beat.continuity(rb, eb)
        out.update(cmlt=c[1], amlt=c[3])
        nearest = np.array([eb[np.argmin(np.abs(eb - r))] - r for r in rb])
        ok = np.abs(nearest) < 0.07
        out["off_ms"] = float(np.median(nearest[ok]) * 1000) if ok.any() else np.nan
        # Timing precision of the beats that are right: absolute error around the median offset.
        out["jit_ms"] = float(np.median(np.abs(nearest[ok] - np.median(nearest[ok]))) * 1000) if ok.sum() > 4 else np.nan
        out["abs_ms"] = float(np.median(np.abs(nearest[ok])) * 1000) if ok.any() else np.nan
    else:
        out.update(cmlt=0.0, amlt=0.0, off_ms=np.nan, jit_ms=np.nan, abs_ms=np.nan)
    if ref.get("downbeats") and len(est_d):
        rd = mir_eval.beat.trim_beats(np.array(ref["downbeats"]))
        out["down_f"] = mir_eval.beat.f_measure(rd, mir_eval.beat.trim_beats(est_d))
    return out


def one_item(args):
    it, csv_dir, kw = args
    import eval as E
    p = os.path.join(csv_dir, it["id"] + ".csv")
    if not (os.path.exists(p) and os.path.exists(E.ref_path(it))):
        return None
    ref = json.load(open(E.ref_path(it)))
    if not ref.get("beats") or ref.get("usable") is False:
        return None
    try:
        import pandas as pd
        df = pd.read_csv(p, usecols=["time", "nn_beat", "nn_downbeat", "beat_fired", "downbeat_fired"])
        d = {k: df[k].to_numpy() for k in df.columns}
    except Exception:
        return None
    b, dn, _ = run_track(d, **kw)
    r = dict(set=it["set"], id=it["id"])
    r.update({"g_" + k: v for k, v in score(ref, b, dn).items()})
    r.update({"e_" + k: v for k, v in score(ref, d["time"][d["beat_fired"] > 0.5], d["time"][d["downbeat_fired"] > 0.5]).items()})
    return r


def main(csv_dir, only=None, **kw):
    import eval as E
    from multiprocessing import Pool
    todo = [(it, csv_dir, kw) for it in E.items() if (not only or only in it["set"])]
    with Pool(6) as pool:
        rows = [r for r in pool.map(one_item, todo) if r]
    keys = ["e_f", "g_f", "e_cmlt", "g_cmlt", "e_amlt", "g_amlt", "e_off_ms", "g_off_ms", "e_abs_ms", "g_abs_ms", "e_jit_ms",
            "g_jit_ms", "e_down_f", "g_down_f"]
    print(f"{'set':16s} {'n':>4s} " + " ".join(f"{k:>9s}" for k in keys))
    for s in sorted(set(r["set"] for r in rows)) + ["ALL"]:
        rs = [r for r in rows if s == "ALL" or r["set"] == s]
        print(f"{s:16s} {len(rs):4d} " + " ".join(f"{np.nanmean([r.get(k, np.nan) for r in rs]):9.3f}" for k in keys))
    json.dump(rows, open(os.path.join(HERE, "..", "..", "build", "grid_proto_rows.json"), "w"), default=float)
    return rows


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if "=" not in x]
    kw = {k: float(v) for k, v in (x.split("=") for x in sys.argv[1:] if "=" in x)}
    main(a[0], a[1] if len(a) > 1 else None, **kw)
