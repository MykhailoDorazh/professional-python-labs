# Employee Perf — profiling and optimization

Навчальний проєкт з дисципліни «Професійний Python».
Лабораторна робота №9, варіант 6 — профілювання та оптимізація аналітики обліку
працівників (продовження ЛР №7–8: SQLite + REST API).

## New modules

- `analytics.py` — синтетичний набір даних (10 000 … 2 000 000 працівників),
  baseline на Python-циклах і NumPy-версії: статистика відділів, фонд / середня /
  максимальна зарплата, рейтинг працівників (сортування), прогноз заробітку з
  індексацією (CPU-bound), `DepartmentStatistics` з `lru_cache` та invalidation;
- `parallel.py` — `threading.Thread`, `ThreadPoolExecutor`, `ProcessPoolExecutor`,
  паралельний імпорт файлів філій (I/O-bound), `SharedPayrollFund` з race condition і `Lock`;
- `caching.py` — кеш `GET /departments/{id}/statistics` з invalidation після зміни
  зарплати, переведення, прийняття чи звільнення працівника (`GET /cache` — статистика);
- `profiling.py` — cProfile і tracemalloc;
- `benchmarks/benchmark.py` — серії вимірювань (5 повторів), CSV у `benchmarks/results/`,
  `benchmarks/plot.py` — графіки часу і speedup.

## Usage

```
python -m pip install -e ".[dev]"
python -m employee_perf.profiling cpu
python -m employee_perf.profiling memory
python benchmarks\benchmark.py               # усі секції (~15 хв)
python benchmarks\benchmark.py cpu workers   # окремі секції
python benchmarks\plot.py
pytest -v
```

## Author

Student: Дораж Михайло
Group: ФеП-31
