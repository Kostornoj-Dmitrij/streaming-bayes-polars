import argparse
import json
import sys
import threading
import time
from pathlib import Path
import psutil
import pipeline

sys.path.insert(0, str(Path(__file__).parent))

CGROUP_PEAK = Path("/sys/fs/cgroup/memory.peak")
CGROUP_CURRENT = Path("/sys/fs/cgroup/memory.current")
CGROUP_MAX = Path("/sys/fs/cgroup/memory.max")


def read_cgroup(path: Path):
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    if text == "max":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _optional_version(module_name: str) -> str | None:
    try:
        return __import__(module_name).__version__
    except ImportError:
        return None


class MemoryMonitor(threading.Thread):
    def __init__(self, interval: float = 0.02):
        super().__init__(daemon=True)
        self.interval = interval
        self.proc = psutil.Process()
        self.rss_peak = 0
        self.anon_peak = 0
        self.cgroup_current_peak = 0
        self._stop_event = threading.Event()

    @staticmethod
    def _read_anon() -> int:
        try:
            with open("/sys/fs/cgroup/memory.stat", encoding="ascii") as f:
                for line in f:
                    if line.startswith("anon "):
                        return int(line.split()[1])
        except OSError:
            return 0
        return 0

    def run(self):
        while not self._stop_event.is_set():
            try:
                rss = self.proc.memory_info().rss
                if rss > self.rss_peak:
                    self.rss_peak = rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            anon = self._read_anon()
            if anon > self.anon_peak:
                self.anon_peak = anon
            cur = read_cgroup(CGROUP_CURRENT)
            if cur is not None and cur > self.cgroup_current_peak:
                self.cgroup_current_peak = cur
            time.sleep(self.interval)

    def stop(self):
        self._stop_event.set()
        self.join(timeout=2)


def main() -> int:
    p = argparse.ArgumentParser(description="Один запуск макета")
    p.add_argument("--data", required=True, help="каталог набора (с manifest.csv)")
    p.add_argument("--mode", choices=["stream", "full"], required=True)
    p.add_argument("--segments", type=int, default=50)
    p.add_argument("--alpha0", type=float, default=1.0)
    p.add_argument("--beta0", type=float, default=1.0)
    p.add_argument("--label", default="", help="метка запуска для имени файла")
    p.add_argument("--out", default="/work/results", help="каталог результатов")
    args = p.parse_args()

    monitor = MemoryMonitor()
    monitor.start()

    runner = pipeline.run_stream if args.mode == "stream" else pipeline.run_full
    status = "ok"
    error = None
    result = None
    t_start = time.perf_counter()
    try:
        result = runner(Path(args.data), args.segments, args.alpha0, args.beta0)
    except MemoryError as exc:
        status = "memory_error"
        error = str(exc)
    except Exception as exc:
        status = "error"
        error = f"{type(exc).__name__}: {exc}"
    wall = time.perf_counter() - t_start
    monitor.stop()

    peak_cgroup = read_cgroup(CGROUP_PEAK)
    limit = read_cgroup(CGROUP_MAX)

    payload = {
        "label": args.label,
        "mode": args.mode,
        "data": args.data,
        "segments": args.segments,
        "alpha0": args.alpha0,
        "beta0": args.beta0,
        "status": status,
        "error": error,
        "wall_s": wall,
        "compute_s": result["elapsed_s"] if result else None,
        "rss_peak_bytes": monitor.rss_peak,
        "anon_peak_bytes": monitor.anon_peak,
        "cgroup_peak_bytes": peak_cgroup,
        "cgroup_limit_bytes": limit,
        "cgroup_current_peak_bytes": monitor.cgroup_current_peak,
        "versions": {
            "python": sys.version.split()[0],
            "polars": __import__("polars").__version__,
            "pyarrow": _optional_version("pyarrow"),
            "numpy": _optional_version("numpy"),
        },
        "counters": result["counters"] if result else None,
        "mean_score": result["mean_score"] if result else None,
    }

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = args.label or f"{args.mode}_{int(time.time())}"
    out_path = out_dir / f"{name}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
