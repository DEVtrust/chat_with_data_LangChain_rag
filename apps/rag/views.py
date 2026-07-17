import logging
from typing import Any

from django.db import transaction
from django.db.models import Count
from rest_framework import mixins, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.core.exceptions import (
    ChatSessionNotFoundError,
    DocumentNotFoundError,
    RAGChainError,
    VectorStoreError,
)
from apps.rag.models import ChatMessage, ChatSession, Document, DocumentStatus, MessageRole
from apps.rag.serializers import (
    ChatMessageSerializer,
    ChatQuerySerializer,
    ChatSessionSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
)
from apps.rag.services.rag_chain import RAGChain
from apps.rag.services.retriever import RetrieverService
from apps.rag.services.vector_store import VectorStoreService
from apps.rag.tasks import process_document_task

logger = logging.getLogger(__name__)

_rag_chain = RAGChain()


class DocumentViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """CRUD for uploaded documents. Create triggers async indexing via Celery."""

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_serializer_class(self):
        if self.action == "create":
            return DocumentUploadSerializer
        return DocumentSerializer

    def get_queryset(self):
        return (
            Document.objects.filter(user=self.request.user)
            .annotate(_chunk_count=Count("chunks"))
            .order_by("-created_at")
        )

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = DocumentUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"error": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                document = serializer.save(user=request.user)
        except Exception as exc:
            logger.exception("Failed to save document: %s", exc)
            return Response(
                {"error": f"Could not save document: {exc}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        try:
            process_document_task.delay(str(document.id))
            logger.info("Document %s uploaded, indexing task queued.", document.id)
        except Exception as exc:
            # Redis unavailable — document is saved, will index when worker is up
            logger.warning("Could not queue indexing task for %s: %s", document.id, exc)

        return Response(
            DocumentSerializer(document, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        try:
            document = self.get_object()
        except Document.DoesNotExist:
            raise DocumentNotFoundError()
        return Response(DocumentSerializer(document, context={"request": request}).data)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        try:
            document = self.get_object()
        except Document.DoesNotExist:
            raise DocumentNotFoundError()

        doc_id = str(document.id)

        try:
            with transaction.atomic():
                document.delete()
        except Exception as exc:
            logger.exception("Failed to delete document %s: %s", doc_id, exc)
            return Response(
                {"error": f"Could not delete document: {exc}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Vector cleanup is best-effort: DB is source of truth
        try:
            vs = VectorStoreService.get_instance()
            vs.initialize()
            vs.delete_document(doc_id)
        except VectorStoreError as exc:
            logger.error("Vector cleanup failed for %s after DB delete: %s", doc_id, exc)

        return Response(status=status.HTTP_204_NO_CONTENT)


class ChatSessionViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """List and create chat sessions scoped to the authenticated user."""

    serializer_class = ChatSessionSerializer

    def get_queryset(self):
        return (
            ChatSession.objects.filter(user=self.request.user)
            .annotate(_message_count=Count("messages"))
            .order_by("-created_at")
        )

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = ChatSessionSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"error": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        try:
            session = serializer.save(user=request.user)
        except Exception as exc:
            logger.exception("Failed to create chat session: %s", exc)
            return Response(
                {"error": f"Could not create session: {exc}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        logger.info("Created chat session %s.", session.id)
        return Response(ChatSessionSerializer(session).data, status=status.HTTP_201_CREATED)


class ChatMessageViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """List messages and send new questions to the RAG chain."""

    serializer_class = ChatMessageSerializer

    def _get_session(self, session_pk: str) -> ChatSession:
        try:
            return ChatSession.objects.get(pk=session_pk, user=self.request.user)
        except ChatSession.DoesNotExist:
            raise ChatSessionNotFoundError(f"Chat session '{session_pk}' not found.")

    def get_queryset(self):
        return ChatMessage.objects.filter(
            session_id=self.kwargs.get("session_pk")
        ).order_by("created_at")

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        self._get_session(self.kwargs.get("session_pk"))
        serializer = ChatMessageSerializer(self.get_queryset(), many=True)
        return Response(serializer.data)

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Send a question through the RAG pipeline and return the answer.

        Both the user message and assistant answer are persisted together in
        a single transaction only after the chain succeeds — no orphaned messages.
        """
        session_pk = self.kwargs.get("session_pk")

        query_serializer = ChatQuerySerializer(data=request.data)
        if not query_serializer.is_valid():
            return Response(
                {"error": query_serializer.errors}, status=status.HTTP_400_BAD_REQUEST
            )

        question: str = query_serializer.validated_data["question"]
        document_ids: list = [
            str(uid) for uid in query_serializer.validated_data.get("document_ids", [])
        ]
        session = self._get_session(session_pk)

        if document_ids:
            indexed_count = Document.objects.filter(
                id__in=document_ids, status=DocumentStatus.INDEXED, user=request.user
            ).count()
            if indexed_count != len(document_ids):
                return Response(
                    {"error": "One or more document_ids do not exist or are not yet indexed."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        try:
            retriever = RetrieverService().get_retriever_for_session(
                session_id=str(session.id),
                document_ids=document_ids or None,
            )
        except VectorStoreError as exc:
            logger.error("Could not build retriever for session %s: %s", session.id, exc)
            return Response(
                {"error": f"Vector store unavailable: {exc}"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        try:
            result = _rag_chain.chat(
                session_id=str(session.id),
                question=question,
                retriever=retriever,
            )
        except RAGChainError as exc:
            logger.error("RAG chain failed for session %s: %s", session.id, exc)
            return Response({"error": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        # Persist both messages together — only reached on success
        with transaction.atomic():
            user_message = ChatMessage.objects.create(
                session=session,
                role=MessageRole.USER,
                content=question,
                sources=[],
            )
            assistant_message = ChatMessage.objects.create(
                session=session,
                role=MessageRole.ASSISTANT,
                content=result["answer"],
                sources=result["sources"],
            )

        logger.info("Answer generated for session %s (%d chars).", session.id, len(result["answer"]))

        return Response(
            {
                "user_message": ChatMessageSerializer(user_message).data,
                "assistant_message": ChatMessageSerializer(assistant_message).data,
            },
            status=status.HTTP_201_CREATED,
        )
