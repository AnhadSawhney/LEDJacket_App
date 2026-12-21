"""Input features for the small causal music model.

This must match music_analyzer/engine/src/neural_frontend.cpp exactly. The C++ side loads the mel
filterbank from the model file, so only the framing, window, power scaling, log and
gain normalisation are duplicated, and they are simple.

Per 10 ms hop (hop = sample_rate / 100), at 48 kHz:
  * mono mix of the last 2048 samples, periodic Hann window
  * power spectrum, scaled so a full-scale sine reads about 1 (scale = 2 / sum(window))
  * 64 mel bands, 30 Hz - 16 kHz (Slaney-style triangles, area-normalised)
  * x = ln(mel + 1e-9)
  * gain normalisation: g = EMA over non-silent frames of mean(x), time constant 4 s,
    starting at the first non-silent frame's mean (-8 before that); output x - g
The model sees x - g, clipped to [-20, 20].
"""
import numpy as np

SR = 48000
HOP = 480
NFFT = 2048
NMEL = 64
FMIN, FMAX = 30.0, 16000.0
GAIN_TAU_S = 4.0
EPS = 1e-9


def hz_to_mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f) / 700.0)


def mel_to_hz(m):
    return 700.0 * (10 ** (np.asarray(m) / 2595.0) - 1.0)


def mel_filterbank(sr=SR, nfft=NFFT, nmel=NMEL, fmin=FMIN, fmax=FMAX):
    freqs = np.arange(nfft // 2 + 1) * sr / nfft
    pts = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), nmel + 2))
    fb = np.zeros((nmel, len(freqs)), np.float32)
    for i in range(nmel):
        lo, c, hi = pts[i], pts[i + 1], pts[i + 2]
        up = (freqs - lo) / max(c - lo, 1e-6)
        down = (hi - freqs) / max(hi - c, 1e-6)
        fb[i] = np.maximum(0, np.minimum(up, down))
        # Low bands are narrower than one FFT bin: make sure each gets the nearest bin.
        if fb[i].sum() == 0:
            fb[i, int(round(c * nfft / sr))] = 1.0
        fb[i] /= fb[i].sum()
    return fb


_FB = None


def logmel(mono, sr=SR):
    """mono float32 audio at `sr` -> (frames, NMEL) raw log-mel, one frame per hop.
    Frame i covers the 2048 samples ending at sample (i + 1) * hop, like the C++ code,
    which analyses after each completed hop (zero history before the start)."""
    global _FB
    assert sr == SR, "resample to 48 kHz first"
    if _FB is None:
        _FB = mel_filterbank()
    n = len(mono) // HOP
    pad = np.concatenate([np.zeros(NFFT, np.float32), mono.astype(np.float32)])
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(NFFT) / NFFT)).astype(np.float32)
    scale = 2.0 / win.sum()
    # frame i: samples [(i+1)*HOP - NFFT, (i+1)*HOP) of the original = pad[(i+1)*HOP : (i+1)*HOP + NFFT]
    idx = (np.arange(n)[:, None] + 1) * HOP + np.arange(NFFT)[None, :]
    out = np.empty((n, NMEL), np.float32)
    for a in range(0, n, 2048):
        fr = pad[idx[a:a + 2048]] * win
        spec = np.fft.rfft(fr, axis=1) * scale
        p = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
        out[a:a + 2048] = np.log(p @ _FB.T + EPS)
    return out


SILENT_MEAN = -17.0   # frames whose mean log-mel is below this are treated as silence
GAIN_INIT = -8.0


def gain_normalize(x, hop_s=HOP / SR, tau=GAIN_TAU_S):
    """Causal gain normalisation. The running level only follows non-silent frames, and
    it jumps to the first non-silent frame's level instead of fading in from the start."""
    a = 1.0 - np.exp(-hop_s / tau)
    m = x.mean(axis=1)
    g = np.empty_like(m)
    acc, started = GAIN_INIT, False
    for i, v in enumerate(m):
        if v > SILENT_MEAN:
            if not started:
                acc, started = v, True
            else:
                acc += a * (v - acc)
        g[i] = acc
    return np.clip(x - g[:, None], -20, 20)


def features(mono, sr=SR):
    return gain_normalize(logmel(mono, sr))


def load_mono48(path):
    """Decode any audio file to 48 kHz mono float32 with ffmpeg."""
    import subprocess
    import time
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # console-less parents on Windows
    for attempt in range(4):
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le",
                            "-"], capture_output=True, stdin=subprocess.DEVNULL, creationflags=flags)
        if r.returncode == 0:
            break
        time.sleep(2 + 3 * attempt)
    else:
        raise RuntimeError(f"ffmpeg failed ({r.returncode}) on {path}: {r.stderr[-300:]!r}")
    raw = r.stdout
    return np.frombuffer(raw, np.float32).copy()
