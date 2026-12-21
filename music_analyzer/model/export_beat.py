"""Export a beat_train.py checkpoint to an .ljnet file (the same LJMN format as the
multi-task model, with 2 outputs and 2 GRU layers) for Analyzer::load_beat_model.

python export_beat.py <checkpoint.pt> <out.ljnet>
"""
import struct
import sys

import torch

import features as F
from beat_train import BeatNet


def main(ckpt_path, out_path):
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    net = BeatNet(channels=ck["channels"], hidden=ck["hidden"])
    net.load_state_dict(ck["state"])
    header = "\n".join([
        f"n_mel={F.NMEL}", f"channels={ck['channels']}", f"hidden={ck['hidden']}", "n_out=2", "layers=2",
        f"label_shift={ck['shift']}", f"gain_tau={F.GAIN_TAU_S}", f"silent_mean={F.SILENT_MEAN}",
        f"gain_init={F.GAIN_INIT}", f"fmin={F.FMIN}", f"fmax={F.FMAX}", "trained_sr=48000", "nfft=2048", "hop=480",
        "kind=beat",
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
    print("wrote", out_path, sum(a.size for a in tensors.values()), "params")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
