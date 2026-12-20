"""Offline EDM section labeller (teacher for the section / drop heads).

Uses things the offline teachers measure well: stem levels (drums, bass), the beat and
bar grid, and All-In-One segment boundaries. Rules follow the bass-music conventions in
DATA/groundtruth/edm_structure.md: a drop is where the bass and kick come back at full
level, a build-up is the stretch right before it, intro / outro are the quiet ends,
breaks are quiet stretches in between. Validated against human drop labels in
validate_sections.py.

Classes: 0 silence, 1 intro, 2 build, 3 drop, 4 break, 5 outro.
"""
import numpy as np

SECTIONS = ["silence", "intro", "build", "drop", "break", "outro"]
FPS = 100.0


def grid(beats_json, structure_json):
    """Beats and downbeats on the charted (full-time) grid."""
    beats, downs = None, None
    if beats_json and beats_json.get("beats_source") == "constant_grid_fit":
        # Constant-tempo grid fitted to Beat This, downbeat phase already voted.
        return np.asarray(beats_json["beats"], float), np.asarray(beats_json.get("downbeats", []), float)
    if structure_json and structure_json.get("beats_edm"):
        beats = np.asarray(structure_json["beats_edm"], float)
        downs = np.asarray(structure_json.get("downbeats", []), float)
    elif beats_json:
        beats = np.asarray(beats_json.get("beats", []), float)
        downs = np.asarray(beats_json.get("downbeats", []), float)
    if beats is None or len(beats) < 8:
        return np.asarray([]), np.asarray([])
    # Downbeats = every 4th beat, phase chosen by the teacher's downbeats.
    if len(downs):
        idx = np.searchsorted(beats, downs).clip(0, len(beats) - 1)
        votes = np.bincount(idx % 4, minlength=4)
        ph = int(votes.argmax())
    else:
        ph = 0
    return beats, beats[ph::4]


PARAMS = dict(drop_thr=-7.0, step_db=6.0, pre_bars=8, min_drop_bars=4)


def label(mix_db, drums_db, bass_db, downbeats, boundaries, n, params=None):
    P = dict(PARAMS, **(params or {}))
    """Per-frame section ids (int8), drop-start frames, and the drop segment list."""
    sec = np.zeros(n, np.int8)
    if len(downbeats) < 4:
        return sec, [], []
    bars = np.concatenate([downbeats, [downbeats[-1] + np.median(np.diff(downbeats))]])
    bf = (bars * FPS).astype(int).clip(0, n)

    def bar_mean(db):
        lin = 10 ** (db / 10)
        cs = np.concatenate([[0], np.cumsum(lin)])
        a, b = bf[:-1], np.maximum(bf[1:], bf[:-1] + 1).clip(max=n)
        return 10 * np.log10((cs[b] - cs[a]) / np.maximum(b - a, 1) + 1e-10)
    md, dd, bd = bar_mean(mix_db), bar_mean(drums_db), bar_mean(bass_db)
    rel = lambda x: x - np.percentile(x, 90)
    rm, rd, rb = rel(md), rel(dd), rel(bd)
    inten = np.maximum(np.minimum(rd, rb), -30)  # both drums and bass must be up for a drop

    nb = len(md)
    cut = np.zeros(nb + 1, bool)
    cut[0] = cut[nb] = True
    for t in boundaries:
        k = int(np.argmin(np.abs(bars - t)))
        if abs(bars[k] - t) < 1.0:
            cut[k] = True
    for k in range(1, nb):  # big intensity jumps are boundaries too
        if abs(inten[k] - inten[k - 1]) > 8 and abs(np.median(inten[k:k + 2]) - np.median(inten[max(0, k - 2):k])) > 6:
            cut[k] = True
    edges = np.flatnonzero(cut)
    segs = []
    for a, b in zip(edges[:-1], edges[1:]):
        segs.append(dict(a=int(a), b=int(b), inten=float(np.median(inten[a:b])), mix=float(np.median(rm[a:b]))))
    for s in segs:
        s["drop"] = s["inten"] > P["drop_thr"] and (s["b"] - s["a"]) >= P["min_drop_bars"]
    # A drop must arrive: the bars before it are clearly quieter (the build / breakdown),
    # unless the bars right before are already drop (then it continues the drop).
    for i, s in enumerate(segs):
        if s["drop"] and not (i > 0 and segs[i - 1]["drop"]):
            pre = inten[max(0, s["a"] - P["pre_bars"]):s["a"]]
            if s["a"] == 0 or len(pre) == 0 or np.median(pre) > s["inten"] - P["step_db"]:
                s["drop"] = False
    # A short non-drop stretch (< 4 bars) between two drops is a fill or switch-up inside
    # one drop, not a new section.
    for i in range(1, len(segs) - 1):
        s = segs[i]
        if not s["drop"] and segs[i - 1]["drop"] and segs[i + 1]["drop"] and s["b"] - s["a"] < 4:
            s["drop"] = True
    merged = []
    for s in segs:
        if merged and merged[-1]["drop"] == s["drop"]:
            merged[-1]["b"] = s["b"]
        else:
            merged.append(dict(s))
    segs = merged
    # Merge a short non-drop gap (< 2 bars) between two drops into the drop (fills, pre-drop gaps
    # inside a drop) - but a 1-2 bar gap before a drop stays (that is the pre-drop).
    bar_lab = np.full(nb, 4, np.int8)
    drop_idx = [i for i, s in enumerate(segs) if s["drop"]]
    for i in drop_idx:
        bar_lab[segs[i]["a"]:segs[i]["b"]] = 3
    if drop_idx:
        first, last = segs[drop_idx[0]]["a"], segs[drop_idx[-1]]["b"]
        for k in range(nb):
            if bar_lab[k] != 3:
                bar_lab[k] = 1 if k < first else (5 if k >= last else 4)
        # Build-ups: up to 16 bars before each drop start that are not drop.
        for i in drop_idx:
            a = segs[i]["a"]
            if a > 0 and bar_lab[a - 1] != 3:
                prev = next(s for s in segs if s["b"] == a)
                length = prev["b"] - prev["a"]
                blen = length if length <= 16 else 8
                bar_lab[max(prev["a"], a - blen):a] = 2
    else:
        bar_lab[:] = 4
    for k in range(nb):
        sec[bf[k]:bf[k + 1]] = bar_lab[k]
    sec[:bf[0]] = bar_lab[0] if bf[0] < n else 0
    sec[bf[-1]:] = 5 if drop_idx else 4
    sec[mix_db < -55] = 0
    drop_starts = []
    for i in drop_idx:
        a = segs[i]["a"]
        if a == 0 or bar_lab[a - 1] != 3:
            drop_starts.append(float(bars[a]))
    return sec, drop_starts, [(float(bars[segs[i]["a"]]), float(bars[segs[i]["b"]])) for i in drop_idx]


def time_to_next(n, starts, cap=32.0):
    """Seconds until the next start (capped), per frame; cap when none is coming."""
    out = np.full(n, cap, np.float32)
    t = np.arange(n) / FPS
    for s in sorted(starts, reverse=True):
        m = t <= s
        out[m] = np.minimum(out[m], s - t[m])
    return np.minimum(out, cap)
