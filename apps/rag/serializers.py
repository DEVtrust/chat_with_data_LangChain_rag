import os
from typing import Any

from django.conf import settings
from rest_framework import serializers

from apps.rag.models import ChatMessage, ChatSession, Document

ALLOWED_EXTENSIONS: list[str] = ["pdf", "txt", "docx"]


class DocumentSerializer(serializers.ModelSerializer):
    chunk_count = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            "id",
            "title",
            "file",
            "file_type",
            "status",
            "error_message",
            "chunk_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_chunk_count(self, obj: Document) -> int:
        # _chunk_count is injected by the viewset queryset via annotate() to avoid N+1.
        return getattr(obj, "_chunk_count", obj.chunks.count())


class DocumentUploadSerializer(serializers.ModelSerializer):
    """Infers file_type from the filename and falls back to filename as title."""

    file = serializers.FileField()
    title = serializers.CharField(required=False, max_length=512)

    class Meta:
        model = Document
        fields = ["title", "file"]

    def validate_file(self, value: Any) -> Any:
        ext = os.path.splitext(value.name)[1].lstrip(".").lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Unsupported file type '.{ext}'. "
                f"Allowed: {', '.join(ALLOWED_EXTENSIONS)}."
            )
        if value.size > settings.MAX_UPLOAD_SIZE:
            max_mb = settings.MAX_UPLOAD_SIZE // (1024 * 1024)
            raise serializers.ValidationError(f"File too large. Maximum size is {max_mb}MB.")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        file = attrs.get("file")
        if file:
            attrs["file_type"] = os.path.splitext(file.name)[1].lstrip(".").lower()
            if not attrs.get("title"):
                attrs["title"] = file.name
        return attrs


class ChatSessionSerializer(serializers.ModelSerializer):
    message_count = serializers.SerializerMethodField()

    class Meta:
        model = ChatSession
        fields = ["id", "title", "message_count", "created_at", "updated_at"]
        read_only_fields = ["id", "message_count", "created_at", "updated_at"]

    def get_message_count(self, obj: ChatSession) -> int:
        return getattr(obj, "_message_count", obj.messages.count())


class ChatMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChatMessage
        fields = ["id", "session", "role", "content", "sources", "created_at"]
        read_only_fields = fields


class ChatQuerySerializer(serializers.Serializer):
    question = serializers.CharField(min_length=1, max_length=4096)
    document_ids = serializers.ListField(
        child=serializers.UUIDField(),
        required=False,
        default=list,
    )

    def validate_question(self, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise serializers.ValidationError("Question must not be blank.")
        return stripped
