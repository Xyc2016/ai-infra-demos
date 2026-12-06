from __future__ import annotations

import hashlib
import json
import os
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", message="Failed to initialize NumPy")
import torch

OMP_WAIT_POLICY: str = os.getenv("OMP_WAIT_POLICY", "<unset>")
STEPS: int = int(os.getenv("STEPS", "200"))
THREADS: int | None = int(os.environ["THREADS"]) if os.getenv("THREADS") else None


def read_cfs_stat() -> tuple[int, int, float] | None:
    """Return (nr_periods, nr_throttled, throttled_ms) from Linux cgroup cpu.stat."""
    for path_str in ("/sys/fs/cgroup/cpu.stat", "/sys/fs/cgroup/cpu/cpu.stat"):
        path = Path(path_str)
        if not path.is_file():
            continue
        kv: dict[str, int] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                kv[parts[0]] = int(parts[1])
        if "nr_throttled" in kv:
            ms = kv["throttled_usec"] / 1000.0 if "throttled_usec" in kv else kv.get("throttled_time", 0) / 1e6
            return kv.get("nr_periods", 0), kv["nr_throttled"], ms
    return None


def main() -> None:
    if THREADS is not None:
        torch.set_num_threads(THREADS)

    torch.manual_seed(42)
    # Typical inference API hot path: PyTorch CPU preprocessing + projection + JSON serialization.
    images = torch.randn(4, 3, 224, 224)
    feats = torch.randn(4, 1024)
    weight = torch.randn(1024, 1024)

    def infer_once() -> str:
        norm = ((images - 0.5) / 0.25).mean(dim=(2, 3))
        emb = feats @ weight
        return json.dumps({"norm": norm.tolist(), "emb": emb.tolist()})

    _ = infer_once()  # Warmup OpenMP thread pool.

    cfs0 = read_cfs_stat()
    t0, c0 = time.perf_counter(), time.process_time()
    digest = hashlib.sha256()
    for _ in range(STEPS):
        digest.update(infer_once().encode("utf-8"))
    wall = time.perf_counter() - t0
    cpu = time.process_time() - c0
    cfs1 = read_cfs_stat()

    print(
        f"OMP_WAIT_POLICY={OMP_WAIT_POLICY:<7} | threads={torch.get_num_threads():<2} | "
        f"wall={wall:.3f}s | cpu={cpu:.3f}s ({cpu / STEPS * 1000:.1f} ms/req) | "
        f"qps={STEPS / wall:.1f} | sha256={digest.hexdigest()[:12]}"
    )
    if cfs0 is not None and cfs1 is not None:
        periods = cfs1[0] - cfs0[0]
        throttled = cfs1[1] - cfs0[1]
        throttled_ms = cfs1[2] - cfs0[2]
        pct = (throttled / periods * 100.0) if periods > 0 else 0.0
        print(f"  -> CFS throttled: {throttled}/{periods} periods ({pct:.1f}%), {throttled_ms:.0f} ms")


if __name__ == "__main__":
    main()
