"""Turn teacher labels into training arrays for LJMusicNet.

Reads DATA/teacher/<id>/ (made by the offline teacher pipeline: demucs stems, Beat This
beats, drum hits, Basic Pitch notes) and the source audio from DATA/library/manifest.jsonl
(or DATA/extra), and writes DATA/model_data/<id>.npz with:
  x         (T, 64) float16  input features (features.py), one frame per 10 ms
  onsets    (T, 5)  uint8    kick, snare, hat, beat, downbeat (1 on the frame the event
                             enters the analysis window, and the frame after)
  stem_now  (T, 4)  float16  drums, bass, vocals, other level in dB relative to the
                             mix's causal running level, / 10
  future    (T, 15) float16  drums, bass, mix level at t + 0.5, 1, 2, 4, 8 s, same scale
  future_ok (T, 5)  uint8    1 where the horizon is still inside the track
  bass_pc, lead_pc (T,) int8 0..11 pitch class or 12 = none
  have      dict of which label groups exist

Usage: python build_dataset.py [--limit N]
"""
import glob
import re
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import features as F  # noqa: E402
from model import FUTURE_HORIZONS_S  # noqa: E402
import sections as S  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
OUT = os.path.join(DATA, "training", "model_data")
FPS = F.SR / F.HOP  # 100
HYPE_DELAY_S = 1.5   # comment time - moment reacted to (checked with validate_sections.py)
HYPE_SIGMA_S = 2.0


def frame_energy_db(mono):
    """10*log10 mean square over the same 2048-sample windows as the features."""
    n = len(mono) // F.HOP
    sq = np.concatenate([np.zeros(F.NFFT, np.float64), mono.astype(np.float64) ** 2])
    cs = np.concatenate([[0.0], np.cumsum(sq)])
    ends = (np.arange(n) + 1) * F.HOP + F.NFFT
    ms = (cs[ends] - cs[ends - F.NFFT]) / F.NFFT
    return 10 * np.log10(ms + 1e-10)


def running_ref(db, tau=4.0, silent=-60.0):
    a = 1 - np.exp(-1 / (FPS * tau))
    out = np.empty_like(db)
    acc, started = -20.0, False
    for i, v in enumerate(db):
        if v > silent:
            if not started:
                acc, started = v, True
            else:
                acc += a * (v - acc)
        out[i] = acc
    return out


def event_frames(times, n):
    y = np.zeros(n, np.uint8)
    for t in times:
        i = int(np.ceil(t * FPS)) - 1  # first frame whose window end >= t
        for j in (i, i + 1):
            if 0 <= j < n:
                y[j] = 1
    return y


