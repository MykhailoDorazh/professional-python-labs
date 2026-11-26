# Changelog

Формат: [Keep a Changelog](https://keepachangelog.com/), версії — [SemVer](https://semver.org/).

## [1.0.0] — 2026-11-20

### Added
- конфігурація через environment variables і `.env` (`config.py`, pydantic-settings):
  `DATABASE_URL`, `APP_ENV` (або `ENVIRONMENT`), `LOG_LEVEL`, `API_KEY`, `HOST`, `PORT`;
- `API_KEY` (secret) для admin-операцій (звільнення працівника, масове підвищення
  зарплат), заголовок `X-API-Key`;
- `/health` з перевіркою БД і назвою середовища, налаштовуване логування;
- `/reports/payroll-forecast` — прогноз фонду оплати праці (NumPy-реалізація з ЛР №9);
- CLI `employee-manager serve|migrate|version`, міграції всередині пакета;
- multi-stage Dockerfile, non-root user, volume `/app/data`, HEALTHCHECK,
  docker-compose, `.dockerignore`;
- GitHub Actions: ruff lint, ruff format, mypy, tests + coverage, build, docker build і
  smoke test;
- README з демонстраційним сценарієм, LICENSE, `.env.example`.

### Changed
- URL бази більше не читається при імпорті модуля, а передається через `Settings`;
- у production схема створюється лише міграціями Alembic.

### Removed
- навчальні модулі ЛР №7–9: DB-API демо, бенчмарки, експерименти, profiling.

## [0.9.0] — ЛР №9
- профілювання, NumPy, ThreadPool/ProcessPool, кешування статистики відділів.

## [0.8.0] — ЛР №8
- REST API на FastAPI, асинхронний HTTP-клієнт.

## [0.7.0] — ЛР №7
- SQLite, SQLAlchemy, repositories, транзакції, Alembic.
