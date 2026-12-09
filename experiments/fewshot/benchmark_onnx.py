from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import psutil

HERE = Path(__file__).resolve().parent
ARTIFACTS = HERE / "artifacts"
RESULTS = HERE / "results"


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure ONNX Runtime CPU encoder latency and memory")
    parser.add_argument("--model", type=Path, default=ARTIFACTS / "calibrated-seed42.onnx")
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--runs", type=int, default=200)
    args = parser.parse_args()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(args.model), sess_options=options, providers=["CPUExecutionProvider"])
    sample = np.zeros((1, 3, 84, 84), dtype=np.float32)
    for _ in range(args.warmup):
        session.run(["features"], {"images": sample})
    process = psutil.Process()
    before = process.memory_info().rss
    timings = []
    for _ in range(args.runs):
        started = time.perf_counter()
        session.run(["features"], {"images": sample})
        timings.append((time.perf_counter() - started) * 1000)
    after = process.memory_info().rss
    result = {"model": args.model.name, "provider": "CPUExecutionProvider", "cpu": platform.processor(), "python": platform.python_version(), "warmup": args.warmup, "runs": args.runs, "batch_size": 1, "latency_ms_median": statistics.median(timings), "latency_ms_p95": float(np.percentile(timings, 95)), "process_rss_mb_before": before / 2**20, "process_rss_mb_after": after / 2**20, "runtime_version": ort.__version__}
    RESULTS.mkdir(parents=True, exist_ok=True)
    output = RESULTS / "onnx-cpu-benchmark.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
