import pytest


@pytest.mark.django_db
def test_health_endpoint(client):
    response = client.get("/health/")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "pms-inventory-operations-hub"
    assert response.json()["version"] == "0.3.0"
    assert response.json()["checks"]["database"] == "ok"
    assert response.headers["X-Request-ID"]


@pytest.mark.django_db
def test_invalid_request_id_is_replaced(client):
    response = client.get("/health/", headers={"X-Request-ID": "invalid request id\n"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "invalid request id\n"


@pytest.mark.django_db
def test_valid_request_id_is_preserved(client):
    response = client.get("/health/", headers={"X-Request-ID": "return-test_123"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "return-test_123"
