#!/usr/bin/env python3
"""Reproducible, non-gating Argon2id hash/verify benchmark."""

import argparse
import importlib.metadata
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2.low_level import Type


def percentile(values: list[float], fraction: float) -> float | None:
    if len(values) < 2:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def stats(values: list[float]) -> dict[str, float | None]:
    return {
        "median_ms": statistics.median(values),
        "p95_ms": percentile(values, 0.95),
        "min_ms": min(values),
        "max_ms": max(values),
    }


def rss_kib() -> int | None:
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except (OSError, ValueError):
        return None
    return None


def cpu_description() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith(("model name", "hardware")):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def measure(memory_cost: int, time_cost: int, parallelism: int, repetitions: int, warmups: int) -> dict:
    hasher = PasswordHasher(
        time_cost=time_cost,
        memory_cost=memory_cost,
        parallelism=parallelism,
        hash_len=32,
        salt_len=16,
        type=Type.ID,
    )
    # Synthetic fixed input; it is never included in output.
    synthetic_password = "opsdesk-benchmark-only-not-a-real-password"
    baseline_rss = rss_kib()
    baseline_peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    for _ in range(warmups):
        encoded = hasher.hash(synthetic_password)
        hasher.verify(encoded, synthetic_password)

    hash_ms: list[float] = []
    verify_ms: list[float] = []
    for _ in range(repetitions):
        start = time.perf_counter_ns()
        encoded = hasher.hash(synthetic_password)
        hash_ms.append((time.perf_counter_ns() - start) / 1_000_000)
        start = time.perf_counter_ns()
        hasher.verify(encoded, synthetic_password)
        verify_ms.append((time.perf_counter_ns() - start) / 1_000_000)
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

    return {
        "parameters": {
            "type": "argon2id",
            "memory_cost_kib": memory_cost,
            "time_cost": time_cost,
            "parallelism": parallelism,
            "hash_length_bytes": 32,
            "salt_length_bytes": 16,
        },
        "repetitions": repetitions,
        "warmups": warmups,
        "hash": stats(hash_ms),
        "verify": stats(verify_ms),
        "memory_rss": {
            "baseline_kib": baseline_rss,
            "peak_observed_kib": peak_rss,
            "peak_delta_from_pre_warmup_kib": max(0, peak_rss - baseline_peak),
            "method": "resource.getrusage(RUSAGE_SELF).ru_maxrss high-water mark, compared with pre-warmup process high-water mark; Linux reports KiB",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-kib", type=int, nargs="+", default=[19456, 32768, 65536])
    parser.add_argument("--time-cost", type=int, nargs="+", default=[2, 3])
    parser.add_argument("--parallelism", type=int, nargs="+", default=[1, 2])
    parser.add_argument("--repetitions", type=int, default=10)
    parser.add_argument("--warmups", type=int, default=2)
    parser.add_argument("--output", type=Path, help="write JSON report to this path; stdout is used by default")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.repetitions < 1 or args.warmups < 0:
        parser.error("repetitions must be positive and warmups must not be negative")
    for memory in args.memory_kib:
        if not 8192 <= memory <= 262144:
            parser.error("memory-kib values must be between 8192 and 262144")
    for cost in args.time_cost:
        if not 1 <= cost <= 6:
            parser.error("time-cost values must be between 1 and 6")
    for lanes in args.parallelism:
        if not 1 <= lanes <= 4:
            parser.error("parallelism values must be between 1 and 4")

    combinations = [
        (m, t, p)
        for m in args.memory_kib
        for t in args.time_cost
        for p in args.parallelism
    ]
    if args.worker:
        memory, time_cost, parallelism = combinations[0]
        print(json.dumps(measure(memory, time_cost, parallelism, args.repetitions, args.warmups)))
        return

    results = []
    for memory, time_cost, parallelism in combinations:
        child = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker",
                "--memory-kib", str(memory),
                "--time-cost", str(time_cost),
                "--parallelism", str(parallelism),
                "--repetitions", str(args.repetitions),
                "--warmups", str(args.warmups),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        results.append(json.loads(child.stdout))

    report = {
        "environment": {
            "python": sys.version,
            "argon2_cffi": importlib.metadata.version("argon2-cffi"),
            "os": platform.platform(),
            "cpu": cpu_description(),
            "logical_cpu_count": os.cpu_count(),
        },
        "results": results,
        "notes": [
            "Synthetic input only; passwords and encoded hashes are never printed.",
            "p95 uses linear interpolation and is reported only with at least two samples.",
            "RSS is process-level high-water memory, not exact Argon2 allocation; native allocator behavior and interpreter baseline affect attribution. Run scenarios in a quiet, dedicated process for cleaner comparisons.",
        ],
    }
    rendered = json.dumps(report, indent=2)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
