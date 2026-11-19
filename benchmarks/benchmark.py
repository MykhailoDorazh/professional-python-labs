"""Benchmarks of the payroll analytics: ``python benchmarks/benchmark.py SECTION``.

Sections:
  cpu        career earnings projection (CPU-bound): sequential / threads / processes /
             NumPy, 3 dataset sizes, 5 runs each
  workers    scaling of ThreadPoolExecutor and ProcessPoolExecutor: 1, 2, 4, 8, 12 workers
  aggregate  department statistics + payroll stats + ranking: Python vs NumPy, 3 sizes
  io         parallel import of 8 branch files: sequential vs ThreadPoolExecutor
  cache      lru_cache of department statistics: cold / warm, invalidation
  lock       race condition without Lock and the price of synchronization
Results are written to benchmarks/results/<section>.csv.
"""

from __future__ import annotations

import csv
import os
import statistics
import sys
import tempfile
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from time import perf_counter

import numpy as np

from employee_perf.analytics import (
    DepartmentStatistics,
    department_stats_numpy,
    department_stats_python,
    generate_dataset,
    payroll_stats_numpy,
    payroll_stats_python,
    project_careers_numpy,
    project_careers_python,
    rank_employees_numpy,
    rank_employees_python,
)
from employee_perf.parallel import (
    SharedPayrollFund,
    hammer,
    import_sequential,
    import_threads,
    project_careers_processes,
    project_careers_threads,
    write_branch_files,
)

RESULTS = Path(__file__).parent / "results"
REPEATS = 5


def measure(func: Callable[[], object], repeats: int = REPEATS) -> list[float]:
    times = []
    for _ in range(repeats):
        started = perf_counter()
        func()
        times.append(perf_counter() - started)
    return times


def peak_mb(func: Callable[[], object]) -> float:
    """Peak Python-allocated memory of one call (tracemalloc; child processes not seen)."""
    tracemalloc.start()
    func()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak / 1024 / 1024


def save(section: str, header: list[str], rows: list[list[object]]) -> None:
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / f"{section}.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def fmt_runs(times: list[float]) -> str:
    return " ".join(f"{t:6.3f}" for t in times)


# ---------------------------------------------------------------- cpu
def bench_cpu() -> None:
    print(f"CPU-bound: прогноз заробітку за 30 років (360 місяців), CPU count = {os.cpu_count()}")
    print(f"{'Праців.':>8} {'Метод':<13}{'W':>3}  {'Run 1..5, s':<35}{'Mean':>7}"
          f"{'Median':>8}{'Peak MB':>9}{'Speedup':>9}")
    rows: list[list[object]] = []
    for size in (10_000, 50_000, 100_000):
        data = generate_dataset(size)
        salaries, rates = data.salary, data.rate_bp
        np_sal, np_rates = np.asarray(salaries, np.int64), np.asarray(rates, np.int64)
        expected = project_careers_python(salaries, rates)
        methods: list[tuple[str, int | str, Callable[[], object]]] = [
            ("Sequential", 1, lambda: project_careers_python(salaries, rates)),
            ("ThreadPool", 4, lambda: project_careers_threads(salaries, rates, 4)),
            ("ProcessPool", 4, lambda: project_careers_processes(salaries, rates, 4)),
            ("NumPy", "-", lambda: project_careers_numpy(np_sal, np_rates)),
        ]
        baseline = 0.0
        for name, workers, func in methods:
            result = func()
            got = result.tolist() if isinstance(result, np.ndarray) else result
            assert got == expected, f"{name} gives a different result"  # correctness
            times = measure(func)
            median = statistics.median(times)
            baseline = baseline or median
            # tracemalloc slows the pure-Python loops ~10x: peak only up to 50 000
            peak = peak_mb(func) if size <= 50_000 else float("nan")
            print(f"{size:>8} {name:<13}{workers!s:>3}  {fmt_runs(times):<35}"
                  f"{statistics.mean(times):7.3f}{median:8.3f}{peak:9.2f}{baseline / median:8.2f}x")
            rows.append([size, name, workers, *[round(t, 4) for t in times],
                         round(statistics.mean(times), 4), round(median, 4), round(peak, 2),
                         round(baseline / median, 2)])
    print("Усі реалізації дають ідентичний результат (перевірено ==); speedup за медіаною.")
    save("cpu", ["employees", "method", "workers", "run1", "run2", "run3", "run4", "run5",
                 "mean_s", "median_s", "peak_mb", "speedup"], rows)


# ---------------------------------------------------------------- workers
def bench_workers() -> None:
    size = 100_000
    data = generate_dataset(size)
    salaries, rates = data.salary, data.rate_bp
    base = statistics.median(measure(lambda: project_careers_python(salaries, rates), 3))
    print(f"Масштабування, {size} працівників, 3 повтори (медіана); sequential = {base:.3f} s")
    print(f"{'Workers':>7} {'ThreadPool, s':>14} {'speedup':>8} {'ProcessPool, s':>15} {'speedup':>8}")
    rows: list[list[object]] = []
    for workers in (1, 2, 4, 8, 12):
        t = statistics.median(measure(lambda: project_careers_threads(salaries, rates, workers), 3))
        p = statistics.median(measure(lambda: project_careers_processes(salaries, rates, workers), 3))
        print(f"{workers:>7} {t:14.3f} {base / t:7.2f}x {p:15.3f} {base / p:7.2f}x")
        rows.append([workers, round(t, 4), round(base / t, 2), round(p, 4), round(base / p, 2)])
    save("workers", ["workers", "threads_s", "threads_speedup", "processes_s",
                     "processes_speedup"], rows)


