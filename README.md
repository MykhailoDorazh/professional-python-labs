# Employee Manager

REST API обліку працівників: працівники, відділи, статистика зарплат і фонду оплати
праці. Навчальний проєкт з дисципліни «Професійний Python», лабораторна робота №10,
варіант 6 — підсумок ЛР №1–9, підготовлений до розгортання.

- пакет: `employee-manager` (import name `employee_manager`), версія 1.0.0;
- FastAPI + Pydantic, SQLAlchemy 2.0 + SQLite, міграції Alembic всередині пакета;
- конфігурація лише через environment variables / `.env` (12-factor);
- wheel і sdist, multi-stage Docker image з volume для бази, GitHub Actions CI.

## Requirements

Python 3.12+ (або Docker).

## Installation

```
python -m venv .venv
.venv\Scripts\activate                    # Linux/macOS: source .venv/bin/activate
python -m pip install -e ".[dev]"         # розробка
python -m pip install dist/employee_manager-1.0.0-py3-none-any.whl   # лише застосунок
```

## Configuration

| Змінна | За замовчуванням | Призначення |
|---|---|---|
| `DATABASE_URL` | `sqlite:///employees.db` | URL бази даних |
| `APP_ENV` (або `ENVIRONMENT`) | `development` | `development` / `test` / `production` |
| `LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `API_KEY` | — | секрет для admin-операцій (заголовок `X-API-Key`) |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | адреса сервера |

Приклад — у `.env.example` (скопіювати в `.env`, файл `.env` не потрапляє в Git і Docker
image). Некоректне значення (наприклад, `APP_ENV=staging`) зупиняє запуск з помилкою
валідації. У production таблиці створюються лише міграціями.

## Run

```
employee-manager migrate            # alembic upgrade head для DATABASE_URL
employee-manager serve              # http://127.0.0.1:8000/docs
employee-manager serve --migrate    # міграції + сервер (так запускається Docker image)
employee-manager version
```

## API

| Method | Path | Опис |
|---|---|---|
| GET | `/health` | стан сервісу, середовище, перевірка БД (200 / 503) |
| GET / POST | `/employees` | список з фільтрами (`department_id`, `search`, `min_salary`, ...) / прийняти працівника |
| GET / PATCH | `/employees/{id}` | працівник / зміна посади, зарплати, відділу |
| DELETE | `/employees/{id}` | звільнити (admin, `X-API-Key`) |
| GET / POST | `/departments` | відділи |
| GET | `/departments/{id}/employees` | працівники відділу |
| GET | `/departments/{id}/statistics` | кількість, фонд, середня, min/max зарплата (кешується) |
| POST | `/departments/{id}/raise` | масове підвищення зарплат однією транзакцією (admin) |
| POST | `/departments/statistics` | статистика кількох відділів паралельно |
| GET | `/reports/payroll-forecast` | прогноз фонду оплати праці з індексацією (NumPy) |
| GET | `/stats` | підсумок по підприємству |

## Docker

```
docker build -t employee-manager:1.0.0 .
docker run -d --name employee-api -p 8000:8000 -e API_KEY=change-me \
    -v employee_data:/app/data employee-manager:1.0.0
docker compose up --build           # те саме через docker-compose.yml
```

База зберігається у volume `employee_data` (`/app/data/employees.db`) і переживає
перезапуск і видалення контейнера. Image запускається від non-root користувача і має
HEALTHCHECK на `/health`.

## Demo scenario (варіант 6)

```
curl -X POST localhost:8000/departments -H "Content-Type: application/json" \
     -d '{"code": "IT", "name": "Інформаційні технології"}'
curl -X POST localhost:8000/employees -H "Content-Type: application/json" \
     -d '{"personnel_number": "E0001", "full_name": "Олена Коваль", "position": "Тімлід",
          "salary": "95000", "department_id": 1}'
curl -X POST localhost:8000/employees -H "Content-Type: application/json" \
     -d '{"personnel_number": "E0002", "full_name": "Іван Петренко",
          "position": "Python-розробник", "salary": "72000", "department_id": 1}'
curl "localhost:8000/employees?department_id=1&sort_by_salary=true"   # пошук за відділом
curl localhost:8000/departments/1/statistics     # середня і максимальна зарплата, фонд
curl -X PATCH localhost:8000/employees/2 -H "Content-Type: application/json" \
     -d '{"salary": "76000"}'                     # статистика відділу оновлюється
curl -X POST localhost:8000/departments/1/raise -H "X-API-Key: change-me" \
     -H "Content-Type: application/json" -d '{"percent": "5"}'
curl "localhost:8000/reports/payroll-forecast?months=12"
```

## Development

```
ruff check .
ruff format --check .
mypy src
pytest --cov
python -m build                     # dist/*.whl і dist/*.tar.gz
python scripts/ci_local.py --docker # ті самі кроки, що в GitHub Actions
```

## Author

Дораж Михайло, ФеП-31. Ліцензія MIT.