def pc_track(notes, n, pick):
    out = np.full(n, 12, np.int8)
    if not notes:
        return out
    # For each frame choose among active notes with `pick` (min or max pitch).
    best = np.full(n, -1, np.int32)
    for s, e, p, *_ in notes:
        a, b = max(0, int(s * FPS)), min(n, int(np.ceil(e * FPS)))
        if b <= a:
            continue
        seg = best[a:b]
        if pick == "low":
            upd = (seg < 0) | (seg > p)
        else:
            upd = seg < p
        seg[upd] = p
    m = best >= 0
    out[m] = best[m] % 12
    return out


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def sources():
    src = {}
    man = os.path.join(DATA, "songs", "library", "manifest.jsonl")
    if os.path.exists(man):
        for line in open(man, encoding="utf-8"):
            try:
                d = json.loads(line)
                src[str(d["id"])] = lib_path(d["path"])
            except Exception:
                pass
    for f in glob.glob(os.path.join(DATA, "songs", "extra", "*")):
        name = os.path.splitext(os.path.basename(f))[0]
        src["x_" + re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")] = f
    return src


def find_stem(tdir, name):
    for sub in ("stems", ""):
        for ext in ("flac", "wav", "mp3", "ogg"):
            p = os.path.join(tdir, sub, f"{name}.{ext}")
            if os.path.exists(p):
                return p
    return None


def notes_of(tdir, stem):
    d = load_json(os.path.join(tdir, f"notes_{stem}.json"))
    if isinstance(d, dict):
        d = d.get("notes", [])
    return d or []


def build_one(tid, audio_path, tdir):
    mono = F.load_mono48(audio_path)
    x = F.features(mono)
    n = len(x)
    have = {}

    onsets = np.zeros((n, 5), np.uint8)
    dr = load_json(os.path.join(tdir, "drums.json"))
    if dr:
        for k, name in enumerate(("kick", "snare", "hat")):
            onsets[:, k] = event_frames(dr.get(name, []), n)
        have["drums"] = 1
    bt = load_json(os.path.join(tdir, "beats.json"))
    stc = load_json(os.path.join(tdir, "structure.json"))
    beats, downs = S.grid(bt, stc)
    if len(beats):
        onsets[:, 3] = event_frames(beats, n)
        onsets[:, 4] = event_frames(downs, n)
        have["beats"] = 1

    mix_db = frame_energy_db(mono)
    ref = running_ref(mix_db)
    stem_db = {}
    for s in ("drums", "bass", "vocals", "other"):
        p = find_stem(tdir, s)
        if p:
            sm = F.load_mono48(p)
            sm = np.pad(sm, (0, max(0, len(mono) - len(sm))))[: len(mono)]
            stem_db[s] = frame_energy_db(sm)
    stem_now = np.zeros((n, 4), np.float16)
    if len(stem_db) == 4:
        for k, s in enumerate(("drums", "bass", "vocals", "other")):
            stem_now[:, k] = np.clip((stem_db[s] - ref) / 10.0, -5, 2)
        have["stems"] = 1

    future = np.zeros((n, 15), np.float16)
    future_ok = np.zeros((n, 5), np.uint8)
    series = [stem_db.get("drums"), stem_db.get("bass"), mix_db]
    if series[0] is not None and series[1] is not None:
        half = int(0.25 * FPS)
        for si, db in enumerate(series):
            lin = 10 ** (db / 10)
            cs = np.concatenate([[0.0], np.cumsum(lin)])
            for hi, h in enumerate(FUTURE_HORIZONS_S):
                c = np.arange(n) + int(h * FPS)
                a, b = np.clip(c - half, 0, n), np.clip(c + half, 0, n)
                ok = c + half < n
                mean = (cs[b] - cs[a]) / np.maximum(b - a, 1)
                fut = 10 * np.log10(mean + 1e-10)
                future[:, si * 5 + hi] = np.clip((fut - ref) / 10.0, -5, 2)
                future_ok[:, hi] = ok
        have["future"] = 1

    nb = notes_of(tdir, "bass")
    nv = notes_of(tdir, "vocals")
    no = notes_of(tdir, "other")
    bass_pc = pc_track(nb, n, "low")
    lead_v = pc_track(nv, n, "high")
    lead_o = pc_track(no, n, "high")
    lead_pc = np.where(lead_v < 12, lead_v, lead_o).astype(np.int8)
    if nb or nv or no:
        have["notes"] = 1

    # Sections, drop starts and time-to-drop (sections.py), when stems and a grid exist.
    section = np.zeros(n, np.int8)
    drop_on = np.zeros(n, np.uint8)
    ttd = np.full(n, 32.0, np.float16)
    if "drums" in stem_db and "bass" in stem_db and len(downs) >= 4:
        bounds = [g["start"] for g in (stc or {}).get("segments", [])]
        section, starts, _ = S.label(mix_db, stem_db["drums"], stem_db["bass"], downs, bounds, n)
        drop_on = event_frames(starts, n)
        ttd = S.time_to_next(n, starts).astype(np.float16)
        have["sections"] = 1

    # Key: tonic * 2 + minor, from the key CNN per 30 s window (global key elsewhere); -100 = unknown.
    key = np.full(n, -100, np.int16)
    kc = load_json(os.path.join(tdir, "key_cnn.json"))
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    flats = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}

    def key_id(k):
        try:
            root, mode = k.split()
            root = flats.get(root, root)
            return names.index(root) * 2 + (1 if mode.lower().startswith("min") else 0)
        except Exception:
            return -100
    if kc and kc.get("global"):
        g = key_id(kc["global"]["key"])
        if kc["global"].get("conf", 1) >= 0.3:
            key[:] = g
        for w in kc.get("windows", []):
            if w.get("conf", 0) >= 0.5:
                key[int(w["start"] * FPS):int(w["end"] * FPS)] = key_id(w["key"])
        have["key"] = 1

    # Hype: density of listeners' timed comments (SoundCloud pins each comment to the
    # moment it was written), moved back by the reaction delay and smoothed.
    hype = np.zeros(n, np.float16)
    cp = os.path.join(DATA, "songs", "library", "comments", tid + ".json")
    if os.path.exists(cp):
        cs = [c["t"] for c in json.load(open(cp, encoding="utf-8")) if c.get("t") is not None and c.get("src") == "sc_timed"]
        if len(cs) >= 30:
            h = np.zeros(n, np.float64)
            for t in cs:
                i = int((t - HYPE_DELAY_S) * FPS)
                if 0 <= i < n:
                    h[i] += 1
            k = np.exp(-0.5 * (np.arange(-600, 601) / (HYPE_SIGMA_S * FPS)) ** 2)
            h = np.convolve(h, k, mode="same")
            # The first seconds collect "first!" comments: ignore them.
            h[: int(5 * FPS)] = np.minimum(h[: int(5 * FPS)], np.percentile(h, 50))
            hype = np.clip(h / max(np.percentile(h, 97), 1e-6), 0, 1.5).astype(np.float16)
            have["hype"] = 1

    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(OUT, tid + ".partial")
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, x=x.astype(np.float16), onsets=onsets, stem_now=stem_now,
                        future=future, future_ok=future_ok, bass_pc=bass_pc, lead_pc=lead_pc,
                        section=section, drop_on=drop_on, ttd=ttd, hype=hype, key=key,
                        have=json.dumps(have),
                        # Raw inputs of the section labeller, so it can be re-tuned quickly.
                        aux_mix_db=mix_db.astype(np.float16),
                        aux_drums_db=stem_db.get("drums", np.zeros(n)).astype(np.float16),
                        aux_bass_db=stem_db.get("bass", np.zeros(n)).astype(np.float16),
                        aux_downbeats=np.asarray(downs, np.float32),
                        aux_bounds=np.asarray([g["start"] for g in (stc or {}).get("segments", [])], np.float32))
    os.replace(tmp, os.path.join(OUT, tid + ".npz"))
    return have


