import logging
from typing import Any
from uuid import UUID

from langchain_core.vectorstores import VectorStoreRetriever

from apps.rag.services.vector_store import VectorStoreService

logger = logging.getLogger(__name__)


class RetrieverService:
    """Builds LangChain retrievers scoped to a session's document selection."""

    def __init__(self) -> None:
        self._vs = VectorStoreService.get_instance()
        self._vs.initialize()

    def get_retriever_for_session(
        self,
        session_id: str,
        document_ids: list[str] | None = None,
    ) -> VectorStoreRetriever:
        """Return a retriever for the session, optionally filtered to specific documents.

        When document_ids is provided the retriever only searches those documents.
        When omitted, the entire collection is searched.
        """
        metadata_filter: dict[str, Any] | None = None

        if document_ids:
            str_ids = [str(uid) if isinstance(uid, UUID) else uid for uid in document_ids]

            if len(str_ids) == 1:
                metadata_filter = {"doc_id": str_ids[0]}
            else:
                metadata_filter = {"doc_id": {"$in": str_ids}}

            logger.debug(
                "Session %s: retriever scoped to documents %s.", session_id, str_ids
            )

        return self._vs.get_retriever(metadata_filter=metadata_filter)
