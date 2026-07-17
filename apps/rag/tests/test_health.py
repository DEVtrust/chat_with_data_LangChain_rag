"""Tests for the health check endpoint."""
import pytest
from rest_framework import status


@pytest.mark.django_db
def test_health_returns_200_unauthenticated(client):
    """Health check must be reachable without a JWT token."""
    response = client.get("/api/v1/health/")
    assert response.status_code == status.HTTP_200_OK
    data = response.json()
    assert data["status"] == "ok"
    assert data["db"]["status"] == "ok"


@pytest.mark.django_db
def test_health_returns_503_when_vector_store_fails(client, monkeypatch):
    """Health check reports degraded when ChromaDB is unreachable."""
    from apps.core.views import HealthCheckView

    monkeypatch.setattr(
        HealthCheckView,
        "_check_vector_store",
        staticmethod(lambda: ("error", "ChromaDB unavailable")),
    )
    response = client.get("/api/v1/health/")
    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    data = response.json()
    assert data["status"] == "degraded"
    assert data["vector_store"]["status"] == "error"
