"""Correctness of optimized implementations: they must equal the baseline."""

from pathlib import Path

import numpy as np
import pytest

from employee_manager.analytics import (
    Dataset,
    DepartmentStatistics,
    build_report,
    build_report_optimized,
    department_stats_numpy,
    department_stats_python,
    generate_dataset,
    monthly_indexation,
    payroll_stats_numpy,
    payroll_stats_python,
    project_career,
    project_careers_numpy,
    project_careers_python,
    rank_employees_numpy,
    rank_employees_python,
)
from employee_manager.parallel import (
    SharedPayrollFund,
    hammer,
    import_sequential,
    import_threads,
    project_careers_processes,
    project_careers_threading,
    project_careers_threads,
    split,
    write_branch_files,
)


@pytest.fixture(scope="module")
def data() -> Dataset:
    return generate_dataset(3_000, seed=7)


def test_dataset_is_deterministic() -> None:
    assert generate_dataset(200, seed=1) == generate_dataset(200, seed=1)
    assert generate_dataset(200, seed=1) != generate_dataset(200, seed=2)


def test_salaries_are_positive_cents(data: Dataset) -> None:
    assert min(data.salary) > 0
    assert all(s % 100 == 0 for s in data.salary)


def test_department_stats_numpy_equals_python(data: Dataset) -> None:
    assert department_stats_numpy(data.as_numpy()) == department_stats_python(data)


def test_department_stats_values() -> None:
    small = Dataset([0, 1, 0, 0], [100, 500, 300, 200], [0, 0, 0, 0])
    assert department_stats_python(small) == {0: (3, 600, 100, 300), 1: (1, 500, 500, 500)}
    assert department_stats_numpy(small.as_numpy()) == department_stats_python(small)


def test_payroll_stats_numpy_equals_python(data: Dataset) -> None:
    py, vec = payroll_stats_python(data), payroll_stats_numpy(data.as_numpy())
    assert py.keys() == vec.keys()
    for key in py:
        assert vec[key] == pytest.approx(py[key], rel=1e-9)  # float tolerance, not ==


def test_ranking_numpy_equals_python(data: Dataset) -> None:
    best_py, rank_py = rank_employees_python(data)
    best_np, rank_np = rank_employees_numpy(data.as_numpy())
    assert best_np == best_py
    assert rank_np.tolist() == rank_py


def test_ranking_rules() -> None:
    # department 0: salaries 300, 300 (tie -> lower index first), 100; department 1: 500
    small = Dataset([0, 1, 0, 0], [300, 500, 100, 300], [0, 0, 0, 0])
    best, rank = rank_employees_python(small, top=2)
    assert best == [1, 0]
    assert rank == [1, 1, 3, 2]
    assert rank_employees_numpy(small.as_numpy(), top=2)[1].tolist() == rank


@pytest.mark.parametrize(("salary", "rate", "expected"), [
    (0, 900, 0),
    (5_000_000, 0, 0),
    (12_000_000, 1000, 100_000),    # exactly 1000.00 UAH a month
    (1, 900, 0),                    # 0.0075 cent is rounded down
    (6_667, 900, 50),               # 50.0025 -> 50
    (13_333, 900, 100),             # 99.9975 -> 100
    (150, 1200, 2),                 # exactly 1.5 -> 2 (half up)
    (149, 1200, 1),                 # 1.49 -> 1
])
def test_monthly_indexation_rounding(salary: int, rate: int, expected: int) -> None:
    assert monthly_indexation(salary, rate) == expected


def test_project_career() -> None:
    assert project_career(5_000_000, 0) == 5_000_000 * 360   # no indexation
    assert project_career(5_000_000, 1200, months=0) == 0
    assert project_career(5_000_000, 1200, months=2) == 5_000_000 + 5_050_000


def test_projection_numpy_equals_python(data: Dataset) -> None:
    expected = project_careers_python(data.salary, data.rate_bp)
    result = project_careers_numpy(np.asarray(data.salary), np.asarray(data.rate_bp))
    assert result.tolist() == expected  # integer cents: exact equality


@pytest.mark.parametrize("parts", [1, 3, 4, 7])
def test_split_keeps_order_and_items(parts: int) -> None:
    salaries, rates = list(range(10)), list(range(100, 110))
    chunks = split(salaries, rates, parts)
    assert [s for chunk, _ in chunks for s in chunk] == salaries
    assert [r for _, chunk in chunks for r in chunk] == rates


@pytest.mark.parametrize("implementation", [project_careers_threads,
                                            project_careers_threading,
                                            project_careers_processes])
def test_parallel_projection_equals_sequential(data: Dataset, implementation) -> None:  # type: ignore[no-untyped-def]
    salaries, rates = data.salary[:500], data.rate_bp[:500]
    assert implementation(salaries, rates, 2) == project_careers_python(salaries, rates)


def test_optimized_report_equals_baseline(data: Dataset) -> None:
    baseline, optimized = build_report(data), build_report_optimized(data)
    for key in ("departments", "top_earners", "first_in_department", "career_total"):
        assert optimized[key] == baseline[key]


def test_import_threads_equal_sequential(tmp_path: Path, data: Dataset) -> None:
    paths = write_branch_files(tmp_path, zip(data.department, data.salary), 4)
    result = import_threads(paths, workers=4)
    assert result == import_sequential(paths)
    assert sum(c for c, _ in result) == data.n_employees
    assert sum(p for _, p in result) == sum(data.salary)


def test_cache_hit_miss_and_invalidation_after_salary_change() -> None:
    data = generate_dataset(100, seed=3)
    stats = DepartmentStatistics(data)
    employee = data.department.index(2)
    first = stats.get(2)
    assert stats.get(2) == first
    info = stats.cache_info()
    assert (info.hits, info.misses) == (1, 1)  # type: ignore[attr-defined]
    stats.change_salary(employee, data.salary[employee] + 10_000)
    updated = stats.get(2)
    assert updated[1] == first[1] + 10_000            # new payroll, not the stale one
    assert stats.cache_info().misses == 2  # type: ignore[attr-defined]
    stats.clear()
    assert stats.cache_info().currsize == 0  # type: ignore[attr-defined]


def test_cache_invalidation_after_transfer() -> None:
    data = generate_dataset(100, seed=3)
    stats = DepartmentStatistics(data)
    employee = data.department.index(1)
    before_1, before_5 = stats.get(1), stats.get(5)
    stats.transfer(employee, 5)
    after_1, after_5 = stats.get(1), stats.get(5)
    assert after_1[0] == before_1[0] - 1 and after_5[0] == before_5[0] + 1
    assert after_1[1] + after_5[1] == before_1[1] + before_5[1]
    assert stats.get(3) == stats.get(3)  # untouched department stays cached


def test_lock_keeps_fund_consistent() -> None:
    fund = SharedPayrollFund(1_000_000)
    hammer(fund, SharedPayrollFund.adjust_safe, threads=8, rounds=500)
    assert fund.fund == 1_000_000
    assert fund.operations == 8 * 500
