import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import polars as pl

from pipeline import load_manifest


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True)
    args = p.parse_args()

    files = load_manifest(Path(args.data))
    t0 = time.perf_counter()
    total = 0
    for path in files:
        df = pl.read_parquet(path, columns=["segment_id", "converted"])
        total += df.height
    elapsed = time.perf_counter() - t0
    print(f"warmup: {len(files)} порций, {total} строк, {elapsed:.2f} с")
    return 0


if __name__ == "__main__":
    sys.exit(main())