def _job(args):
    tid, path, tdir = args
    try:
        return tid, build_one(tid, path, tdir), None
    except Exception as e:
        return tid, None, repr(e)


def pending():
    src = sources()
    dirs = sorted(glob.glob(os.path.join(DATA, "training", "teacher_gt", "*"))) + sorted(glob.glob(os.path.join(DATA, "training", "teacher", "*")))
    todo = []
    for tdir in dirs:
        tid = os.path.basename(tdir)
        if not os.path.isdir(tdir):
            continue
        sp = os.path.join(tdir, "source.txt")
        if os.path.exists(sp):
            src[tid] = open(sp).read().strip()
        if tid not in src or os.path.exists(os.path.join(OUT, tid + ".npz")):
            continue
        if not os.path.exists(os.path.join(tdir, "beats.json")) or not (
                os.path.exists(os.path.join(tdir, "done")) or os.path.exists(os.path.join(tdir, "structure.json"))):
            continue  # teacher still working on it
        todo.append((tid, src[tid], tdir))
    return todo


def main():
    """python build_dataset.py [--watch] : with --watch keep picking up new teacher output."""
    import time
    from multiprocessing import Pool
    watch = "--watch" in sys.argv
    with Pool(6) as pool:
        idle = 0
        while True:
            todo = pending()
            for tid, have, err in pool.imap_unordered(_job, todo):
                print(tid, have if have is not None else "FAILED " + str(err), flush=True)
            if not watch:
                break
            idle = idle + 1 if not todo else 0
            if idle > 40:
                break
            time.sleep(60)


if __name__ == "__main__":
    main()
