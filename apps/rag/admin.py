from django.contrib import admin

from apps.rag.models import ChatMessage, ChatSession, Document, DocumentChunk


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "file_type", "status", "created_at")
    list_filter = ("status", "file_type")
    search_fields = ("title", "user__username")
    readonly_fields = ("id", "created_at", "updated_at", "error_message")
    ordering = ("-created_at",)


@admin.register(DocumentChunk)
class DocumentChunkAdmin(admin.ModelAdmin):
    list_display = ("id", "document", "chunk_index")
    list_filter = ("document",)
    search_fields = ("content",)
    readonly_fields = ("id",)
    raw_id_fields = ("document",)


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "id", "created_at")
    search_fields = ("title", "user__username")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-created_at",)


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "session", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("content",)
    readonly_fields = ("id", "created_at")
    raw_id_fields = ("session",)
    ordering = ("session", "created_at")
