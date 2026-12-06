import csv
import json
import sys
from pathlib import Path
import matplotlib
import matplotlib.pyplot as plt

matplotlib.use("Agg")

RAW = Path("/work/results/raw")
META = Path("/work/results/meta")
FIG = Path("/work/figures")
SUMMARY = Path("/work/results/summary.csv")

SIZE_ORDER = ["small", "medium", "large"]
SIZE_LABELS = {
    "small": "1 ГиБ (200 млн строк)",
    "medium": "4 ГиБ (800 млн строк)",
    "large": "8 ГиБ (1,6 млрд строк)",
}


def load_all() -> list[dict]:
    runs = []
    if not META.exists():
        print("нет каталога результатов", file=sys.stderr)
        return runs
    for meta_path in sorted(META.glob("*.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
        detail_path = RAW / f"{meta['label']}.json"
        if detail_path.exists():
            meta["detail"] = json.loads(detail_path.read_text(encoding="utf-8-sig"))
        runs.append(meta)
    return runs


def summarize(runs: list[dict]) -> dict:
    cells: dict[tuple[str, str], list[dict]] = {}
    for r in runs:
        if r.get("status") == "ok":
            cells.setdefault((r["size"], r["mode"]), []).append(r)
    summary = {}
    for (size, mode), items in cells.items():
        times = [i.get("detail", {}).get("wall_s") or i["wall_s_host"] for i in items]
        peaks = [
            i.get("detail", {}).get("anon_peak_bytes")
            or i.get("detail", {}).get("rss_peak_bytes")
            or 0
            for i in items
        ]
        rows = [i["rows"] for i in items]
        summary[(size, mode)] = {
            "n_ok": len(items),
            "n_total": len([r for r in runs if r["size"] == size and r["mode"] == mode]),
            "time_mean_s": sum(times) / len(times),
            "time_min_s": min(times),
            "time_max_s": max(times),
            "peak_mean_bytes": sum(peaks) / len(peaks),
            "peak_min_bytes": min(peaks),
            "peak_max_bytes": max(peaks),
            "rows": rows[0],
        }
    return summary


def write_summary_csv(summary: dict):
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    with open(SUMMARY, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "размер", "режим", "строк", "успешных запусков", "всего запусков",
            "время среднее, с", "время мин, с", "время макс, с",
            "пик памяти средний, МиБ", "пик памяти мин, МиБ", "пик памяти макс, МиБ",
        ])
        for size in SIZE_ORDER:
            for mode in ["full", "stream"]:
                cell = summary.get((size, mode))
                if not cell:
                    w.writerow([SIZE_LABELS[size], mode, "", 0, "", "", "", "", "", "", ""])
                    continue
                w.writerow([
                    SIZE_LABELS[size],
                    mode,
                    f'{cell["rows"]:,}'.replace(",", " "),
                    cell["n_ok"],
                    cell["n_total"],
                    f'{cell["time_mean_s"]:.2f}',
                    f'{cell["time_min_s"]:.2f}',
                    f'{cell["time_max_s"]:.2f}',
                    f'{cell["peak_mean_bytes"] / 2**20:.0f}',
                    f'{cell["peak_min_bytes"] / 2**20:.0f}',
                    f'{cell["peak_max_bytes"] / 2**20:.0f}',
                ])


def plot_time(summary: dict, runs: list[dict]):
    fig, ax = plt.subplots(figsize=(7, 4.2))
    x_pos = {s: i for i, s in enumerate(SIZE_ORDER)}
    offsets = {"full": (10, 10), "stream": (10, -2)}
    for mode, label, color in [("full", "Полная загрузка", "#c44e52"),
                               ("stream", "Потоковый", "#4c72b0")]:
        xs, ys = [], []
        for size in SIZE_ORDER:
            cell = summary.get((size, mode))
            if cell:
                xs.append(x_pos[size])
                ys.append(cell["time_mean_s"])
        if xs:
            ax.plot(xs, ys, marker="o", label=label, color=color)
            for x, y in zip(xs, ys):
                ax.annotate(f"{y:.1f} с".replace(".", ","),
                            (x, y), textcoords="offset points",
                            xytext=offsets[mode], ha="left", fontsize=8)
    for r in runs:
        if r["status"] != "ok" and r["mode"] == "full":
            x, y = x_pos[r["size"]], ax.get_ylim()[0]
            ax.annotate("OOM", (x, y), textcoords="offset points", xytext=(0, 4),
                        ha="center", color="#c44e52", fontsize=9, fontweight="bold")
    ax.set_xticks(list(x_pos.values()))
    ax.set_xticklabels([SIZE_LABELS[s].split(" (")[0] for s in SIZE_ORDER])
    ax.set_xlabel("Размер входа (декодированные используемые колонки)")
    ax.set_ylabel("Время выполнения, с")
    ax.set_title("Время выполнения в зависимости от размера входа")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG / "fig_time.png", dpi=200)


