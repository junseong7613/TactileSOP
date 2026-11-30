"""Phase 0: OpenVINO device check and latency benchmark (CPU / GPU / NPU).

Usage: python check_openvino.py <model.onnx|model.xml> [--input-shape 1,3,224,224] [--iters 100]
Inputs are random; this measures latency only, not accuracy.
"""
from __future__ import annotations

import argparse
import statistics
import time

import numpy as np
import openvino as ov


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--input-shape", default="1,3,224,224")
    ap.add_argument("--iters", type=int, default=100)
    args = ap.parse_args()
    shape = [int(x) for x in args.input_shape.split(",")]

    core = ov.Core()
    print(f"OpenVINO {ov.__version__}")
    model = core.read_model(args.model)
    model.reshape({model.inputs[0].get_any_name(): shape})  # NPU needs static shapes
    x = np.random.default_rng(0).random(shape, dtype=np.float32)

    print(f"{'device':<6} {'compile s':>9} {'first ms':>9} {'median ms':>10} {'p90 ms':>8}  name")
    for dev in core.available_devices:
        name = core.get_property(dev, "FULL_DEVICE_NAME")
        try:
            t = time.perf_counter()
            cm = core.compile_model(model, dev, {"PERFORMANCE_HINT": "LATENCY"})
            compile_s = time.perf_counter() - t
            req = cm.create_infer_request()
            t = time.perf_counter()
            req.infer({0: x})
            first = (time.perf_counter() - t) * 1000
            for _ in range(10):
                req.infer({0: x})
            times = []
            for _ in range(args.iters):
                t = time.perf_counter()
                req.infer({0: x})
                times.append((time.perf_counter() - t) * 1000)
            times.sort()
            p90 = times[int(0.9 * len(times)) - 1]
            print(f"{dev:<6} {compile_s:9.2f} {first:9.1f} {statistics.median(times):10.2f} {p90:8.2f}  {name}")
        except Exception as e:  # report and continue with other devices
            print(f"{dev:<6} FAILED: {str(e).splitlines()[0][:120]}")


if __name__ == "__main__":
    main()
