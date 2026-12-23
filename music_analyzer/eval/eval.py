"""Score the music analysis engine against labelled music.

The audio and the labels are not in this repository. They live in a data folder
(LEDJacket_music on the external drive, see lj_data.py).

Sources of truth, best first:
  * mshoxxDB (CC BY-NC-SA): 18 electronic tracks with stems, per-instrument MIDI and tempo.
    Beats and downbeats come from the MIDI tempo map, drum hits from the isolated drum stem.
  * GiantSteps tempo / key (Beatport EDM previews): human BPM and key labels.
  * Any other audio (data/extra/*.wav|mp3|flac): labels from offline reference models
    ("teachers"): Beat This! for beats and downbeats, Demucs for the drum stem.

Commands (run with the data folder's venv python):
  python eval.py prepare   decode audio, compute reference labels (cached)
  python eval.py run       run music_offline over everything (writes engine CSVs)
  python eval.py score     print the score table
  python eval.py all       all three
"""
import csv
import glob
import json
import os
import re
import hashlib
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
CACHE = os.path.join(DATA, "work", "cache")
ENGINE = os.environ.get("LJ_MUSIC_OFFLINE",
                        os.path.join(REPO, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe"))
KEYS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


# ----------------------------------------------------------------------------- items

def items():
    """Every labelled track: dict(id, set, audio, bpm?, key?, midi?, drums_stem?)."""
    out = []
    ms = os.path.join(DATA, "songs", "mshoxxdb")
    if os.path.isdir(ms):
        with open(os.path.join(ms, "metadata.csv"), encoding="utf-8") as f:
            for row in csv.DictReader(f):
                d = os.path.join(ms, f"{row['title']}_v{row['version']}")
                base = os.path.join(d, os.path.basename(d))
                if not os.path.exists(base + ".flac"):
                    continue
                # Same split as music_analyzer/model/train.py: a third is never trained on.
                held = int(hashlib.md5(("msx_" + row["title"]).encode()).hexdigest(), 16) % 3 == 0
                out.append(dict(id="ms_" + row["title"], set="mshoxxdb-test" if held else "mshoxxdb-train",
                                audio=base + ".flac",
                                bpm=float(row["bpm_min"]) if row["bpm_min"] == row["bpm_max"] else None,
                                midis=sorted(glob.glob(os.path.join(d, "*.mid"))),
                                drums_stem=base + "_drums.flac" if os.path.exists(base + "_drums.flac") else None,
                                meter=row["time_signature"]))
    gs = os.path.join(DATA, "songs", "giantsteps")
    for kind in ("tempo", "key"):
        for mp3 in sorted(glob.glob(os.path.join(gs, kind, "audio", "*.mp3"))):
            stem = os.path.basename(mp3)[:-4]  # e.g. 1030011.LOFI
            it = dict(id=f"gs{kind}_{stem.split('.')[0]}", set=f"giantsteps-{kind}", audio=mp3)
            if kind == "tempo":
                p = os.path.join(gs, "tempo", "annotations_v2", "tempo", stem + ".bpm")
                if os.path.exists(p):
                    it["bpm"] = float(open(p).read().split()[0])
            else:
                p = os.path.join(gs, "key", "annotations", "key", stem + ".key")
                if os.path.exists(p):
                    it["key"] = open(p).read().strip()
            out.append(it)
    # Held-out tracks of the user's own library, labelled by the offline teachers
    # (same split as music_analyzer/model/train.py: md5(id) % 10 == 0).
    idx = os.path.join(DATA, "training", "teacher", "index.jsonl")
    man = os.path.join(DATA, "songs", "library", "manifest.jsonl")
    if os.path.exists(idx) and os.path.exists(man):
        paths = {}
        for line in open(man, encoding="utf-8"):
            try:
                d = json.loads(line)
                paths[str(d["id"])] = lib_path(d["path"])
            except Exception:
                pass
        for line in open(idx, encoding="utf-8"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            tid = str(d["id"])
            if tid in paths and d.get("complete") and int(hashlib.md5(tid.encode()).hexdigest(), 16) % 10 == 0:
                out.append(dict(id="lib_" + tid, set="library-val", audio=paths[tid],
                                teacher=os.path.join(DATA, "training", "teacher", tid), title=d.get("title")))
    # Yadati et al. 2018: CC-licensed SoundCloud EDM with expert drop / build / break labels.
    yl = os.path.join(DATA, "groundtruth", "yadati", "labels.jsonl")
    if os.path.exists(yl):
        for line in open(yl, encoding="utf-8"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            test = int(hashlib.md5(("yd_" + str(d["id"])).encode()).hexdigest(), 16) % 3 == 0
            if d.get("path"):
                d["path"] = lib_path(d["path"])
            if test and d.get("path") and os.path.exists(d["path"]):
                ev = d.get("events", [])
                out.append(dict(id="yd_" + re.sub(r"[^A-Za-z0-9]+", "_", str(d["id"]))[:60], set="yadati", audio=d["path"],
                                drops=sorted(e["t"] for e in ev if e.get("type") == "drop"),
                                builds=sorted(e["t"] for e in ev if e.get("type") in ("build", "buildup_start"))))
    # EDM-CUE: DJ-verified rekordbox beat grids (constant tempo) for tracks found on SoundCloud.
    # A third (md5 % 3 == 0) is held out from any training.
    ec = os.path.join(DATA, "groundtruth", "edm_cue")
    if os.path.exists(os.path.join(ec, "train.parquet")):
        audio = {os.path.splitext(os.path.basename(a))[0]: a for a in glob.glob(os.path.join(ec, "audio", "*"))
                 if not a.endswith(".part")}
        if audio:
            import pyarrow.parquet as pq
            for r in (pq.read_table(os.path.join(ec, "train.parquet")).to_pylist() +
                      pq.read_table(os.path.join(ec, "valid.parquet")).to_pylist()):
                a = audio.get(str(r["id"]))
                if a and r["beat_grid"]:
                    held = int(hashlib.md5(("ec_" + str(r["id"])).encode()).hexdigest(), 16) % 3 == 0
                    out.append(dict(id="ec_%d" % r["id"], set="edmcue-test" if held else "edmcue-train", audio=a,
                                    grid=r["beat_grid"], duration=r["duration"]))
    for f in sorted(glob.glob(os.path.join(DATA, "songs", "extra", "*"))):
        if f.lower().endswith((".wav", ".mp3", ".flac")):
            name = os.path.splitext(os.path.basename(f))[0]
            out.append(dict(id="x_" + "".join(c if c.isalnum() else "_" for c in name)[:40], set="extra", audio=f))
    return out


def wav_path(it):
    return os.path.join(CACHE, "wav", it["id"] + ".wav")


def ref_path(it):
    return os.path.join(CACHE, "ref", it["id"] + ".json")


# LJ_TAG names an experiment (engine CSVs go to cache/engine_<tag>); LJ_ENGINE_ARGS adds
# arguments to music_offline, e.g. "--model x.ljnet --set nn_beat_weight=2".
TAG = os.environ.get("LJ_TAG", "")
ENGINE_ARGS = os.environ.get("LJ_ENGINE_ARGS", "").split()


def engine_dir():
    return os.path.join(CACHE, "engine" + ("_" + TAG if TAG else ""))


def engine_csv(it):
    return os.path.join(engine_dir(), it["id"] + ".csv")


# ----------------------------------------------------------------------------- prepare

def decode(src, dst, sr=48000, ch=2):
    if os.path.exists(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-ar", str(sr), "-ac", str(ch), "-c:a", "pcm_s16le", dst],
                   check=True)


def midi_reference(midis):
    """Beats, downbeats and note lists from the per-instrument MIDI files of one piece."""
    import pretty_midi
    pretty_midi.pretty_midi.MAX_TICK = 1e10  # some DAW exports end with a far-away marker
    beats = downbeats = None
    notes = {}
    for m in midis:
        pm = pretty_midi.PrettyMIDI(m)
        if beats is None:
            beats = pm.get_beats().tolist()
            downbeats = pm.get_downbeats().tolist()
        role = os.path.splitext(os.path.basename(m))[0].split("_")[-1]
        notes[role] = [(n.start, n.end, n.pitch) for inst in pm.instruments for n in inst.notes]
    # Key estimate from the pitch-class histogram of all melodic notes, weighted by duration.
    hist = np.zeros(12)
    for role, ns in notes.items():
        for s, e, p in ns:
            hist[p % 12] += e - s
    return beats, downbeats, notes, hist.tolist()


def drum_hits(stem_wav):
    """Kick / snare / hat times from an isolated drum stem: onsets, classified by the band
    whose energy jumps most at the onset."""
    import librosa
    y, sr = librosa.load(stem_wav, sr=44100, mono=True)
    hop = 256
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 2
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)
    bands = {"kick": (30, 150), "snare": (150, 5000), "hat": (6000, 16000)}
    env = {}
    for k, (lo, hi) in bands.items():
        e = np.log1p(1e3 * S[(f >= lo) & (f < hi)].sum(axis=0))
        env[k] = np.maximum(0, np.diff(e, prepend=e[0]))
    onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    on = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=hop, units="frames")
    out = {k: [] for k in bands}
    for fr in on:
        w = slice(max(0, fr - 1), fr + 3)
        jumps = {k: env[k][w].max() for k in bands}
        t = float(librosa.frames_to_time(fr, sr=sr, hop_length=hop))
        # Normalise each band's jump by its typical size so the bands compete fairly.
        for k in bands:
            if jumps[k] > 0.5 * np.percentile(env[k][on], 75):
                out[k].append(t)
    return out


_beat_model = None


def teacher_beats(wav):
    global _beat_model
    from beat_this.inference import File2Beats
    if _beat_model is None:
        import torch
        _beat_model = File2Beats(checkpoint_path="final0", device="cuda" if torch.cuda.is_available() else "cpu",
                                 dbn=False)
    b, d = _beat_model(wav)
    return list(map(float, b)), list(map(float, d))


def teacher_drums(it):
    out_dir = os.path.join(CACHE, "stems")
    drums = os.path.join(out_dir, "htdemucs", it["id"], "drums.wav")
    if not os.path.exists(drums):
        subprocess.run([sys.executable, "-m", "demucs", "-n", "htdemucs", "--two-stems=drums", "-o", out_dir,
                        wav_path(it)], check=True, stdout=subprocess.DEVNULL)
    return drum_hits(drums)


def prepare(only=None):
    for it in items():
        if only and only not in it["set"]:
            continue
        decode(it["audio"], wav_path(it), ch=1 if it["set"] == "yadati" else 2)
        rp = ref_path(it)
        if os.path.exists(rp) and it["set"] != "library-val" and not (it["set"].startswith("edmcue") and os.environ.get("LJ_REDO_EDMCUE")):
            continue
        try:
            ref = make_ref(it)
        except Exception as e:  # keep going; report the item
            print("ref FAILED", it["id"], e)
            continue
        os.makedirs(os.path.dirname(rp), exist_ok=True)
        with open(rp, "w") as f:
            json.dump(ref, f)
        print("ref", it["id"])


def edmcue_ref(it, ref):
    """Beats from the rekordbox grid: its tempo is exact (it matches offline Beat This! on
    the same upload to 1e-5), but the SoundCloud upload can start earlier or later than
    the file the DJ analysed, so the phase comes from offline Beat This! beats: the grid
    is shifted to put the most of them within 30 ms. Tracks where under 80 % of them fit
    (a different edit, or a tempo change) are marked unusable. Downbeats: the bar position
    that best matches Beat This! downbeats."""
    g = it["grid"]
    tp = os.path.join(CACHE, "teacher_beats", it["id"] + ".json")
    if not os.path.exists(tp):
        b, d = teacher_beats(wav_path(it))
        os.makedirs(os.path.dirname(tp), exist_ok=True)
        json.dump(dict(beats=b, downbeats=d), open(tp, "w"))
    t = json.load(open(tp))
    tb, td = np.array(t["beats"]), np.array(t["downbeats"])
    tb = tb[tb > 5]
    P = 60.0 / g["bpm"]
    best = (-1.0, 0.0)
    for off in np.arange(0, P, 0.001):
        ph = ((tb - g["start_pos"] - off) / P + 0.5) % 1 - 0.5
        best = max(best, (float(np.mean(np.abs(ph * P) < 0.03)), off))
    t0 = g["start_pos"] + best[1]
    t0 -= np.floor(t0 / P) * P
    import soundfile as sf
    dur = sf.info(wav_path(it)).duration
    beats = np.arange(t0, dur, P)
    k0 = max(range(4), key=lambda k: sum(np.min(np.abs(beats[k::4][:, None] - td[None, :]), 1) < 0.05) if len(td) else 0)
    ref.update(bpm=float(g["bpm"]), beats=list(map(float, beats)), downbeats=list(map(float, beats[k0::4])),
               beats_source="rekordbox tempo, Beat This! phase", grid_fit=best[0], usable=bool(best[0] >= 0.8))
    return ref


def make_ref(it):
        ref = {k: it.get(k) for k in ("bpm", "key")}
        if it["set"] == "yadati":
            ref.update(drops=it["drops"], builds=it["builds"])
            return ref
        if it["set"] == "library-val":
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "model"))
            import sections as S
            T = it["teacher"]
            ld = lambda n: json.load(open(os.path.join(T, n))) if os.path.exists(os.path.join(T, n)) else None
            bj, sj, dj, kj = ld("beats.json"), ld("structure.json"), ld("drums.json"), ld("key_cnn.json")
            b, d = S.grid(bj, sj)
            ref.update(beats=list(map(float, b)), downbeats=list(map(float, d)), beats_source="teacher grid")
            if bj and bj.get("bpm_edm"):
                ref["bpm"] = float(bj["bpm_edm"])
            if dj:
                ref["drums"] = {k: dj.get(k, []) for k in ("kick", "snare", "hat")}
                ref["drums_source"] = "adtof"
            if kj and kj.get("global", {}).get("conf", 0) >= 0.4:
                ref["key"] = kj["global"]["key"]
            return ref
        if it["set"].startswith("edmcue"):
            return edmcue_ref(it, ref)
        if it["set"].startswith("mshoxxdb"):
            beats, downbeats, notes, hist = midi_reference(it["midis"])
            ref.update(beats=beats, downbeats=downbeats, pc_hist=hist, beats_source="midi",
                       melody=notes.get("mel1", []), bass=next((v for k, v in notes.items() if k.startswith("bass")), []))
            if it.get("drums_stem"):
                ref["drums"] = drum_hits(it["drums_stem"])
                ref["drums_source"] = "stem"
        else:
            b, d = teacher_beats(wav_path(it))
            ref.update(beats=b, downbeats=d, beats_source="beat_this")
            if it["set"] == "extra":
                ref["drums"] = teacher_drums(it)
                ref["drums_source"] = "demucs"
        return ref


