import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    name="rag.process_document",
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def process_document_task(self, document_id: str) -> dict:
    """Process an uploaded document through the RAG pipeline asynchronously.

    Retries up to three times on DocumentProcessingError. Non-retryable
    errors mark the document FAILED and return without re-raising.
    """
    from apps.core.exceptions import DocumentProcessingError
    from apps.rag.models import Document
    from apps.rag.services.document_processor import DocumentProcessor

    logger.info("Task process_document_task started for document_id=%s.", document_id)

    try:
        document = Document.objects.get(id=document_id)
    except Document.DoesNotExist:
        logger.error(
            "Task process_document_task: document %s not found in database.",
            document_id,
        )
        return {"document_id": document_id, "status": "not_found"}

    try:
        processor = DocumentProcessor()
        processor.process_document(document)
        logger.info(
            "Task process_document_task completed successfully for document %s.",
            document_id,
        )
        return {"document_id": document_id, "status": "indexed"}

    except DocumentProcessingError as exc:
        logger.warning(
            "Task process_document_task failed for document %s (attempt %d/%d): %s",
            document_id,
            self.request.retries + 1,
            self.max_retries + 1,
            exc,
        )
        # Retry on DocumentProcessingError unless max retries exhausted
        raise self.retry(exc=exc)

    except Exception as exc:
        # Non-retryable error — mark the document as failed and bail out
        logger.exception(
            "Task process_document_task encountered a non-retryable error "
            "for document %s: %s",
            document_id,
            exc,
        )
        try:
            document.mark_failed(str(exc))
        except Exception as inner_exc:
            logger.error(
                "Could not update document status to FAILED for %s: %s",
                document_id,
                inner_exc,
            )
        return {"document_id": document_id, "status": "failed", "error": str(exc)}
