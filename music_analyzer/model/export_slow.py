"""Export a trained SlowNet checkpoint (slow_train.py) to the .ljslow file the C++ core loads.

python export_slow.py <checkpoint.pt> <out.ljslow>
Check the C++ side with check_slow.py.
"""
import os
import struct
import sys

import numpy as np
import torch

import slow_dataset as D
import slow_train as S


def main(ckpt_path, out_path):
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    net = S.SlowNet(ck["n_in"], ck["hidden"])
    net.load_state_dict(ck["state"])
    net.eval()
    assert ck["n_in"] == D.N_FEAT, (ck["n_in"], D.N_FEAT)
    n_out = net.out.out_features
    header = "\n".join([
        f"n_feat={ck['n_in']}", f"proj={net.inp.out_features}", f"hidden={ck['hidden']}", f"n_out={n_out}",
        f"drop_threshold={ck['thr']}", f"n_slot={D.N_SLOT}", f"n_build={D.N_BUILD}",
        "bands=" + ",".join(f"{lo}:{hi}" for lo, hi in D.BANDS), "fps=100",
    ]).encode()
    tensors = {k: v.detach().float().numpy().ravel() for k, v in net.state_dict().items()}
    with open(out_path, "wb") as f:
        f.write(b"LJSN")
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
    main(*sys.argv[1:])
