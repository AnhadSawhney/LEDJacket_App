"""Export a trained LJMusicNet checkpoint to the .ljnet file the C++ core loads.

python export.py <checkpoint.pt> <out.ljnet>
Also writes <out>.check.npz: features and expected outputs for a short synthetic signal,
so the C++ implementation can be verified (music_offline --check-model).
"""
import struct
import sys

import numpy as np
import torch

import features as F
from model import N_OUT, LJMusicNet


def main(ckpt_path, out_path):
    ck = torch.load(ckpt_path, map_location="cpu")
    net = LJMusicNet(channels=ck["channels"], hidden=ck["hidden"])
    net.load_state_dict(ck["state"])
    net.eval()
    header = "\n".join([
        f"n_mel={F.NMEL}", f"channels={ck['channels']}", f"hidden={ck['hidden']}", f"n_out={N_OUT}",
        f"gain_tau={F.GAIN_TAU_S}", f"silent_mean={F.SILENT_MEAN}", f"gain_init={F.GAIN_INIT}",
        f"fmin={F.FMIN}", f"fmax={F.FMAX}", "trained_sr=48000", "nfft=2048", "hop=480",
    ]).encode()
    tensors = {k: v.detach().float().numpy().ravel() for k, v in net.state_dict().items()}
    with open(out_path, "wb") as f:
        f.write(b"LJMN")
        f.write(struct.pack("<I", 1))
        f.write(struct.pack("<I", len(header)))
        f.write(header)
        f.write(struct.pack("<I", len(tensors)))
        for name, arr in tensors.items():
            nb = name.encode()
            f.write(struct.pack("<I", len(nb)))
            f.write(nb)
            f.write(struct.pack("<I", arr.size))
            f.write(arr.astype("<f4").tobytes())
    # Reference: 3 s of a test signal (clicks + chirp) through the Python feature path.
    sr = F.SR
    t = np.arange(3 * sr) / sr
    y = 0.3 * np.sin(2 * np.pi * (100 + 500 * t) * t).astype(np.float32)
    y[::sr // 4] += 0.9
    x = F.features(y.astype(np.float32))
    with torch.no_grad():
        out, _ = net(torch.from_numpy(x)[None])
    np.savez(out_path + ".check.npz", audio=y.astype(np.float32), out=out[0].numpy())
    print("wrote", out_path, sum(a.size for a in tensors.values()), "params")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
