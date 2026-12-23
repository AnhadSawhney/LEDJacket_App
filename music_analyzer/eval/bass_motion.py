"""Bass movement without machine learning: how fast a bass wobbles, and whether it slides in pitch.

Causal, one step per 5 ms on 48 kHz mono, given the beat period from the tracker:
  wobble   the bass band's loudness and brightness over the last two beats are matched against sine waves at musical
           rates (RATES, cycles per beat). The best rate and the share of the movement it explains come out. Moments
           right after a kick or snare are ignored, or every four-on-the-floor song would seem to wobble once a beat.
  slide    pitch of the bass from the autocorrelation of the band below 250 Hz; semitones moved over the last half beat.

NOT GOOD ENOUGH ON REAL SONGS (Dec 23 2026): right on synthetic basses, but on real drops the one-per-beat rate is just the
kick and the bass ducking under it (99 % of house drops), and rates of 1.5 and up are heard in 14 % of dubstep beats against
7 % of house beats. Real basslines change speed too often for one rate over two beats. Following the raw brightness of the
bass band (tracks()) directly is the more promising input for visuals.

python bass_motion.py synth                   known wobbles and slides under drums: how often is the answer right
python bass_motion.py file <wav> <bpm>
"""
import sys

import numpy as np

SR, HOP, WIN = 48000, 240, 1024
RATES = np.array([0.5, 1, 1.5, 2, 3, 4, 6, 8])


