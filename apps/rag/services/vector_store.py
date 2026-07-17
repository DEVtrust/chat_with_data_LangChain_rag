import logging
import threading
from typing import Any

from django.conf import settings
from langchain_chroma import Chroma
from langchain_core.documents import Document as LangChainDocument
from langchain_core.vectorstores import VectorStoreRetriever
from langchain_openai import OpenAIEmbeddings

from apps.core.exceptions import VectorStoreError

logger = logging.getLogger(__name__)

_COLLECTION_NAME = "rag_documents"


class VectorStoreService:
    """Thread-safe singleton wrapping the ChromaDB collection.

    Call initialize() once before use. The singleton is safe to share across
    threads; the double-checked locking in get_instance() ensures only one
    Chroma client is created even under concurrent startup.
    """

    _instance: "VectorStoreService | None" = None
    _lock: threading.Lock = threading.Lock()

    def __init__(self) -> None:
        self._chroma: Chroma | None = None
        self._initialised: bool = False

    @classmethod
    def get_instance(cls) -> "VectorStoreService":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    @property
    def _store(self) -> Chroma:
        """Return the initialised Chroma client or raise a clear error."""
        if self._chroma is None:
            raise VectorStoreError(
                "VectorStoreService is not initialised. Call initialize() first."
            )
        return self._chroma

    def initialize(self) -> None:
        """Connect to (or create) the persistent ChromaDB collection. Idempotent."""
        if self._initialised:
            return

        try:
            embeddings = OpenAIEmbeddings(
                openai_api_key=settings.OPENAI_API_KEY,
                model="text-embedding-3-small",
            )
            self._chroma = Chroma(
                collection_name=_COLLECTION_NAME,
                embedding_function=embeddings,
                persist_directory=settings.CHROMA_PERSIST_DIR,
            )
            self._initialised = True
            logger.info("ChromaDB initialised at '%s'.", settings.CHROMA_PERSIST_DIR)
        except Exception as exc:
            raise VectorStoreError(f"Could not initialise vector store: {exc}") from exc

    def add_documents(self, doc_id: str, chunks: list[LangChainDocument]) -> None:
        """Embed and upsert chunks using deterministic IDs ({doc_id}_chunk_{n}).

        Deterministic IDs mean re-indexing the same document is safe — existing
        vectors are overwritten rather than duplicated.
        """
        self._ensure_initialised()

        if not chunks:
            logger.warning("add_documents called with empty chunk list for doc %s.", doc_id)
            return

        ids = [
            f"{doc_id}_chunk_{chunk.metadata.get('chunk_index', idx)}"
            for idx, chunk in enumerate(chunks)
        ]
        for chunk in chunks:
            chunk.metadata.setdefault("doc_id", doc_id)

        try:
            self._store.add_documents(documents=chunks, ids=ids)
            logger.info("Added %d chunk(s) for document %s.", len(chunks), doc_id)
        except Exception as exc:
            raise VectorStoreError(f"Could not add chunks to vector store: {exc}") from exc

    def delete_document(self, doc_id: str) -> None:
        self._ensure_initialised()

        try:
            results = self._store.get(where={"doc_id": doc_id})
            ids_to_delete: list[str] = results.get("ids", [])

            if ids_to_delete:
                self._store.delete(ids=ids_to_delete)
                logger.info("Deleted %d vector(s) for document %s.", len(ids_to_delete), doc_id)
            else:
                logger.info("No vectors found for document %s.", doc_id)
        except Exception as exc:
            raise VectorStoreError(f"Could not delete document vectors: {exc}") from exc

    def similarity_search(
        self,
        query: str,
        k: int = 4,
        metadata_filter: dict[str, Any] | None = None,
    ) -> list[LangChainDocument]:
        self._ensure_initialised()

        try:
            return self._store.similarity_search(query=query, k=k, filter=metadata_filter)
        except Exception as exc:
            raise VectorStoreError(f"Similarity search failed: {exc}") from exc

    def get_retriever(
        self, metadata_filter: dict[str, Any] | None = None
    ) -> VectorStoreRetriever:
        self._ensure_initialised()

        search_kwargs: dict[str, Any] = {"k": settings.RETRIEVER_K}
        if metadata_filter:
            search_kwargs["filter"] = metadata_filter

        return self._store.as_retriever(search_kwargs=search_kwargs)

    def _ensure_initialised(self) -> None:
        if not self._initialised or self._chroma is None:
            raise VectorStoreError(
                "VectorStoreService is not initialised. Call initialize() first."
            )
