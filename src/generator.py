import argparse
import csv
import json
import sys
from pathlib import Path
import numpy as np
import polars as pl


def generate(out_dir: Path, total_rows: int, rows_per_part: int,
             segments: int = 50, seed: int = 20261107,
             true_alpha: float = 2.0, true_beta: float = 8.0) -> dict:
    if total_rows <= 0 or rows_per_part <= 0:
        raise ValueError("размеры набора и порции должны быть положительными")
    if total_rows < rows_per_part:
        raise ValueError("порция не может быть больше всего набора")

    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    true_p = rng.beta(true_alpha, true_beta, size=segments)
    weights = rng.dirichlet(np.full(segments, 1.0))

    manifest = []
    event_id = 0
    part_no = 0
    remaining = total_rows
    while remaining > 0:
        n = min(rows_per_part, remaining)
        seg = rng.choice(segments, size=n, p=weights).astype(np.uint32)
        conv = (rng.random(n) < true_p[seg]).astype(np.uint8)
        eid = np.arange(event_id, event_id + n, dtype=np.uint64)
        event_id += n

        df = pl.DataFrame({
            "event_id": eid,
            "segment_id": seg,
            "converted": conv,
        })
        path = out_dir / f"part_{part_no:05d}.parquet"
        df.write_parquet(path, compression="zstd", statistics=True)

        manifest.append({
            "file": path.name,
            "rows": n,
            "decoded_used_bytes": int(n * 5),
        })
        part_no += 1
        remaining -= n

    info = {
        "seed": seed,
        "total_rows": total_rows,
        "rows_per_part": rows_per_part,
        "parts": part_no,
        "segments": segments,
        "true_alpha": true_alpha,
        "true_beta": true_beta,
        "true_p": true_p.tolist(),
        "segment_weights": weights.tolist(),
        "columns": ["event_id: UInt64", "segment_id: UInt32", "converted: UInt8"],
    }
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as f:
        json.dump({"info": info, "parts": manifest}, f, ensure_ascii=False, indent=2)

    with open(out_dir / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "rows", "decoded_used_bytes"])
        for m in manifest:
            w.writerow([m["file"], m["rows"], m["decoded_used_bytes"]])
    return info


def main() -> int:
    p = argparse.ArgumentParser(description="Генератор порций Parquet")
    p.add_argument("--out", required=True, help="каталог набора данных")
    p.add_argument("--rows", type=int, required=True, help="всего строк")
    p.add_argument("--part", type=int, default=5_000_000, help="строк в порции")
    p.add_argument("--segments", type=int, default=50)
    p.add_argument("--seed", type=int, default=20261107)
    args = p.parse_args()

    info = generate(Path(args.out), args.rows, args.part, args.segments, args.seed)
    print(json.dumps({
        "rows": info["total_rows"],
        "parts": info["parts"],
        "segments": info["segments"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
