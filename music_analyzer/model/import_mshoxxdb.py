"""Turn mshoxxDB (real multitrack stems + MIDI) into teacher-format label folders.

DATA/teacher_gt/msx_<name>/: beats.json and notes_*.json from the MIDI, drums.json from
the isolated drum stem (eval.py drum_hits), stems drums/bass/vocals/other as 22.05 kHz
mono FLAC made by summing the real stems, and source.txt with the mixture path.
These labels are ground truth, not model guesses, so they also anchor the teacher data.
"""
import glob
import json
import os
import sys

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "music_eval"))
import eval as E  # noqa: E402

DATA = E.DATA
OUT = os.path.join(DATA, "training", "teacher_gt")


def role_of(path, base):
    r = os.path.splitext(os.path.basename(path))[0][len(base) + 1:].lower()
    return r


def stem_group(role):
    if role.startswith("drum") or role in ("perc", "percussion", "fx_drums"):
        return "drums"
    if role.startswith("bass") or "sub" in role:
        return "bass"
    if "vox" in role or "vocal" in role or "voice" in role or "chop" in role:
        return "vocals"
    return "other"


def main():
    import librosa
    for d in sorted(glob.glob(os.path.join(DATA, "songs", "mshoxxdb", "*_v1"))):
        base = os.path.basename(d)
        name = base[:-3]
        out = os.path.join(OUT, "msx_" + name)
        if os.path.exists(os.path.join(out, "done")):
            continue
        os.makedirs(out, exist_ok=True)
        mix = os.path.join(d, base + ".flac")
        midis = sorted(glob.glob(os.path.join(d, "*.mid")))
        beats, downbeats, notes, _ = E.midi_reference(midis)
        json.dump({"beats": beats, "downbeats": downbeats, "source": "midi"}, open(os.path.join(out, "beats.json"), "w"))
        groups = {"bass": [], "vocals": [], "other": []}
        for role, ns in notes.items():
            g = stem_group(role)
            if g in groups:
                groups[g] += [[s, e, p, 100] for s, e, p in ns]
        for g, ns in groups.items():
            json.dump(sorted(ns), open(os.path.join(out, f"notes_{g}.json"), "w"))
        # Stems.
        n = sf.info(mix).frames
        acc = {g: None for g in ("drums", "bass", "vocals", "other")}
        for f in sorted(glob.glob(os.path.join(d, base + "_*.flac"))):
            g = stem_group(role_of(f, base))
            y, sr = sf.read(f, dtype="float32")
            if y.ndim > 1:
                y = y.mean(1)
            y = np.pad(y, (0, max(0, n - len(y))))[:n]
            acc[g] = y if acc[g] is None else acc[g] + y
        for g, y in acc.items():
            if y is None:
                y = np.zeros(n, np.float32)
            y22 = librosa.resample(y, orig_sr=sr, target_sr=22050)
            sf.write(os.path.join(out, g + ".flac"), y22, 22050)
        ref = json.load(open(os.path.join(DATA, "work", "cache", "ref", "ms_" + name + ".json")))
        dstem = os.path.join(d, base + "_drums.flac")
        drums = ref.get("drums") or (E.drum_hits(dstem) if os.path.exists(dstem) else {"kick": [], "snare": [], "hat": []})
        json.dump(dict(drums, method="dsp on real drum stem"), open(os.path.join(out, "drums.json"), "w"))
        open(os.path.join(out, "source.txt"), "w").write(mix)
        open(os.path.join(out, "done"), "w").write("1")
        print("ok", name, {g: (a is not None) for g, a in acc.items()}, flush=True)


if __name__ == "__main__":
    main()
