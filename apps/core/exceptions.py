import logging
from typing import Any

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class RAGBaseException(Exception):
    """Base class for all domain exceptions. Carries an HTTP status code."""

    default_message: str = "An unexpected error occurred."
    default_status: int = status.HTTP_500_INTERNAL_SERVER_ERROR

    def __init__(self, message: str | None = None, status_code: int | None = None) -> None:
        self.message: str = message or self.default_message
        self.status_code: int = status_code or self.default_status
        super().__init__(self.message)


class DocumentNotFoundError(RAGBaseException):
    default_message = "Document not found."
    default_status = status.HTTP_404_NOT_FOUND


class DocumentProcessingError(RAGBaseException):
    default_message = "Failed to process document."
    default_status = status.HTTP_422_UNPROCESSABLE_ENTITY


class UnsupportedFileTypeError(RAGBaseException):
    default_message = "Unsupported file type."
    default_status = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE


class VectorStoreError(RAGBaseException):
    default_message = "Vector store operation failed."
    default_status = status.HTTP_503_SERVICE_UNAVAILABLE


class ChatSessionNotFoundError(RAGBaseException):
    default_message = "Chat session not found."
    default_status = status.HTTP_404_NOT_FOUND


class RAGChainError(RAGBaseException):
    default_message = "Failed to generate an answer."
    default_status = status.HTTP_503_SERVICE_UNAVAILABLE


def custom_exception_handler(exc: Exception, context: Any) -> Response | None:
    """Normalise all errors into a consistent ``{"error": "..."}`` JSON shape.

    Registered as DRF's EXCEPTION_HANDLER in settings. Delegates to DRF first
    so built-in API exceptions (ValidationError, NotFound, etc.) are handled
    correctly, then maps our domain exceptions on top.
    """
    response = drf_exception_handler(exc, context)

    if response is not None:
        detail = response.data
        if isinstance(detail, dict) and "detail" in detail:
            error_message = str(detail["detail"])
        elif isinstance(detail, list):
            error_message = "; ".join(str(item) for item in detail)
        else:
            error_message = str(detail)

        response.data = {"error": error_message}
        return response

    if isinstance(exc, RAGBaseException):
        logger.error("Domain exception [%s]: %s", exc.status_code, exc.message)
        return Response({"error": exc.message}, status=exc.status_code)

    logger.exception("Unhandled exception: %s", exc)
    return Response(
        {"error": "An internal server error occurred. Please try again later."},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
