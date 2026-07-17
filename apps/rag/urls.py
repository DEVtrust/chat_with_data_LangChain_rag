from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.rag.views import ChatMessageViewSet, ChatSessionViewSet, DocumentViewSet

app_name = "rag"

router = DefaultRouter()
router.register(r"documents", DocumentViewSet, basename="document")
router.register(r"chat/sessions", ChatSessionViewSet, basename="chat-session")

# Manually register nested message routes since DefaultRouter doesn't support
# nested resources natively without a third-party package.
message_list = ChatMessageViewSet.as_view({"get": "list", "post": "create"})

urlpatterns = [
    path("", include(router.urls)),
    path(
        "chat/sessions/<str:session_pk>/messages/",
        message_list,
        name="chat-message-list",
    ),
]
