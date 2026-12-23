"""Score the tension net inside the realtime engine on Anhad's held-out drops.

  python tension_engine.py <tension.ljslow> [train|test|all] [workers W]

Unlike model/tension_eval.py this goes through everything the jacket will run: the engine's
own beat tracker finds the beats, the C++ net and countdown tracker do the rest. For each
reviewed song with a marked drop:
  fired     the engine fired a drop within one beat / one bar of the mark
  lead      beats straight before the mark on which the tracked count was right (within one
            beat, or an eighth of the distance further out)
  per_min   drops fired per minute over the whole song (a song has roughly two or three drops)
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "model"))
import tension_data as T  # noqa: E402

DATA = T.B.DATA
APP = os.path.abspath(os.path.join(HERE, "..", ".."))
EXE = os.environ.get("LJ_MUSIC_OFFLINE") or os.path.join(APP, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")
ARGS = ["--quiet", "--model", os.path.join(DATA, "models", "v2", "mid.ljnet"),
        "--beat-model", os.environ.get("LJ_BEAT_MODEL") or os.path.join(DATA, "models", "beat_v4", "beat.ljnet")]


def run(a, ljslow):
    path = T.B.lib_path(json.load(open(os.path.join(T.GT, "rekordbox_grids", a["id"] + ".json")))["path"])
    with tempfile.TemporaryDirectory() as td:
        wav, tc = os.path.join(td, "a.wav"), os.path.join(td, "t.csv")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-ac", "1", "-ar", "48000", wav], check=True)
        subprocess.run([EXE, wav] + ARGS + ["--tension", ljslow, "--tension-csv", tc], capture_output=True, timeout=600)
        rows = list(csv.DictReader(open(tc)))
    t = np.array([float(r["beat_time"]) for r in rows])
    k = np.array([int(r["beats_to_drop"]) for r in rows])
    fired = t[np.array([r["drop_fired"] == "1" for r in rows])]
    drop = float(a["drop"])
    period = 60.0 / float(a["bpm"])
    err = np.abs(fired - drop).min() if len(fired) else 1e9
    # Count back from the engine beat nearest the mark.
    j = int(np.argmin(np.abs(t - drop)))
    lead = 0
    while lead < 128 and j - lead - 1 >= 0:
        true = round((drop - t[j - lead - 1]) / period)
        kk = k[j - lead - 1]
        if kk < 0 or abs(kk - true) > max(1, true // 8):
            break
        lead += 1
    # A beat's outputs arrive when it ends, so to be in time for the drop the count must be right on the
    # beat before it: that is the last word the engine gives before the drop plays.
    due = int(k[j - 1]) if j else -1
    return dict(id=a["id"], exact=bool(err <= 0.5 * period), due=bool(due == 1), due1=bool(0 <= due <= 2),
                beat=bool(err <= 1.25 * period), bar=bool(err <= 4.2 * period), lead=lead,
                per_min=len(fired) / max(t[-1] / 60.0, 1e-3), tempo_ok=bool(abs(np.median(np.diff(t)) / period - 1) < 0.04))


def main():
    a = sys.argv[1:]
    ljslow = a[0]
    which = a[1] if len(a) > 1 and a[1] in ("train", "test", "all") else "test"
    workers = int(a[a.index("workers") + 1]) if "workers" in a else 6
    ans = [v for v in T.answers() if which == "all" or T.an_split(v["id"]) == which]

    def safe(v):
        try:
            return run(v, ljslow)
        except Exception as e:
            return dict(id=v["id"], error=repr(e)[:200])

    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(safe, ans))
    ok = [r for r in res if "error" not in r]
    lead = np.array([r["lead"] for r in ok])
    print(json.dumps(dict(
        n=len(ok), errors=len(res) - len(ok), **{k: round(float(np.mean([r[k] for r in ok])), 3) for k in ("exact", "due", "due1")},
        within_1_beat=round(float(np.mean([r["beat"] for r in ok])), 3),
        fired_in_bar=round(float(np.mean([r["bar"] for r in ok])), 3), median_lead_beats=float(np.median(lead)),
        lead_1bar=round(float((lead >= 4).mean()), 3), lead_4bars=round(float((lead >= 16).mean()), 3),
        lead_8bars=round(float((lead >= 32).mean()), 3), fired_per_min=round(float(np.mean([r["per_min"] for r in ok])), 2),
        engine_tempo_right=round(float(np.mean([r["tempo_ok"] for r in ok])), 3))))
    for r in res:
        if "error" in r:
            print(r)


if __name__ == "__main__":
    main()