# ----------------------------------------------------------------------------- run

def run(only=None):
    os.makedirs(engine_dir(), exist_ok=True)
    from concurrent.futures import ThreadPoolExecutor
    todo = [it for it in items() if (not only or only in it["set"]) and os.path.exists(wav_path(it))]

    def one(it):
        subprocess.run([ENGINE, wav_path(it), "--csv", engine_csv(it), "--quiet"] + ENGINE_ARGS, check=True,
                       stdout=subprocess.DEVNULL)
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, todo))


# ----------------------------------------------------------------------------- score

def load_engine(path):
    d = np.genfromtxt(path, delimiter=",", names=True)
    return d


def fired_times(d, col):
    return d["time"][d[col] > 0.5]


def best_offset(est, ref, window=0.15):
    """Median signed error (est - ref) of matched events: the engine's latency."""
    if len(est) == 0 or len(ref) == 0:
        return 0.0
    idx = np.searchsorted(ref, est)
    errs = []
    for e, i in zip(est, idx):
        cands = [ref[j] for j in (i - 1, i) if 0 <= j < len(ref)]
        c = min(cands, key=lambda r: abs(r - e))
        if abs(c - e) < window:
            errs.append(e - c)
    return float(np.median(errs)) if errs else 0.0


def key_label(root, minor):
    return f"{KEYS[int(root)]} {'minor' if minor else 'major'}"


