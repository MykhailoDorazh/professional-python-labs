"""Department statistics cache: unit tests and invalidation through the API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from employee_manager.api import create_app
from employee_manager.caching import StatisticsCache
from employee_manager.config import Settings

ADMIN = {"X-API-Key": "test-admin-key"}


def test_hit_miss_and_ttl() -> None:
    now = [0.0]
    cache = StatisticsCache(ttl=10, clock=lambda: now[0])
    calls: list[int] = []

    def compute() -> dict[str, object]:
        calls.append(1)
        return {"payroll": len(calls)}

    assert cache.get(1, compute) == {"payroll": 1}
    assert cache.get(1, compute) == {"payroll": 1}  # hit
    now[0] = 11
    assert cache.get(1, compute) == {"payroll": 2}  # expired -> recomputed
    assert (cache.stats.hits, cache.stats.misses) == (1, 2)


def test_invalidate_only_given_departments() -> None:
    cache = StatisticsCache()
    cache.get(1, lambda: {"v": 1})
    cache.get(2, lambda: {"v": 2})
    cache.invalidate(1, None, 99)
    assert len(cache) == 1 and cache.stats.invalidations == 1
    cache.clear()
    assert len(cache) == 0


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'cache.db'}", app_env="test", api_key="test-admin-key"
    )
    with TestClient(create_app(settings)) as test_client:
        test_client.post("/departments", json={"code": "IT", "name": "Інформаційні технології"})
        test_client.post("/departments", json={"code": "HR", "name": "Персонал"})
        test_client.post(
            "/employees",
            json={
                "personnel_number": "E0001",
                "full_name": "Олена Коваль",
                "position": "Тімлід",
                "salary": "90000",
                "department_id": 1,
            },
        )
        yield test_client


def payroll(client: TestClient, department_id: int) -> str:
    value: str = client.get(f"/departments/{department_id}/statistics").json()["payroll"]
    return value


def test_repeated_statistics_are_served_from_cache(client: TestClient) -> None:
    payroll(client, 1)
    payroll(client, 1)
    assert client.get("/cache").json() == {"entries": 1, "hits": 1, "misses": 1, "invalidations": 0}


def test_salary_change_invalidates_department(client: TestClient) -> None:
    assert payroll(client, 1) == "90000.00"
    client.patch("/employees/1", json={"salary": "95000"})
    assert payroll(client, 1) == "95000.00"  # not the stale 90000.00
    assert client.get("/cache").json()["invalidations"] == 1


def test_transfer_invalidates_both_departments(client: TestClient) -> None:
    assert (payroll(client, 1), payroll(client, 2)) == ("90000.00", "0.00")
    client.patch("/employees/1", json={"department_id": 2})
    assert (payroll(client, 1), payroll(client, 2)) == ("0.00", "90000.00")
    assert client.get("/cache").json()["invalidations"] == 2


def test_hire_fire_and_mass_raise_invalidate(client: TestClient) -> None:
    payroll(client, 2)
    client.post(
        "/employees",
        json={
            "personnel_number": "E0002",
            "full_name": "Марія Бондар",
            "position": "HR-менеджер",
            "salary": "40000",
            "department_id": 2,
        },
    )
    assert payroll(client, 2) == "40000.00"
    client.post("/departments/2/raise", json={"percent": "10"}, headers=ADMIN)
    assert payroll(client, 2) == "44000.00"
    client.delete("/employees/2", headers=ADMIN)
    assert payroll(client, 2) == "0.00"


def test_failed_update_keeps_cached_value(client: TestClient) -> None:
    payroll(client, 1)
    assert client.patch("/employees/1", json={"salary": "-1"}).status_code == 422
    assert client.get("/cache").json()["invalidations"] == 0
    assert payroll(client, 1) == "90000.00"
