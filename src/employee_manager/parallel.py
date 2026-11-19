"""Threads and processes: CPU-bound projection, I/O-bound import, Lock."""

from __future__ import annotations

import csv
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from employee_manager.analytics import DEPARTMENTS, project_chunk


def split(salaries: list[int], rates: list[int], parts: int) -> list[tuple[list[int], list[int]]]:
    """Contiguous chunks: few large tasks keep pickling/IPC overhead low."""
    size = -(-len(salaries) // parts)  # ceil division
    return [(salaries[i:i + size], rates[i:i + size]) for i in range(0, len(salaries), size)]


def _project_with(executor: Executor, salaries: list[int], rates: list[int],
                  chunks: int) -> list[int]:
    result: list[int] = []
    for part in executor.map(project_chunk, split(salaries, rates, chunks)):
        result.extend(part)  # map() keeps the order of chunks
    return result


def project_careers_threads(salaries: list[int], rates: list[int], workers: int = 4) -> list[int]:
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return _project_with(executor, salaries, rates, workers)


def project_careers_processes(salaries: list[int], rates: list[int],
                              workers: int = 4) -> list[int]:
    with ProcessPoolExecutor(max_workers=workers) as executor:
        return _project_with(executor, salaries, rates, workers)


def project_careers_threading(salaries: list[int], rates: list[int],
                              workers: int = 4) -> list[int]:
    """Low-level variant with threading.Thread, start() and join()."""
    chunks = split(salaries, rates, workers)
    results: list[list[int]] = [[] for _ in chunks]

    def worker(index: int) -> None:
        results[index] = project_chunk(chunks[index])

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(chunks))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return [value for part in results for value in part]


# ---------- I/O-bound: parallel import of employee files ----------
def write_branch_files(folder: Path, rows: Iterable[tuple[int, int]], files: int) -> list[Path]:
    """Split employees into CSV files of branches (department, salary in cents)."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"branch_{i:02d}.csv" for i in range(files)]
    handles = [path.open("w", newline="", encoding="utf-8") for path in paths]
    writers = [csv.writer(h) for h in handles]
    for w in writers:
        w.writerow(["department", "salary_cents"])
    for n, (department, salary) in enumerate(rows):
        writers[n % files].writerow([DEPARTMENTS[department], salary])
    for h in handles:
        h.close()
    return paths


def import_file(path: Path, latency: float = 0.0) -> tuple[int, int]:
    """Import one file: (employees, payroll). `latency` simulates remote storage."""
    if latency:
        time.sleep(latency)  # waiting for I/O releases the GIL
    count = payroll = 0
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            count += 1
            payroll += int(row["salary_cents"])
    return count, payroll


def import_sequential(paths: list[Path], latency: float = 0.0) -> list[tuple[int, int]]:
    return [import_file(p, latency) for p in paths]


def import_threads(paths: list[Path], latency: float = 0.0,
                   workers: int = 8) -> list[tuple[int, int]]:
    with ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(lambda p: import_file(p, latency), paths))


# ---------- synchronization ----------
class SharedPayrollFund:
    """Payroll fund of a department changed by many threads.

    `adjust_unsafe` is a read-modify-write without a lock: the explicit
    `time.sleep(0)` gives the scheduler a chance to switch threads between
    reading and writing, which is exactly where a race condition happens.
    """

    def __init__(self, fund: int) -> None:
        self.fund = fund
        self.lock = threading.Lock()
        self.operations = 0

    def adjust_unsafe(self, amount: int) -> None:
        current = self.fund
        time.sleep(0)
        self.fund = current + amount
        self.operations += 1

    def adjust_safe(self, amount: int) -> None:
        with self.lock:  # critical section: one thread at a time
            current = self.fund
            time.sleep(0)
            self.fund = current + amount
            self.operations += 1


def hammer(fund: SharedPayrollFund, method: Callable[[SharedPayrollFund, int], None],
           threads: int = 8, rounds: int = 2_000) -> float:
    """Half of the threads add +100 (bonus), the other half -100 (correction) `rounds` times.

    The same number of increases and decreases: the final fund must not change.
    """
    def work(amount: int) -> None:
        for _ in range(rounds):
            method(fund, amount)

    pool = [threading.Thread(target=work, args=(100 if i % 2 == 0 else -100,))
            for i in range(threads)]
    started = time.perf_counter()
    for t in pool:
        t.start()
    for t in pool:
        t.join()
    return time.perf_counter() - started