def score(only=None, verbose=False):
    import mir_eval
    rows = []
    for it in items():
        if only and only not in it["set"]:
            continue
        if not (os.path.exists(engine_csv(it)) and os.path.exists(ref_path(it))):
            continue
        ref = json.load(open(ref_path(it)))
        if ref.get("usable") is False:
            continue
        d = load_engine(engine_csv(it))
        t = d["time"]
        r = dict(id=it["id"], set=it["set"])
        if ref.get("drops"):
            # Drops: the model's drop head when present, else the DSP release detector.
            if "nn_drop" in d.dtype.names:
                p_, last, est = d["nn_drop"], -1e9, []
                for i in range(1, len(p_) - 1):
                    if p_[i] >= 0.5 and p_[i] >= p_[i - 1] and p_[i] > p_[i + 1] and t[i] - last > 8:
                        est.append(t[i])
                        last = t[i]
                est = np.array(est)
            else:
                est = fired_times(d, "release_fired")
            f, pr, rc = mir_eval.onset.f_measure(np.array(ref["drops"]), est, window=3.0)
            r.update(drop_f=f, drop_p=pr, drop_r=rc)
        dur = t[-1]
        # Tempo: median over the second half of the track (the tracker has settled).
        bpm_est = float(np.median(d["bpm"][t > dur * 0.5])) if dur > 10 else 0.0
        bpm_ref = ref.get("bpm")
        if bpm_ref is None and ref.get("beats") and len(ref["beats"]) > 8:
            bpm_ref = 60.0 / float(np.median(np.diff(ref["beats"])))
        if bpm_ref:
            ratio = bpm_est / bpm_ref
            r["bpm_ref"], r["bpm_est"] = bpm_ref, bpm_est
            r["tempo_acc1"] = abs(ratio - 1) < 0.04
            r["tempo_acc2"] = any(abs(ratio / m - 1) < 0.04 for m in (1, 2, 0.5, 3, 1 / 3))
        if ref.get("beats"):
            rb = mir_eval.beat.trim_beats(np.array(ref["beats"]))
            eb = mir_eval.beat.trim_beats(fired_times(d, "beat_fired"))
            r["beat_f"] = mir_eval.beat.f_measure(rb, eb)
            off = best_offset(eb, rb)
            r["beat_offset_ms"] = off * 1000
            r["beat_f_aligned"] = mir_eval.beat.f_measure(rb, eb - off)
            r["beat_cmlt"] = mir_eval.beat.continuity(rb, eb - off)[1]  # correct metrical level, total
            r["beat_amlt"] = mir_eval.beat.continuity(rb, eb - off)[3]  # any metrical level
        if ref.get("downbeats"):
            rd = mir_eval.beat.trim_beats(np.array(ref["downbeats"]))
            ed = mir_eval.beat.trim_beats(fired_times(d, "downbeat_fired"))
            r["downbeat_f"] = mir_eval.beat.f_measure(rd, ed - r.get("beat_offset_ms", 0) / 1000)
        if ref.get("drums"):
            for k in ("kick", "snare", "hat"):
                rr = np.array(ref["drums"].get(k, []))
                ee = fired_times(d, k + "_fired")
                if len(rr) < 4:
                    continue
                off = best_offset(ee, rr, 0.08)
                r[f"{k}_offset_ms"] = off * 1000
                f, p, rc = mir_eval.onset.f_measure(rr, ee - off, window=0.05)
                r[f"{k}_f"], r[f"{k}_p"], r[f"{k}_r"] = f, p, rc
        key_ref = ref.get("key")
        if key_ref is None and ref.get("pc_hist"):
            key_ref = estimate_key(np.array(ref["pc_hist"]))
        if key_ref and "key_root" in d.dtype.names:
            last = d[-1]
            if last["key_root"] >= 0:
                est = key_label(last["key_root"], last["key_minor"])
                try:
                    r["key_ref"], r["key_est"] = key_ref, est
                    r["key_score"] = mir_eval.key.weighted_score(normalize_key(key_ref), est)
                except Exception:
                    pass
        rows.append(r)
    report(rows, verbose)
    return rows


