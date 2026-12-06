import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from generator import generate
from model import BetaBernoulliModel
from pipeline import (
    compare_counters,
    reference_counters,
    run_full,
    run_stream,
)

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: str = ""):
    if condition:
        print(f"  [ok]   {name}")
    else:
        print(f"  [FAIL] {name} {detail}")
        FAILURES.append(name)


def test_manual_example():
    m = BetaBernoulliModel()
    check("начальный скор Beta(1,1)", abs(m.score(1) - 0.5) < 1e-15)
    m.update(1, 2, 8)
    check("скор после (2,8) = 0.25", abs(m.score(1) - 0.25) < 1e-15)
    m.update(1, 3, 7)
    check("скор после (3,7) = 6/22", abs(m.score(1) - 6 / 22) < 1e-12)
    check("счётчики (5, 15)", m.counters()[1] == (5, 15))


def test_partition_invariance():
    a = BetaBernoulliModel()
    a.update(0, 5, 15)
    b = BetaBernoulliModel()
    b.update(0, 2, 8)
    b.update(0, 3, 7)
    check("инвариант разбиения: счётчики", a.counters()[0] == b.counters()[0])
    check("инвариант разбиения: скор", abs(a.score(0) - b.score(0)) < 1e-12)


def test_empty_and_unknown_and_recount():
    m = BetaBernoulliModel()
    m.update_counts({})
    check("пустая порция не меняет состояние", m.counters() == {})
    s_unknown = m.score(999)
    check("неизвестный сегмент получает априорный скор", abs(s_unknown - 0.5) < 1e-15)
    m.update(7, 4, 6)
    m.update(7, 4, 6)
    check("повторный учёт удваивает счётчики", m.counters()[7] == (8, 12))


def test_pipeline_small(tmp: Path, quick: bool):
    rows = 50_000 if quick else 200_000
    part = 5_000
    data = tmp / "small"
    info = generate(data, total_rows=rows, rows_per_part=part, segments=10, seed=7)

    ref = reference_counters(data, info["segments"])
    r_stream = run_stream(data, info["segments"], 1.0, 1.0)
    r_full = run_full(data, info["segments"], 1.0, 1.0)
    c_stream = {int(k): v for k, v in r_stream["counters"].items()}
    c_full = {int(k): v for k, v in r_full["counters"].items()}

    check("stream == эталон", not compare_counters(ref, c_stream))
    check("full == эталон", not compare_counters(ref, c_full))
    check("stream == full", not compare_counters(c_stream, c_full))

    total_s = sum(v[0] for v in ref.values())
    total_f = sum(v[1] for v in ref.values())
    check("сумма счётчиков == числу строк",
          total_s + total_f == info["total_rows"],
          f"{total_s}+{total_f} != {info['total_rows']}")


def main() -> int:
    quick = "--quick" in sys.argv
    print("Проверки корректности Beta-Bernoulli и конвейера")
    print("[1/4] Ручной пример")
    test_manual_example()
    print("[2/4] Инвариант разбиения")
    test_partition_invariance()
    print("[3/4] Краевые случаи")
    test_empty_and_unknown_and_recount()
    print("[4/4] Конвейер против эталона")
    with tempfile.TemporaryDirectory() as tmp:
        test_pipeline_small(Path(tmp), quick)

    if FAILURES:
        print(f"\nИТОГ: {len(FAILURES)} проверок провалено: {FAILURES}")
        return 1
    print("\nИТОГ: все проверки пройдены")
    return 0


if __name__ == "__main__":
    sys.exit(main())
