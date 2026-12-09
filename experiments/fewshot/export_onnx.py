from __future__ import annotations

import argparse
import json
from pathlib import Path

import torch
import numpy as np
import onnxruntime as ort

from model import ResNet12

HERE = Path(__file__).resolve().parent
ARTIFACTS = HERE / "artifacts"


def main() -> None:
    parser = argparse.ArgumentParser(description="Export a trained ResNet12 feature encoder to ONNX")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--method", choices=("baseline", "calibrated"), default="calibrated")
    args = parser.parse_args()
    checkpoint_path = ARTIFACTS / f"{args.method}-seed{args.seed}.pt"
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    model = ResNet12().eval()
    model.load_state_dict(checkpoint["state_dict"])
    target = ARTIFACTS / f"{args.method}-seed{args.seed}.onnx"
    dummy = torch.zeros(1, 3, 84, 84)
    torch.onnx.export(
        model,
        dummy,
        target,
        input_names=["images"],
        output_names=["features"],
        dynamic_axes={"images": {0: "batch"}, "features": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
    sample = dummy.numpy()
    with torch.no_grad():
        expected = model(dummy).numpy()
    actual = session.run(["features"], {"images": sample})[0]
    max_error = float(np.max(np.abs(expected - actual)))
    if max_error > 1e-4:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"ONNX parity check failed: max absolute error {max_error:.3g}")
    meta = {"method": args.method, "seed": args.seed, "image_size": 84, "embedding_dim": model.embedding_dim, "mean": [0.472, 0.448, 0.403], "std": [0.277, 0.269, 0.282]}
    target.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"{target} (max |PyTorch - ONNX| = {max_error:.3g})")


if __name__ == "__main__":
    main()
