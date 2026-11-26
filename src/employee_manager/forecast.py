"""Payroll forecast with monthly salary indexation (NumPy, chosen in laboratory work 9).

Money is integer cents; the vectorized version gives exactly the same result
as the reference loop (rounding half up to a cent every month).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

MONTH_DENOMINATOR = 12 * 10_000
DEFAULT_INDEXATION_BP = 600  # 6 % a year

IntArray = npt.NDArray[np.int64]


def project_earnings(salary: int, rate_bp: int, months: int) -> int:
    """Reference implementation: total earnings of one employee for `months`."""
    total = 0
    for _ in range(months):
        total += salary
        salary += (2 * salary * rate_bp + MONTH_DENOMINATOR) // (2 * MONTH_DENOMINATOR)
    return total


def project_payroll(salaries: IntArray, rates: IntArray, months: int) -> IntArray:
    """Vectorized over employees: `months` array operations instead of a Python loop
    per employee."""
    salary = salaries.astype(np.int64).copy()
    rates = rates.astype(np.int64)
    total = np.zeros_like(salary)
    for _ in range(months):
        total += salary
        salary += (2 * salary * rates + MONTH_DENOMINATOR) // (2 * MONTH_DENOMINATOR)
    return total
