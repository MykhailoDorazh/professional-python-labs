"""Configuration from environment variables, secrets, health, admin endpoints, CLI."""

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from employee_manager.api import create_app
from employee_manager.config import Settings, get_settings
from employee_manager.forecast import project_earnings, project_payroll
from employee_manager.main import main

ENV_NAMES = ("APP_ENV", "ENVIRONMENT", "DATABASE_URL", "LOG_LEVEL", "API_KEY", "PORT", "APP_NAME")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """No real .env and no inherited variables: every test sets what it needs."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_default_settings() -> None:
    settings = Settings()
    assert settings.app_env == "development"
    assert settings.database_url == "sqlite:///employees.db"
    assert settings.log_level == "INFO"
    assert settings.api_key is None
    assert not settings.is_production


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "sqlite:////app/data/employees.db")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("PORT", "9000")
    settings = get_settings()
    assert (settings.app_env, settings.database_url, settings.log_level, settings.port) == (
        "production",
        "sqlite:////app/data/employees.db",
        "DEBUG",
        9000,
    )
    assert settings.is_production


def test_environment_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    """ENVIRONMENT is accepted as an alias of APP_ENV."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    assert Settings().app_env == "test"


def test_dotenv_file_is_read(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("APP_ENV=test\nLOG_LEVEL=WARNING\n", encoding="utf-8")
    settings = Settings()
    assert (settings.app_env, settings.log_level) == ("test", "WARNING")


@pytest.mark.parametrize(
    ("name", "value"), [("APP_ENV", "staging"), ("LOG_LEVEL", "LOUD"), ("PORT", "70000")]
)
def test_invalid_configuration_fails_fast(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_secret_is_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_KEY", "super-secret-value")
    settings = Settings()
    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "super-secret-value"
    assert "super-secret-value" not in repr(settings)
    assert "super-secret-value" not in str(settings.model_dump())


def make_client(tmp_path: Path, **overrides: object) -> TestClient:
    values: dict[str, object] = {
        "database_url": f"sqlite:///{tmp_path / 'cfg.db'}",
        "app_env": "test",
        **overrides,
    }
    return TestClient(create_app(Settings(**values)))  # type: ignore[arg-type]


def test_health_reports_environment_and_database(tmp_path: Path) -> None:
    with make_client(tmp_path, app_env="development") as client:
        body = client.get("/health").json()
    assert body == {
        "status": "ok",
        "version": "1.0.0",
        "environment": "development",
        "database": "ok",
    }


def test_health_is_503_when_database_is_down(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        client.app.state.engine.dispose()  # type: ignore[attr-defined]
        client.app.state.engine = None  # type: ignore[attr-defined]
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


@pytest.mark.parametrize(
    ("api_key", "header", "status"),
    [
        (None, None, 403),  # admin API disabled without API_KEY
        ("s3cret-test", None, 401),  # header missing
        ("s3cret-test", "wrong", 401),  # wrong key
        ("s3cret-test", "s3cret-test", 404),  # authorized -> employee 99 does not exist
    ],
)
def test_admin_endpoint_requires_api_key(
    tmp_path: Path, api_key: str | None, header: str | None, status: int
) -> None:
    headers = {"X-API-Key": header} if header else {}
    with make_client(tmp_path, api_key=api_key) as client:
        assert client.delete("/employees/99", headers=headers).status_code == status
        raise_status = client.post(
            "/departments/99/raise", json={"percent": "5"}, headers=headers
        ).status_code
        assert raise_status == status


def test_payroll_forecast(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        client.post("/departments", json={"code": "IT", "name": "Інформаційні технології"})
        client.post(
            "/employees",
            json={
                "personnel_number": "E0001",
                "full_name": "Олена Коваль",
                "position": "Тімлід",
                "salary": "12000",
                "department_id": 1,
            },
        )
        body = client.get(
            "/reports/payroll-forecast", params={"months": 2, "indexation_bp": 1200}
        ).json()
    assert body["employees"] == 1
    assert body["monthly_payroll_now"] == "12000.00"
    assert body["total_payroll"] == "24120.00"  # 12 000 + 12 120 (1 % a month)


def test_vectorized_forecast_equals_reference() -> None:
    salaries, rates = [0, 1, 6_667, 13_333, 5_000_000], [900, 900, 900, 900, 600]
    expected = [project_earnings(s, r, 120) for s, r in zip(salaries, rates, strict=True)]
    assert project_payroll(np.array(salaries), np.array(rates), 120).tolist() == expected


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    main(["version"])
    assert capsys.readouterr().out.strip() == "employee-manager 1.0.0"


def test_cli_migrate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    main(["migrate"])
    assert (tmp_path / "cli.db").exists()
