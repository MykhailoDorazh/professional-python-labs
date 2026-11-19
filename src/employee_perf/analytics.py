"""Payroll analytics on a large in-memory dataset: baseline Python vs NumPy.

All money values are integer cents, so Python and NumPy results can be
compared exactly (``==``) instead of with a floating point tolerance.

Workloads:
* ``department_stats`` / ``payroll_stats`` — aggregation: payroll, average,
  min/max salary per department and for the whole company;
* ``rank_employees`` — sorting/ranking: top earners and rank inside department;
* ``project_career`` — CPU-heavy forecast of earnings for 30 years with monthly
  salary indexation rounded to cents every month, done for every employee.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import numpy.typing as npt

DEPARTMENTS = ("IT", "FIN", "HR", "LOG", "SALES", "LAW", "MKT", "OPS", "R&D", "SUP")
BASE_SALARY = (60_000, 42_000, 35_000, 30_000, 38_000, 45_000, 36_000, 33_000, 55_000, 28_000)
INDEXATION_BP = (900, 600, 500, 450, 700, 550, 650, 400, 1000, 350)  # annual, basis points
MONTHS = 360  # 30-year career forecast
MONTH_DENOMINATOR = 12 * 10_000

IntArray = npt.NDArray[np.int64]


@dataclass(frozen=True)
class Dataset:
    """Column-oriented data: one entry per employee."""

    department: list[int]  # index in DEPARTMENTS
    salary: list[int]  # monthly salary, cents
    rate_bp: list[int]  # annual indexation of the salary, basis points

    @property
    def n_employees(self) -> int:
        return len(self.salary)

    def as_numpy(self) -> NumpyDataset:
        return NumpyDataset(np.asarray(self.department, dtype=np.int64),
                            np.asarray(self.salary, dtype=np.int64),
                            np.asarray(self.rate_bp, dtype=np.int64))


@dataclass(frozen=True)
class NumpyDataset:
    department: IntArray
    salary: IntArray
    rate_bp: IntArray


def generate_dataset(n_employees: int, seed: int = 6) -> Dataset:
    """Deterministic synthetic company: salaries depend on the department (±60 %)."""
    rng = random.Random(seed)
    department, salary, rate = [], [], []
    for _ in range(n_employees):
        d = rng.randrange(len(DEPARTMENTS))
        department.append(d)
        salary.append(int(BASE_SALARY[d] * rng.uniform(0.4, 1.6)) * 100)
        rate.append(INDEXATION_BP[d])
    return Dataset(department, salary, rate)


# ---------- workload 1: aggregation ----------
def department_stats_python(data: Dataset) -> dict[int, tuple[int, int, int, int]]:
    """Baseline: {department: (count, payroll, min, max)} with one Python loop."""
    stats: dict[int, list[int]] = {}
    for d, s in zip(data.department, data.salary, strict=True):
        row = stats.get(d)
        if row is None:
            stats[d] = [1, s, s, s]
        else:
            row[0] += 1
            row[1] += s
            if s < row[2]:
                row[2] = s
            if s > row[3]:
                row[3] = s
    return {d: (c, t, lo, hi) for d, (c, t, lo, hi) in sorted(stats.items())}


def department_stats_numpy(data: NumpyDataset) -> dict[int, tuple[int, int, int, int]]:
    """Vectorized: bincount for count/payroll, ufunc.at for min/max."""
    n = len(DEPARTMENTS)
    count = np.bincount(data.department, minlength=n)
    payroll = np.bincount(data.department, weights=data.salary, minlength=n)
    low = np.full(n, np.iinfo(np.int64).max, dtype=np.int64)
    high = np.zeros(n, dtype=np.int64)
    np.minimum.at(low, data.department, data.salary)
    np.maximum.at(high, data.department, data.salary)
    return {d: (int(count[d]), int(round(payroll[d])), int(low[d]), int(high[d]))
            for d in range(n) if count[d]}


def payroll_stats_python(data: Dataset) -> dict[str, float]:
    """Company totals: count / payroll / average / std / min / max salary."""
    salaries = data.salary
    count = len(salaries)
    total = 0
    minimum = maximum = salaries[0]
    for value in salaries:
        total += value
        if value < minimum:
            minimum = value
        if value > maximum:
            maximum = value
    mean = total / count
    variance = 0.0
    for value in salaries:
        variance += (value - mean) ** 2
    return {"count": count, "payroll": total, "average": mean,
            "std": math.sqrt(variance / count), "min": minimum, "max": maximum}


def payroll_stats_numpy(data: NumpyDataset) -> dict[str, float]:
    s = data.salary
    return {"count": int(s.size), "payroll": int(s.sum()), "average": float(s.mean()),
            "std": float(s.std()), "min": int(s.min()), "max": int(s.max())}


# ---------- workload 2: sorting / ranking ----------
def rank_employees_python(data: Dataset, top: int = 10) -> tuple[list[int], list[int]]:
    """Top earners of the company and rank of every employee inside his department
    (1 = highest salary; ties are broken by the employee index)."""
    order = sorted(range(data.n_employees), key=lambda i: (data.department[i], -data.salary[i], i))
    rank = [0] * data.n_employees
    current, position = -1, 0
    for i in order:
        if data.department[i] != current:
            current, position = data.department[i], 0
        position += 1
        rank[i] = position
    best = sorted(range(data.n_employees), key=lambda i: (-data.salary[i], i))[:top]
    return best, rank


def rank_employees_numpy(data: NumpyDataset, top: int = 10) -> tuple[list[int], IntArray]:
    n = data.salary.size
    index = np.arange(n)
    order = np.lexsort((index, -data.salary, data.department))  # last key is primary
    dept_sorted = data.department[order]
    starts = np.r_[0, np.flatnonzero(np.diff(dept_sorted)) + 1]
    group_start = np.repeat(starts, np.diff(np.r_[starts, n]))
    rank = np.empty(n, dtype=np.int64)
    rank[order] = np.arange(n) - group_start + 1
    best = np.lexsort((index, -data.salary))[:top]
    return [int(i) for i in best], rank


# ---------- workload 3: CPU-bound career projection ----------
def monthly_indexation(salary: int, rate_bp: int) -> int:
    """Salary increase for one month, rounded half up to a cent (exact integer arithmetic)."""
    return (2 * salary * rate_bp + MONTH_DENOMINATOR) // (2 * MONTH_DENOMINATOR)


def project_career(salary: int, rate_bp: int, months: int = MONTHS) -> int:
    """Total earnings for `months` with monthly indexation — 360 dependent steps."""
    total = 0
    for _ in range(months):
        total += salary
        salary += (2 * salary * rate_bp + MONTH_DENOMINATOR) // (2 * MONTH_DENOMINATOR)
    return total


def project_chunk(chunk: tuple[list[int], list[int]]) -> list[int]:
    """Projection of a chunk of employees (unit of work for thread/process pools)."""
    salaries, rates = chunk
    return [project_career(s, r) for s, r in zip(salaries, rates, strict=True)]


def project_careers_python(salaries: list[int], rates: list[int]) -> list[int]:
    """Baseline: one employee after another."""
    return project_chunk((salaries, rates))


def project_careers_numpy(salaries: IntArray, rates: IntArray, months: int = MONTHS) -> IntArray:
    """Vectorized over employees: 360 array operations instead of 360 * N Python steps."""
    salary = salaries.astype(np.int64).copy()
    rates = rates.astype(np.int64)
    total = np.zeros_like(salary)
    for _ in range(months):
        total += salary
        salary += (2 * salary * rates + MONTH_DENOMINATOR) // (2 * MONTH_DENOMINATOR)
    return total


# ---------- report used for profiling ----------
def build_report(data: Dataset) -> dict[str, object]:
    """Baseline HR report: everything in pure Python (profiled with cProfile)."""
    departments = department_stats_python(data)
    company = payroll_stats_python(data)
    best, rank = rank_employees_python(data)
    careers = project_careers_python(data.salary, data.rate_bp)
    return {"departments": departments, "company": company, "top_earners": best,
            "first_in_department": sum(1 for r in rank if r == 1),
            "career_total": sum(careers)}


def build_report_optimized(data: Dataset, arrays: NumpyDataset | None = None) -> dict[str, object]:
    """The same report with the fastest variants chosen by the benchmark (NumPy)."""
    arrays = arrays or data.as_numpy()
    best, rank = rank_employees_numpy(arrays)
    return {"departments": department_stats_numpy(arrays), "company": payroll_stats_numpy(arrays),
            "top_earners": best, "first_in_department": int(np.count_nonzero(rank == 1)),
            "career_total": int(project_careers_numpy(arrays.salary, arrays.rate_bp).sum())}


# ---------- caching ----------
class DepartmentStatistics:
    """Expensive department statistics with lru_cache and version-based invalidation.

    The cache key is (department, version). A salary change in a department or a
    transfer between departments increments the versions, so the next request
    is a cache miss and a stale entry is never returned.
    """

    def __init__(self, data: Dataset, maxsize: int = 128) -> None:
        self.data = data
        self.versions: dict[int, int] = {}
        self._cached = lru_cache(maxsize=maxsize)(self._compute)

    def _compute(self, department: int, version: int) -> tuple[int, int, float, int]:
        """Scan of all employees: (headcount, payroll, average, max salary)."""
        count = total = high = 0
        for d, s in zip(self.data.department, self.data.salary, strict=True):
            if d == department:
                count += 1
                total += s
                high = max(high, s)
        return count, total, total / count if count else 0.0, high

    def get(self, department: int) -> tuple[int, int, float, int]:
        return self._cached(department, self.versions.get(department, 0))

    def _touch(self, department: int) -> None:
        self.versions[department] = self.versions.get(department, 0) + 1  # invalidation

    def change_salary(self, employee: int, salary: int) -> None:
        self.data.salary[employee] = salary
        self._touch(self.data.department[employee])

    def transfer(self, employee: int, department: int) -> None:
        old = self.data.department[employee]
        self.data.department[employee] = department
        self._touch(old)
        self._touch(department)

    def cache_info(self) -> object:
        return self._cached.cache_info()

    def clear(self) -> None:
        self._cached.cache_clear()