def tracks(x):
    """Per 5 ms: log level and brightness of 90-1500 Hz, and onset strength above 2 kHz."""
    n = len(x) // HOP
    pad = np.concatenate([np.zeros(WIN, np.float32), x.astype(np.float32)])
    fr = np.lib.stride_tricks.sliding_window_view(pad, WIN)[HOP::HOP][:n]
    w = np.hanning(WIN).astype(np.float32)
    f = np.arange(WIN // 2 + 1) * SR / WIN
    lv, br, hi = np.zeros(n), np.zeros(n), np.zeros(n)
    m = (f >= 90) & (f <= 1500)
    lf = np.log2(f[m])
    for a in range(0, n, 2000):
        p = np.abs(np.fft.rfft(fr[a:a + 2000] * w, axis=1)) ** 2
        q = p[:, m]
        s = q.sum(1) + 1e-6
        lv[a:a + 2000] = np.log(s)
        br[a:a + 2000] = (q * lf).sum(1) / s
        hi[a:a + 2000] = np.log(p[:, f > 2000].sum(1) + 1e-6)
    on = np.maximum(hi - np.concatenate([np.repeat(hi[:1], 4), hi[:-4]])[:n], 0)
    return lv, br, on


def fit(y, w, beats):
    """Share of the weighted variance of y explained by a sine at each rate; beats = time axis in beats."""
    y = y - (w * y).sum() / w.sum()
    slope = beats - (w * beats).sum() / w.sum()
    y = y - slope * (w * slope * y).sum() / (w * slope * slope).sum()       # a filter opening slowly is no wobble
    var = (w * y * y).sum() + 1e-9
    out = np.zeros(len(RATES))
    for i, r in enumerate(RATES):
        A = np.stack([np.cos(2 * np.pi * r * beats), np.sin(2 * np.pi * r * beats), np.ones_like(beats)], 1)
        G = (A * w[:, None]).T @ A + 1e-6 * np.eye(3)
        c = np.linalg.solve(G, (A * w[:, None]).T @ y)
        out[i] = np.clip(1 - (w * (y - A @ c) ** 2).sum() / var, 0, 1)
    return out, np.sqrt(var / w.sum())


def wobble(x, period, step=0.25):
    """(time, rate, strength, depth) every `step` beats, from the two beats before each time."""
    lv, br, on = tracks(x)
    n = len(lv)
    span = int(round(2 * period * SR / HOP))
    thr = np.percentile(on, 90)
    hit = np.zeros(n)
    for k in np.flatnonzero(on > max(thr, 1.0)):
        hit[k:k + 12] = 1                                                    # 60 ms after a drum hit
    res = []
    for e in np.arange(span, n, step * period * SR / HOP).astype(int):
        s = slice(e - span, e)
        beats = np.arange(span) * HOP / SR / period
        loud = np.clip((lv[s] - lv[s].max() + 7) / 3, 0.05, 1)               # brightness means nothing in near silence
        w = 1 - 0.95 * hit[s]
        a, da = fit(lv[s], w, beats)
        b, db = fit(br[s], w * loud, beats)
        both = np.where(da > 0.15, a, 0) + np.where(db > 0.08, b, 0)
        i = int(np.argmax(both))
        res.append((e * HOP / SR, RATES[i], both[i] / max((da > 0.15) + (db > 0.08), 1), da))
    return np.array(res)


def bass_pitch(x, t, win=0.07):
    """Hz of the bass at time t (0 when unclear), from samples before t only."""
    a = x[max(0, int((t - win) * SR)):int(t * SR)][::1]
    if len(a) < win * SR * 0.9:
        return 0.0
    X = np.fft.rfft(a * np.hanning(len(a)), 16384)
    f = np.arange(len(X)) * SR / 16384
    X[f > 250] = 0
    X[f < 28] = 0
    r = np.fft.irfft(np.abs(X) ** 2)
    lo, hi = SR // 220, SR // 32
    k = lo + int(np.argmax(r[lo:hi]))
    return SR / k if r[k] > 0.45 * r[0] else 0.0


def slide(x, t, period):
    """Semitones the bass moved over the half beat before t; None when its pitch is unclear."""
    p = [bass_pitch(x, u) for u in np.linspace(t - 0.5 * period, t, 5)]
    if min(p) <= 0:
        return None
    s = 12 * np.log2(np.array(p) / p[0])
    return None if np.abs(np.diff(s)).max() > 7 else float(s[-1])


def synth(rate, bpm, kind, rng, drums=1.0, slide_st=0.0):
    """8 beats of a filtered saw bass wobbling `rate` times a beat (0 = steady), with kick, snare and hats."""
    P = 60 / bpm
    n = int(8 * P * SR)
    t = np.arange(n) / SR
    b = t / P
    f0 = rng.choice([41.2, 43.7, 46.2, 49.0, 55.0]) * 2 ** (slide_st * np.clip((b - 7) / 1, 0, 1) / 12)
    ph = 2 * np.pi * np.cumsum(f0 * np.ones(n)) / SR
    lfo = 0.5 - 0.5 * np.cos(2 * np.pi * (rate * b + rng.random())) if rate else np.full(n, 0.6)
    y = np.zeros(n)
    cut = 150 * 2 ** (3.2 * lfo) if kind != "level" else np.full(n, 700.0)
    for h in range(1, 40):
        fh = h * f0
        y += np.sin(h * ph + rng.random() * 6) / h / (1 + (fh / cut) ** 4)
    if kind != "filter":
        y *= 0.15 + 0.85 * lfo
    d = np.zeros(n)
    half = rng.random() < 0.5
    for k in range(8):
        i = int(k * P * SR)
        u = np.arange(min(n - i, SR // 4)) / SR
        if not half or k % 4 in (0,):
            d[i:i + len(u)] += 1.6 * np.sin(2 * np.pi * (45 * u + 40 * (1 - np.exp(-u * 30)) / 30 * 3)) * np.exp(-u * 14)
        if k % 4 == 2 or (not half and k % 2):
            d[i:i + len(u)] += rng.randn(len(u)) * np.exp(-u * 22) * 0.8 + 0.6 * np.sin(2 * np.pi * 190 * u) * np.exp(-u * 25)
        for q in (0, 0.5):
            j = int((k + q) * P * SR)
            u2 = np.arange(min(n - j, SR // 20)) / SR
            z = rng.randn(len(u2))
            d[j:j + len(u2)] += 0.3 * np.diff(z, prepend=0) * np.exp(-u2 * 90)
    return (0.25 * y + 0.35 * drums * d).astype(np.float32)


def test():
    rng = np.random.RandomState(0)
    for kind in ("filter", "level", "both"):
        row, conf = [], []
        for rate in RATES:
            ok = []
            for _ in range(12):
                bpm = rng.choice([128, 140, 150, 174])
                r = wobble(synth(rate, bpm, kind, rng), 60 / bpm)
                ok += list((r[8:, 1] == rate) & (r[8:, 2] > 0.35))
            row.append("%g: %.0f%%" % (rate, 100 * np.mean(ok)))
        for _ in range(24):
            bpm = rng.choice([128, 140, 150, 174])
            r = wobble(synth(0, bpm, kind, rng), 60 / bpm)
            conf += list(r[8:, 2] > 0.35)
        print("wobble by", kind, "| right rate, by cycles per beat:", ", ".join(row), "| steady bass called a wobble %.0f%%" % (100 * np.mean(conf)))
    for st in (-12, -5, -2, 0, 2, 5, 12):
        v = []
        for _ in range(20):
            bpm = rng.choice([128, 140, 150, 174])
            P = 60 / bpm
            v.append(slide(synth(0, bpm, "filter", rng, slide_st=st), 7.98 * P, P))
        g = [x for x in v if x is not None]
        print("slide of", st, "semitones in a beat, half of it in view | heard in %d of 20, median %s" % (len(g), "%.1f" % np.median(g) if g else "-"))


if __name__ == "__main__":
    if sys.argv[1] == "synth":
        test()
    else:
        import subprocess
        raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", sys.argv[2], "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
        for r in wobble(np.frombuffer(raw, np.float32), 60 / float(sys.argv[3])):
            print("%.2f s  %g per beat  strength %.2f  depth %.2f" % tuple(r))
