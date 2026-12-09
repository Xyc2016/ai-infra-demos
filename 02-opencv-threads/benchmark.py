from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

REQUESTS = int(os.getenv("REQUESTS", "512"))
APP_THREADS = int(os.getenv("APP_THREADS", "8"))


def cpu_stat() -> dict[str, int]:
    """Read cgroup v2 CPU counters; an empty dict means unavailable."""
    path = Path("/sys/fs/cgroup/cpu.stat")
    if not path.is_file():
        return {}
    return {key: int(value) for key, value in (line.split() for line in path.read_text().splitlines())}


def run_worker() -> dict:
    """One process with application threads sharing one OpenCV thread pool."""
    if REQUESTS < 1 or APP_THREADS < 1:
        raise ValueError("REQUESTS and APP_THREADS must be positive")
    configured = os.getenv("OPENCV_FOR_THREADS_NUM")
    if configured is not None and cv2.getNumThreads() != int(configured):
        raise RuntimeError("OPENCV_FOR_THREADS_NUM did not take effect in this build")

    rng = np.random.default_rng(42)
    # Generated JPEGs replace private input images; no network or GPU is needed.
    images = []
    for _ in range(8):
        pixels = rng.integers(0, 256, (1536, 1024, 3), dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            raise RuntimeError("JPEG encoding failed")
        images.append(encoded)

    def preprocess(index: int) -> tuple[float, bytes]:
        start = time.perf_counter()
        image = cv2.imdecode(images[index % len(images)], cv2.IMREAD_COLOR)
        image = cv2.resize(image, (384, 384), interpolation=cv2.INTER_LINEAR)
        image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        tensor = (image.astype(np.float32) - 127.5) / 127.5
        digest = hashlib.sha256(tensor.tobytes()).digest()
        return (time.perf_counter() - start) * 1000, digest

    with ThreadPoolExecutor(max_workers=APP_THREADS) as pool:
        list(pool.map(preprocess, range(APP_THREADS * 2)))  # Warm the same path.
        before = cpu_stat()
        wall_start, cpu_start = time.perf_counter(), time.process_time()
        results = list(pool.map(preprocess, range(REQUESTS)))
        cpu = time.process_time() - cpu_start  # Includes all native worker threads.
        wall = time.perf_counter() - wall_start
        after = cpu_stat()

    delta = {key: after[key] - before[key] for key in before if key in after}
    build = cv2.getBuildInformation().splitlines()
    quota_path = Path("/sys/fs/cgroup/cpu.max")
    return {
        "python": platform.python_version(),
        "architecture": platform.machine(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "backend": next((line.strip() for line in build if "Parallel framework:" in line), "unknown"),
        "visible_cpus": cv2.getNumberOfCPUs(),
        "cpu_max": quota_path.read_text().strip() if quota_path.is_file() else "unavailable",
        "setting": configured or "unset",
        "cv_threads": cv2.getNumThreads(),
        "app_threads": APP_THREADS,
        "n": REQUESTS,
        "wall_s": wall,
        "cpu_s": cpu,
        "latencies_ms": [elapsed for elapsed, _ in results],
        "sha256": hashlib.sha256(b"".join(digest for _, digest in results)).hexdigest(),
        "cpu_stat_delta": delta,
    }


def main() -> None:
    runs = []
    # A B B A: fresh processes, environment set before OpenCV is imported.
    for setting in (None, "2", "2", None):
        env = os.environ.copy()
        env.pop("OPENCV_FOR_THREADS_NUM", None)
        if setting is not None:
            env["OPENCV_FOR_THREADS_NUM"] = setting
        completed = subprocess.run([sys.executable, __file__, "--worker"], env=env, capture_output=True, text=True)
        if completed.returncode:
            print(completed.stderr, file=sys.stderr)
            completed.check_returncode()
        runs.append(json.loads(completed.stdout))
    if len({run["sha256"] for run in runs}) != 1:
        raise RuntimeError("Output SHA-256 differs between runs")

    summary = []
    for setting in ("unset", "2"):
        group = [run for run in runs if run["setting"] == setting]
        n = sum(run["n"] for run in group)
        latencies = [latency for run in group for latency in run["latencies_ms"]]
        stats = (
            {
                key: sum(run["cpu_stat_delta"].get(key, 0) for run in group)
                for key in ("nr_periods", "nr_throttled", "throttled_usec")
            }
            if all("nr_throttled" in run["cpu_stat_delta"] for run in group)
            else None
        )
        summary.append(
            {
                "setting": setting,
                "cv_threads": group[0]["cv_threads"],
                "n": n,
                "qps": n / sum(run["wall_s"] for run in group),
                "cpu_ms_per_request": 1000 * sum(run["cpu_s"] for run in group) / n,
                "mean_ms": float(np.mean(latencies)),
                **dict(
                    zip(("p50_ms", "p95_ms", "p99_ms", "max_ms"), np.percentile(latencies, [50, 95, 99, 100]).tolist())
                ),
                "cpu_stat_delta": stats,
            }
        )
    report = {
        "environment": {
            key: runs[0][key]
            for key in (
                "python",
                "architecture",
                "opencv",
                "numpy",
                "backend",
                "visible_cpus",
                "cpu_max",
                "app_threads",
            )
        },
        "sha256": runs[0]["sha256"],
        "summary": summary,
        "runs": [{key: value for key, value in run.items() if key != "latencies_ms"} for run in runs],
    }
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
        return
    print(json.dumps(report["environment"], ensure_ascii=False))
    print("OPENCV_FOR_THREADS_NUM | CV threads | n | req/s | CPU ms/req | mean / p50 / p95 / p99 / max ms")
    for row in summary:
        latency = " / ".join(f"{row[key]:.2f}" for key in ("mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms"))
        print(
            f"{row['setting']:>21} | {row['cv_threads']:>10} | {row['n']} | "
            f"{row['qps']:.2f} | {row['cpu_ms_per_request']:.2f} | {latency}"
        )
        print(f"  cgroup CPU counters: {row['cpu_stat_delta']}")
    base, tuned = summary
    print(
        f"CPU/request change: {(tuned['cpu_ms_per_request'] / base['cpu_ms_per_request'] - 1) * 100:+.1f}%; "
        f"throughput: {tuned['qps'] / base['qps']:.2f}x"
    )
    print(f"All four runs have identical output SHA-256: {report['sha256']}")
    if base["cv_threads"] <= 2:
        print("Default OpenCV parallelism is already <= 2; this machine may not reproduce the original issue.")


if __name__ == "__main__":
    if "--worker" in sys.argv:
        print(json.dumps(run_worker()))
    else:
        main()
