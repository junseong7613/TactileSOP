"""Phase 0: small VLM check with llama.cpp (llama-server on localhost), CPU vs Vulkan iGPU.

Starts llama-server once per device (model stays loaded, as in the real-time loop),
sends a synthetic reagent-label image built in memory, and reports answers plus
warm per-request latency. Nothing is written to disk.

Usage: python check_vlm.py --model models/X.gguf --mmproj models/mmproj-X.gguf [--devices cpu,gpu]
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).parent))
from check_ocr import render_label  # noqa: E402

PORT = 8089
QUESTIONS = [
    ("What substance name is printed in large letters on the label? Answer with the name only.", "SODIUM CHLORIDE"),
    ("What is the expiry date (EXP) on the label? Answer in YYYY-MM-DD format only.", "2027-06-30"),
]


def post(path: str, body: dict, timeout: float = 300) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def wait_ready(proc: subprocess.Popen, timeout: float = 180) -> float:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if proc.poll() is not None:
            raise RuntimeError(f"llama-server exited with code {proc.returncode}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                if r.status == 200:
                    return time.perf_counter() - t0
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError("llama-server did not become ready")


def ask(image_b64: str, question: str) -> tuple[str, float, dict]:
    body = {
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}},
            {"type": "text", "text": question}]}],
        "temperature": 0, "max_tokens": 48, "cache_prompt": False,
    }
    t = time.perf_counter()
    r = post("/v1/chat/completions", body)
    wall = time.perf_counter() - t
    return r["choices"][0]["message"]["content"].strip(), wall, r.get("timings", {})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--mmproj", required=True)
    ap.add_argument("--server", default=shutil.which("llama-server") or "llama-server")
    ap.add_argument("--devices", default="cpu,gpu")
    ap.add_argument("--repeats", type=int, default=2)
    args = ap.parse_args()

    ok_png, buf = cv2.imencode(".png", render_label())
    image_b64 = base64.b64encode(buf.tobytes()).decode()
    print(f"model: {Path(args.model).name}")
    for dev in args.devices.split(","):
        cmd = [args.server, "-m", args.model, "--mmproj", args.mmproj, "--host", "127.0.0.1",
               "--port", str(PORT), "-c", "4096", "-np", "1", "--no-webui"]
        cmd += ["-ngl", "99"] if dev == "gpu" else ["-ngl", "0", "--no-mmproj-offload", "--device", "none"]
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            load_s = wait_ready(proc)
            print(f"[{dev}] server ready in {load_s:.1f}s")
            for q, want in QUESTIONS:
                for i in range(args.repeats):
                    ans, wall, tm = ask(image_b64, q)
                    ok = want.lower() in ans.lower()
                    print(f"[{dev}] {'OK  ' if ok else 'MISS'} run{i} wall={wall * 1000:6.0f}ms "
                          f"prompt={tm.get('prompt_ms', 0):6.0f}ms ({tm.get('prompt_n', '?')} tok) "
                          f"gen={tm.get('predicted_ms', 0):5.0f}ms ({tm.get('predicted_n', '?')} tok)  A={ans[:60]!r}")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
