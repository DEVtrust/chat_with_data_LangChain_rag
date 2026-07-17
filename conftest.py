"""Shared pytest fixtures for the django_rag test suite."""
import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.rag.models import ChatSession, Document, DocumentStatus


@pytest.fixture
def test_user() -> User:
    """Return a plain test user shared across fixtures in the same test."""
    return User.objects.create_user(username="testuser", password="testpass123")


@pytest.fixture
def api_client(test_user: User) -> APIClient:
    """Return a DRF APIClient force-authenticated as test_user."""
    client = APIClient()
    client.force_authenticate(user=test_user)
    return client


@pytest.fixture
def sample_document(test_user: User) -> Document:
    """Return an INDEXED Document owned by test_user, backed by a real temp file."""
    upload = SimpleUploadedFile(
        "sample.txt", b"Sample document content for testing.", content_type="text/plain"
    )
    return Document.objects.create(
        user=test_user,
        title="Sample Document",
        file=upload,
        file_type="txt",
        status=DocumentStatus.INDEXED,
    )


@pytest.fixture
def chat_session(test_user: User) -> ChatSession:
    """Return a bare ChatSession owned by test_user with no messages."""
    return ChatSession.objects.create(user=test_user, title="Test Session")
