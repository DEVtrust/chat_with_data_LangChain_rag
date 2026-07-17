"""Tests for the chat session and message endpoints."""
import uuid

import pytest
from rest_framework import status

SESSIONS_URL = "/api/v1/chat/sessions/"


def _messages_url(session_id):
    return f"{SESSIONS_URL}{session_id}/messages/"


@pytest.mark.django_db
def test_create_session_returns_201(api_client):
    """POST to sessions endpoint creates a new chat session."""
    response = api_client.post(SESSIONS_URL, {"title": "My Session"}, format="json")
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["title"] == "My Session"
    assert "id" in data


@pytest.mark.django_db
def test_list_sessions_includes_seeded_session(api_client, chat_session):
    """GET sessions returns the seeded session."""
    response = api_client.get(SESSIONS_URL)
    assert response.status_code == status.HTTP_200_OK
    body = response.json()
    results = body["results"] if "results" in body else body
    ids = [s["id"] for s in results]
    assert str(chat_session.id) in ids


@pytest.mark.django_db
def test_send_message_returns_user_and_assistant(api_client, chat_session, monkeypatch):
    """Posting a question returns both the user message and assistant answer."""
    from apps.rag.services import retriever as retriever_module
    from apps.rag import views as views_module

    monkeypatch.setattr(
        retriever_module.RetrieverService,
        "get_retriever_for_session",
        lambda self, **kwargs: object(),
    )
    monkeypatch.setattr(
        views_module._rag_chain,
        "chat",
        lambda session_id, question, retriever: {
            "answer": "The answer is 42.",
            "sources": [],
        },
    )

    response = api_client.post(
        _messages_url(chat_session.id),
        {"question": "What is the meaning of life?"},
        format="json",
    )
    assert response.status_code == status.HTTP_201_CREATED
    data = response.json()
    assert data["user_message"]["role"] == "USER"
    assert data["assistant_message"]["role"] == "ASSISTANT"
    assert data["assistant_message"]["content"] == "The answer is 42."


@pytest.mark.django_db
def test_send_message_bad_session_returns_404(api_client):
    """Posting to a non-existent session UUID returns 404."""
    fake_id = uuid.uuid4()
    response = api_client.post(
        _messages_url(fake_id),
        {"question": "Hello?"},
        format="json",
    )
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.django_db
def test_send_blank_question_returns_400(api_client, chat_session):
    """Posting a blank question returns 400 validation error."""
    response = api_client.post(
        _messages_url(chat_session.id),
        {"question": "   "},
        format="json",
    )
    assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
def test_list_messages_returns_200(api_client, chat_session):
    """GET messages returns 200 for a valid session (even when empty)."""
    response = api_client.get(_messages_url(chat_session.id))
    assert response.status_code == status.HTTP_200_OK
    assert isinstance(response.json(), list)