def plot_memory(summary: dict, limit_mib: int | None, runs: list[dict]):
    fig, ax = plt.subplots(figsize=(7, 4.2))
    x_pos = {s: i for i, s in enumerate(SIZE_ORDER)}
    offsets = {"full": (10, 6), "stream": (10, 6)}
    for mode, label, color in [("full", "Полная загрузка", "#c44e52"),
                               ("stream", "Потоковый", "#4c72b0")]:
        xs, ys = [], []
        for size in SIZE_ORDER:
            cell = summary.get((size, mode))
            if cell:
                xs.append(x_pos[size])
                ys.append(cell["peak_mean_bytes"] / 2**20)
        if xs:
            ax.plot(xs, ys, marker="o", label=label, color=color)
            for x, y in zip(xs, ys):
                ax.annotate(f"{y:.0f} МиБ", (x, y),
                            textcoords="offset points",
                            xytext=offsets[mode], ha="left", fontsize=8)
    if limit_mib:
        ax.axhline(limit_mib, color="gray", linestyle="--", linewidth=1)
        ax.set_ylim(0, limit_mib * 1.18)
        ax.annotate(f"лимит контейнера {limit_mib} МиБ", (0.02, limit_mib),
                    xycoords=("axes fraction", "data"), va="bottom",
                    fontsize=8, color="gray")
    for r in runs:
        if r["status"] != "ok" and r["mode"] == "full":
            x = x_pos[r["size"]]
            ax.annotate("OOM", (x, limit_mib or 0), textcoords="offset points",
                        xytext=(0, 4), ha="center", color="#c44e52",
                        fontsize=9, fontweight="bold")
    ax.set_xticks(list(x_pos.values()))
    ax.set_xticklabels([SIZE_LABELS[s].split(" (")[0] for s in SIZE_ORDER])
    ax.set_xlabel("Размер входа (декодированные используемые колонки)")
    ax.set_ylabel("Пиковая память, МиБ")
    ax.set_title("Пиковая память в зависимости от размера входа")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG / "fig_memory.png", dpi=200)


def main() -> int:
    runs = load_all()
    if not runs:
        print("нет результатов для построения", file=sys.stderr)
        return 1
    FIG.mkdir(parents=True, exist_ok=True)
    summary = summarize(runs)
    write_summary_csv(summary)

    limit_mib = None
    for r in runs:
        peak = r.get("detail", {}).get("cgroup_limit_bytes")
        if peak:
            limit_mib = int(peak / 2**20)
            break

    plot_time(summary, runs)
    plot_memory(summary, limit_mib, runs)
    print(f"готово: {FIG}\\fig_time.png, {FIG}\\fig_memory.png, {SUMMARY}")
    print(json.dumps({f"{s}/{m}": round(c["time_mean_s"], 2) for (s, m), c in summary.items()},
                     ensure_ascii=False))
    print(json.dumps({f"{s}/{m}": round(c["peak_mean_bytes"] / 2**20) for (s, m), c in summary.items()},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
