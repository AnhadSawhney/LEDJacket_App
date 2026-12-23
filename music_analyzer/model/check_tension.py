"""Check the C++ tension net and countdown tracker against Python on one audio file.

python check_tension.py <audio> <model.ljnet> <beat.ljnet> <tension checkpoint.pt> <tension.ljslow> [temper]

Runs music_offline with --tension-csv, then on the engine's own feature rows:
  1. the phrase clock columns against tension_train.clock;
  2. the PyTorch TensionNet against the engine's raw outputs;
  3. tension_decode.Countdown against the engine's tracked beats-to-drop / beats-to-release.
(The 95 shared features are checked by check_slow.py.)
"""
import glob
import os
import subprocess
import sys
import tempfile

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import features as F  # noqa: E402
import slow_dataset as D  # noqa: E402
import tension_data as T  # noqa: E402
import tension_decode as C  # noqa: E402
import tension_eval as E  # noqa: E402
import tension_train as M  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
EXE = os.environ.get("LJ_MUSIC_OFFLINE") or os.path.join(REPO, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")


def main(audio, ljnet, beat, ckpt, ljslow, temper=1.0):
    mono = F.load_mono48(audio)
    tmp = tempfile.mkdtemp()
    wav = os.path.join(tmp, "a.wav")
    import soundfile as sf
    sf.write(wav, mono, F.SR, subtype="FLOAT")
    out = os.path.join(tmp, "t.csv")
    subprocess.run([EXE, wav, "--quiet", "--model", ljnet, "--beat-model", beat, "--tension", ljslow, "--tension-csv", out],
                   check=True, stdout=subprocess.DEVNULL)
    rows = np.genfromtxt(out, delimiter=",", names=True)
    nf = D.N_FEAT + 2 * len(M.CLOCK)
    eng_f = np.stack([rows["f%d" % i] for i in range(nf)], 1).astype(np.float32)
    ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    n_out = ck.get("n_out", M.N_OUT)
    eng_o = np.stack([rows["o%d" % i] for i in range(n_out)], 1)
    print(len(rows), "beats from the engine")
    print("clock max abs diff %.6f" % np.abs(eng_f[:, D.N_FEAT:] - M.clock(len(eng_f), 0)).max())

    net = M.TensionNet(ck["n_in"], ck["hidden"], n_out=n_out)
    net.load_state_dict(ck["state"])
    net.eval()
    with torch.no_grad():
        y = net(torch.from_numpy(eng_f)[None])[0].numpy()
    print("network outputs max abs diff %.5f" % np.abs(y - eng_o).max())

    train = [t for t in (M.load(p) for p in sorted(glob.glob(os.path.join(M.DATA, "training", "tension_data", "*.npz")))) if t["split"] == "train"]
    for name, lo, key, col in (("drop", M.O_TTD, "ttd", "beats_to_drop"), ("release", M.O_TTR, "ttr", "beats_to_release")):
        k, c = C.run(eng_o[:, lo:lo + T.N_TT], E.class_prior(train, key) ** temper)
        same = k == rows[col].astype(int)
        print("%s countdown: %d of %d beats identical, confidence max abs diff %.4f" % (
            name, int(same.sum()), len(same), np.abs(c - rows[col.replace("beats_to_", "") + "_conf"]).max()))
    fired = rows["beat_time"][rows["drop_fired"] > 0]
    print("drops fired at", np.round(fired, 2).tolist())


if __name__ == "__main__":
    a = sys.argv[1:]
    main(*a[:5], float(a[5]) if len(a) > 5 else 1.0)
