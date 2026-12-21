"""Check the C++ structure net against Python on one audio file.

python check_slow.py <audio> <model.ljnet> <slow checkpoint.pt> <model.ljslow>
Runs music_offline with --structure-csv, then
  1. recomputes slow_dataset.beat_features in Python on the same beat times the engine
     used, and compares them with the engine's feature rows;
  2. runs the PyTorch SlowNet on the engine's feature rows and compares with its outputs.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_dataset as B  # noqa: E402
import features as F  # noqa: E402
import slow_dataset as D  # noqa: E402
import slow_train as S  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
EXE = os.path.join(REPO, "build", "native", "music_analyzer", "offline", "Release", "music_offline.exe")


def main(audio, ljnet, ckpt, ljslow):
    mono = F.load_mono48(audio)
    tmp = tempfile.mkdtemp()
    wav = os.path.join(tmp, "a.wav")
    import soundfile as sf
    sf.write(wav, mono, F.SR, subtype="FLOAT")
    out = os.path.join(tmp, "s.csv")
    subprocess.run([EXE, wav, "--quiet", "--model", ljnet, "--structure", ljslow, "--structure-csv", out], check=True,
                   stdout=subprocess.DEVNULL)
    rows = np.genfromtxt(out, delimiter=",", names=True)
    eng_f = np.stack([rows["f%d" % i] for i in range(D.N_FEAT)], 1).astype(np.float32)
    eng_o = np.stack([rows[k] for k in ("p_silence", "p_intro", "p_build", "p_drop", "p_break", "p_outro")], 1)
    print(len(rows), "beats from the engine")

    # 1. Features: Python on the engine's beat grid (beat starts in frames, plus the end of the last beat).
    x = F.features(mono)
    mix_db = B.frame_energy_db(mono)[:len(x)]
    starts = np.round(rows["beat_time"] * 100).astype(int)
    ends = np.round(rows["time"] * 100).astype(int)
    bf = np.append(starts, ends[-1]).astype(float)
    bar = (np.round(rows["f78"] * 0) + np.argmax(eng_f[:, 78:82], 1)).astype(int)
    # The engine's frame index is its hop index; the hop that fires a beat is the beat's
    # first frame, and its time is (index + 1) * hop / sr. Shift by one frame to match.
    py_f = D.beat_features(x, mix_db, bf - 1, bar)
    d = np.abs(py_f - eng_f)
    print("feature max abs diff by group: mel %.4f  level %.4f  flux %.4f  bar %.4f  tempo %.4f  build %.4f" % (
        d[:, :64].max(), d[:, 64:66].max(), d[:, 66:78].max(), d[:, 78:82].max(), d[:, 82].max(), d[:, 83:].max()))
    worst = np.argsort(-d.max(0))[:5]
    print("worst columns:", [(int(c), round(float(d[:, c].max()), 4)) for c in worst])

    # 2. Network: PyTorch on the engine's own features.
    ck = torch.load(ckpt, map_location="cpu", weights_only=False)
    net = S.SlowNet(ck["n_in"], ck["hidden"])
    net.load_state_dict(ck["state"])
    net.eval()
    with torch.no_grad():
        y = net(torch.from_numpy(eng_f)[None])[0].numpy()
    p = np.exp(y[:, :6] - y[:, :6].max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    print("network: section prob max abs diff %.5f, drop prob max abs diff %.5f" % (
        np.abs(p - eng_o).max(), np.abs(1 / (1 + np.exp(-y[:, 6])) - rows["drop"]).max()))


if __name__ == "__main__":
    main(*sys.argv[1:])
