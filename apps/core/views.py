import logging
from typing import Any

from django.db import OperationalError, connection
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthCheckView(APIView):
    """GET /api/v1/health/ — liveness and readiness probe. No auth required.

    Returns 200 when the database and vector store are both reachable, 503
    when either dependency is degraded.
    """

    permission_classes = [AllowAny]

    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        db_status, db_detail = self._check_database()
        vector_status, vector_detail = self._check_vector_store()

        healthy = db_status == "ok" and vector_status == "ok"
        payload = {
            "status": "ok" if healthy else "degraded",
            "db": {"status": db_status, "detail": db_detail},
            "vector_store": {"status": vector_status, "detail": vector_detail},
        }

        return Response(
            payload,
            status=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    @staticmethod
    def _check_database() -> tuple[str, str]:
        try:
            connection.ensure_connection()
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            return "ok", "Database connection is healthy."
        except OperationalError as exc:
            logger.warning("Health check — database error: %s", exc)
            return "error", str(exc)

    @staticmethod
    def _check_vector_store() -> tuple[str, str]:
        try:
            from apps.rag.services.vector_store import VectorStoreService

            service = VectorStoreService.get_instance()
            service.initialize()
            return "ok", "ChromaDB is healthy."
        except Exception as exc:
            logger.warning("Health check — vector store error: %s", exc)
            return "error", str(exc)