# ---------------------------------------------------------------- aggregate
def bench_aggregate() -> None:
    print("Статистика відділів + фонд/середня/max + рейтинг (сортування) працівників")
    print(f"{'Праців.':>9} {'Метод':<8} {'Run 1..5, s':<35}{'Mean':>7}{'Speedup':>9}")
    rows: list[list[object]] = []
    for size in (100_000, 500_000, 2_000_000):
        data = generate_dataset(size)
        arrays = data.as_numpy()

        def py() -> object:
            return (department_stats_python(data), payroll_stats_python(data),
                    rank_employees_python(data))

        def vec() -> object:
            return (department_stats_numpy(arrays), payroll_stats_numpy(arrays),
                    rank_employees_numpy(arrays))

        (d1, s1, (b1, r1)), (d2, s2, (b2, r2)) = py(), vec()  # type: ignore[misc]
        assert d1 == d2 and b1 == b2 and r1 == r2.tolist()
        assert all(abs(s1[k] - s2[k]) <= 1e-6 * max(1, abs(s1[k])) for k in s1)
        base = 0.0
        for name, func in (("Python", py), ("NumPy", vec)):
            times = measure(func)
            mean = statistics.mean(times)
            base = base or mean
            print(f"{size:>9} {name:<8} {fmt_runs(times):<35}{mean:7.3f}{base / mean:8.2f}x")
            rows.append([size, name, *[round(t, 4) for t in times], round(mean, 4),
                         round(base / mean, 2)])
    save("aggregate", ["employees", "method", "run1", "run2", "run3", "run4", "run5",
                       "mean_s", "speedup"], rows)


# ---------------------------------------------------------------- io
def bench_io() -> None:
    data = generate_dataset(1_000_000)
    folder = Path(tempfile.mkdtemp()) / "branches"
    paths = write_branch_files(folder, zip(data.department, data.salary), 8)
    size = sum(p.stat().st_size for p in paths) / 1024 / 1024
    print(f"I/O: імпорт 8 файлів філій ({size:.1f} MB, 1 000 000 працівників), 5 повторів")
    rows: list[list[object]] = []
    for latency, title in ((0.0, "локальний диск"), (0.05, "віддалене сховище, +50 мс/файл")):
        assert import_threads(paths, latency) == import_sequential(paths, latency)
        seq = statistics.mean(measure(lambda: import_sequential(paths, latency)))
        thr = statistics.mean(measure(lambda: import_threads(paths, latency, 8)))
        print(f"  {title:<32} sequential {seq:6.3f} s | ThreadPool(8) {thr:6.3f} s | "
              f"speedup {seq / thr:5.2f}x")
        rows.append([title, round(seq, 4), round(thr, 4), round(seq / thr, 2)])
    save("io", ["scenario", "sequential_s", "threads_s", "speedup"], rows)


# ---------------------------------------------------------------- cache
def bench_cache() -> None:
    data = generate_dataset(1_000_000)
    stats = DepartmentStatistics(data)
    departments = [0, 1, 2, 3, 4]
    print("Кешування статистики відділу (lru_cache, ключ = (відділ, версія)), 1 000 000 працівників")
    started = perf_counter()
    for d in departments:
        stats.get(d)
    cold = perf_counter() - started
    started = perf_counter()
    for _ in range(100):
        for d in departments:
            stats.get(d)
    warm = (perf_counter() - started) / 100
    print(f"  cold (5 відділів, miss)   : {cold * 1000:9.3f} ms")
    ratio = f"{cold / warm:,.0f}".replace(",", " ")
    print(f"  warm (5 відділів, hit)    : {warm * 1000:9.3f} ms  -> speedup {ratio}x")
    print(f"  {stats.cache_info()}")
    employee = data.department.index(1)
    before = stats.get(1)
    stats.change_salary(employee, data.salary[employee] + 1_000_000)  # +10 000.00 UAH
    started = perf_counter()
    after = stats.get(1)
    miss = perf_counter() - started
    print(f"  відділ FIN до зміни      : {before[:2]}")
    print(f"  після +10 000.00 грн     : {after[:2]}  (miss, {miss * 1000:.1f} ms)")
    print(f"  кеш без invalidation дав би: {stats._cached(1, 0)[:2]}  <- застаріле значення")
    stats.transfer(employee, 2)
    print(f"  переведення FIN -> HR: версії {stats.versions}, FIN тепер {stats.get(1)[0]} осіб")
    print(f"  {stats.cache_info()}")
    save("cache", ["cold_ms", "warm_ms", "speedup"],
         [[round(cold * 1000, 3), round(warm * 1000, 4), round(cold / warm)]])


# ---------------------------------------------------------------- lock
def bench_lock() -> None:
    print("Синхронізація: 8 потоків, 4 x 2000 премій +100 і 4 x 2000 коригувань -100 фонду")
    rows: list[list[object]] = []
    for name, method in (("без Lock", SharedPayrollFund.adjust_unsafe),
                         ("з Lock", SharedPayrollFund.adjust_safe)):
        results = []
        for _ in range(5):
            fund = SharedPayrollFund(1_000_000)
            elapsed = hammer(fund, method)
            results.append((fund.fund, elapsed))
        funds = [b for b, _ in results]
        mean = statistics.mean(t for _, t in results)
        print(f"  {name:<9} очікувано 1000000, отримано {funds}  ({mean * 1000:.0f} ms)")
        rows.append([name, *funds, round(mean, 4)])
    save("lock", ["variant", "run1", "run2", "run3", "run4", "run5", "mean_s"], rows)


SECTIONS = {"cpu": bench_cpu, "workers": bench_workers, "aggregate": bench_aggregate,
            "io": bench_io, "cache": bench_cache, "lock": bench_lock}

if __name__ == "__main__":
    for section in sys.argv[1:] or list(SECTIONS):
        SECTIONS[section]()
        print()
