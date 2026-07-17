"""Tests for the document upload, list, retrieve, and delete endpoints."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status

DOCUMENTS_URL = "/api/v1/documents/"


def _doc_url(doc_id):
    return f"{DOCUMENTS_URL}{doc_id}/"


@pytest.mark.django_db
def test_upload_valid_txt_returns_201(api_client, monkeypatch):
    """Uploading a valid .txt file creates a Document and queues an indexing task."""
    monkeypatch.setattr(
        "apps.rag.views.process_document_task.delay",
        lambda doc_id: None,
    )
    upload = SimpleUploadedFile("hello.txt", b"Hello world", content_type="text/plain")
    response = api_client.post(DOCUMENTS_URL, {"file": upload}, format="multipart")
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["title"] == "hello.txt"
    assert data["file_type"] == "txt"
    assert data["status"] == "PENDING"


@pytest.mark.django_db
def test_upload_invalid_extension_returns_400(api_client):
    """Uploading an unsupported file type returns 400."""
    upload = SimpleUploadedFile("script.exe", b"binary", content_type="application/octet-stream")
    response = api_client.post(DOCUMENTS_URL, {"file": upload}, format="multipart")
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_upload_no_file_returns_400(api_client):
    """Posting without a file returns 400."""
    response = api_client.post(DOCUMENTS_URL, {}, format="multipart")
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_list_documents_returns_200(api_client, sample_document):
    """List endpoint returns 200 and includes the seeded document."""
    response = api_client.get(DOCUMENTS_URL)
    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    results = body["results"] if "results" in body else body
    ids = [d["id"] for d in results]
    assert str(sample_document.id) in ids


@pytest.mark.django_db
def test_retrieve_document_returns_200(api_client, sample_document):
    """Detail endpoint returns 200 with correct data for an existing document."""
    response = api_client.get(_doc_url(sample_document.id))
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["id"] == str(sample_document.id)


@pytest.mark.django_db
def test_delete_document_returns_204(api_client, sample_document, monkeypatch):
    """Delete endpoint returns 204 and removes the document from the DB."""
    from apps.rag.services.vector_store import VectorStoreService

    monkeypatch.setattr(VectorStoreService, "get_instance", lambda: _FakeVectorStore())

    response = api_client.delete(_doc_url(sample_document.id))
    assert response.status_code == status.HTTP_204_NO_CONTENT

    from apps.rag.models import Document

    assert not Document.objects.filter(id=sample_document.id).exists()


class _FakeVectorStore:
    """Minimal stand-in for VectorStoreService used in delete test."""

    def initialize(self):
        pass

    def delete_document(self, doc_id: str):
        pass
