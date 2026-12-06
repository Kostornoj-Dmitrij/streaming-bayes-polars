import json
import time
from pathlib import Path
import polars as pl

from model import BetaBernoulliModel

COLUMNS = ["segment_id", "converted"]


def load_manifest(data_dir: Path) -> list[Path]:
    with open(data_dir / "manifest.csv", encoding="utf-8") as f:
        lines = f.read().strip().splitlines()
    files = []
    for line in lines[1:]:
        name = line.split(",")[0]
        files.append(data_dir / name)
    return files


def collect_segment_stats(lf: pl.LazyFrame) -> pl.DataFrame:
    plan = lf.group_by("segment_id").agg(
        pl.col("converted").sum().alias("s"),
        ((pl.lit(1) - pl.col("converted"))).sum().alias("f"),
        pl.len().alias("n"),
    )
    try:
        return plan.collect(engine="streaming")
    except TypeError:
        return plan.collect(streaming=True)


def _stats_to_counts(stats: pl.DataFrame) -> dict[int, tuple[int, int]]:
    out: dict[int, tuple[int, int]] = {}
    for seg, s, f in zip(
        stats["segment_id"].to_list(), stats["s"].to_list(), stats["f"].to_list()
    ):
        out[int(seg)] = (int(s), int(f))
    return out


def run_stream(data_dir: Path, segments: int, alpha0: float, beta0: float) -> dict:
    files = load_manifest(data_dir)
    model = BetaBernoulliModel(segments=range(segments), alpha0=alpha0, beta0=beta0)

    scored_batches = 0
    score_sum = 0.0
    t0 = time.perf_counter()
    for path in files:
        lf = pl.scan_parquet(path).select(COLUMNS)
        stats = collect_segment_stats(lf)
        counts = _stats_to_counts(stats)

        for g in counts:
            score_sum += model.score(g)
        scored_batches += len(counts)

        model.update_counts(counts)
    elapsed = time.perf_counter() - t0

    return {
        "mode": "stream",
        "elapsed_s": elapsed,
        "counters": {str(k): v for k, v in model.counters().items()},
        "scored_evaluations": scored_batches,
        "mean_score": score_sum / scored_batches if scored_batches else None,
    }


def run_full(data_dir: Path, segments: int, alpha0: float, beta0: float) -> dict:
    files = load_manifest(data_dir)
    model = BetaBernoulliModel(segments=range(segments), alpha0=alpha0, beta0=beta0)

    t0 = time.perf_counter()
    df = pl.read_parquet(files, columns=COLUMNS)
    stats = collect_segment_stats(df.lazy())
    counts = _stats_to_counts(stats)
    model.update_counts(counts)
    elapsed = time.perf_counter() - t0

    return {
        "mode": "full",
        "elapsed_s": elapsed,
        "counters": {str(k): v for k, v in model.counters().items()},
        "scored_evaluations": len(counts),
        "mean_score": None,
    }


def reference_counters(data_dir: Path, segments: int) -> dict[int, tuple[int, int]]:
    import numpy as np

    files = load_manifest(data_dir)
    counters: dict[int, list[int]] = {}
    for path in files:
        df = pl.read_parquet(path, columns=COLUMNS)
        seg = df["segment_id"].to_numpy()
        conv = df["converted"].to_numpy()
        for g in np.unique(seg):
            mask = seg == g
            s = int(conv[mask].sum())
            f = int(mask.sum()) - s
            if g not in counters:
                counters[int(g)] = [0, 0]
            counters[int(g)][0] += s
            counters[int(g)][1] += f
    for g in range(segments):
        counters.setdefault(g, [0, 0])
    return {g: (v[0], v[1]) for g, v in counters.items()}


def compare_counters(
    a: dict[int, tuple[int, int]], b: dict[int, tuple[int, int]]
) -> list[str]:
    diffs = []
    for g in sorted(set(a) | set(b)):
        sa, fa = a.get(g, (0, 0))
        sb, fb = b.get(g, (0, 0))
        if (sa, fa) != (sb, fb):
            diffs.append(f"сегмент {g}: ({sa}, {fa}) != ({sb}, {fb})")
    return diffs


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True)
    p.add_argument("--mode", choices=["stream", "full", "verify"], required=True)
    p.add_argument("--segments", type=int, default=50)
    p.add_argument("--alpha0", type=float, default=1.0)
    p.add_argument("--beta0", type=float, default=1.0)
    args = p.parse_args()

    data_dir = Path(args.data)
    if args.mode == "verify":
        ref = reference_counters(data_dir, args.segments)
        r1 = run_stream(data_dir, args.segments, args.alpha0, args.beta0)
        r2 = run_full(data_dir, args.segments, args.alpha0, args.beta0)
        c1 = {int(k): v for k, v in r1["counters"].items()}
        c2 = {int(k): v for k, v in r2["counters"].items()}
        print(json.dumps({
            "reference_vs_stream": compare_counters(ref, c1),
            "reference_vs_full": compare_counters(ref, c2),
            "stream_vs_full": compare_counters(c1, c2),
        }, ensure_ascii=False, indent=2))
    else:
        runner = run_stream if args.mode == "stream" else run_full
        print(json.dumps(runner(data_dir, args.segments, args.alpha0, args.beta0),
                         ensure_ascii=False, indent=2))
