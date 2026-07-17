import logging
import os
from typing import Any

from django.conf import settings
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import Docx2txtLoader, PyPDFLoader, TextLoader
from langchain_core.documents import Document as LangChainDocument

from apps.core.exceptions import DocumentProcessingError, UnsupportedFileTypeError

logger = logging.getLogger(__name__)

LOADER_MAP = {
    "pdf": PyPDFLoader,
    "txt": TextLoader,
    "docx": Docx2txtLoader,
}


class DocumentProcessor:
    """Runs the full ingestion pipeline: load → split → embed → store."""

    def __init__(self) -> None:
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=settings.CHUNK_SIZE,
            chunk_overlap=settings.CHUNK_OVERLAP,
            length_function=len,
            add_start_index=True,
        )

    def load_document(self, file_path: str, file_type: str) -> list[LangChainDocument]:
        """Load a file from disk using the appropriate LangChain loader."""
        loader_class = LOADER_MAP.get(file_type.lower())
        if loader_class is None:
            raise UnsupportedFileTypeError(
                f"No loader for '{file_type}'. Supported: {', '.join(LOADER_MAP)}."
            )

        try:
            documents = loader_class(file_path).load()
            logger.info("Loaded %d section(s) from %s.", len(documents), file_path)
            return documents
        except Exception as exc:
            raise DocumentProcessingError(
                f"Could not load '{os.path.basename(file_path)}': {exc}"
            ) from exc

    def split_documents(self, documents: list[LangChainDocument]) -> list[LangChainDocument]:
        """Split documents into overlapping chunks using the configured splitter."""
        try:
            chunks = self._splitter.split_documents(documents)
            logger.info("Produced %d chunk(s) from %d section(s).", len(chunks), len(documents))
            return chunks
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to split document: {exc}") from exc

    def process_document(self, document_model_instance: Any) -> None:  # type: ignore[valid-type]
        """Run the full pipeline for a Document model instance.

        Steps: mark processing → load → split → save chunks to DB
        → embed and store in ChromaDB → mark indexed.

        Marks the document as FAILED and re-raises on any error.
        """
        from apps.rag.models import DocumentChunk
        from apps.rag.services.vector_store import VectorStoreService

        doc = document_model_instance
        logger.info("Starting pipeline for document %s.", doc.id)
        doc.mark_processing()

        try:
            lc_docs = self.load_document(doc.file.path, doc.file_type)
            chunks = self.split_documents(lc_docs)

            if not chunks:
                raise DocumentProcessingError(
                    "Document produced zero chunks — verify it contains readable text."
                )

            db_chunks = []
            for idx, chunk in enumerate(chunks):
                metadata = {
                    **chunk.metadata,
                    "doc_id": str(doc.id),
                    "chunk_index": idx,
                    "document_title": doc.title,
                }
                db_chunks.append(
                    DocumentChunk(
                        document=doc,
                        content=chunk.page_content,
                        chunk_index=idx,
                        metadata=metadata,
                    )
                )
                chunk.metadata = metadata

            DocumentChunk.objects.bulk_create(db_chunks)
            logger.info("Saved %d chunks for document %s.", len(db_chunks), doc.id)

            vs = VectorStoreService.get_instance()
            vs.initialize()
            vs.add_documents(doc_id=str(doc.id), chunks=chunks)

            doc.mark_indexed()
            logger.info("Document %s indexed successfully.", doc.id)

        except Exception as exc:
            logger.exception("Pipeline failed for document %s: %s", doc.id, exc)
            doc.mark_failed(str(exc))
            raise DocumentProcessingError(
                f"Pipeline failed for '{doc.title}': {exc}"
            ) from exc