def normalize_key(k):
    k = k.replace("\t", " ").strip()
    parts = k.split()
    root = parts[0].replace("b", "b")
    mode = parts[1].lower() if len(parts) > 1 else "major"
    flats = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}
    root = flats.get(root, root)
    return f"{root} {mode}"


def estimate_key(hist):
    maj = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    mnr = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    best = max(((np.corrcoef(np.roll(hist, -r), prof)[0, 1], r, m) for r in range(12)
                for m, prof in ((0, maj), (1, mnr))))
    return key_label(best[1], best[2])


def report(rows, verbose):
    sets = sorted(set(r["set"] for r in rows))
    metrics = ["tempo_acc1", "tempo_acc2", "beat_f", "beat_f_aligned", "beat_offset_ms", "beat_cmlt", "beat_amlt",
               "downbeat_f", "kick_f", "kick_offset_ms", "snare_f", "hat_f", "key_score", "drop_f", "drop_p", "drop_r"]
    print(f"{'set':18s} {'n':>4s} " + " ".join(f"{m[:14]:>14s}" for m in metrics))
    for s in sets + ["ALL"]:
        rs = [r for r in rows if s == "ALL" or r["set"] == s]
        vals = []
        for m in metrics:
            v = [float(r[m]) for r in rs if m in r]
            vals.append(f"{np.mean(v):14.3f}" if v else f"{'-':>14s}")
        print(f"{s:18s} {len(rs):4d} " + " ".join(vals))
    if verbose:
        for r in rows:
            print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    cmd = args[0] if args else "all"
    only = args[1] if len(args) > 1 else None
    if cmd in ("prepare", "all"):
        prepare(only)
    if cmd in ("run", "all"):
        run(only)
    if cmd in ("score", "all"):
        score(only, verbose="-v" in sys.argv)
