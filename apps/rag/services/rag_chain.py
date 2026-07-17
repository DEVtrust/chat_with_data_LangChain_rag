import logging
from typing import Any

from django.conf import settings
from langchain.chains import create_history_aware_retriever, create_retrieval_chain
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain_core.chat_history import BaseChatMessageHistory
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.vectorstores import VectorStoreRetriever
from langchain_openai import ChatOpenAI

from apps.core.exceptions import RAGChainError

logger = logging.getLogger(__name__)

# Keeps the last N question-answer pairs in context to cap token usage.
_MAX_HISTORY_TURNS = 20


class DjangoDBChatHistory(BaseChatMessageHistory):
    """LangChain chat history backed by Django ChatMessage records.

    Loads the most recent _MAX_HISTORY_TURNS pairs on every access so
    conversation context survives worker restarts without unbounded growth.
    """

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id

    @property
    def messages(self) -> list:
        from apps.rag.models import ChatMessage, MessageRole

        qs = ChatMessage.objects.filter(session_id=self.session_id).order_by(
            "created_at"
        )[_MAX_HISTORY_TURNS * -2 :]
        result = []
        for msg in qs:
            if msg.role == MessageRole.USER:
                result.append(HumanMessage(content=msg.content))
            else:
                result.append(AIMessage(content=msg.content))
        return result

    def add_message(self, message: Any) -> None:
        # Messages are persisted by the view layer after the chain returns.
        pass

    def clear(self) -> None:
        from apps.rag.models import ChatMessage

        ChatMessage.objects.filter(session_id=self.session_id).delete()


class RAGChain:
    """Conversational RAG chain built with LangChain Expression Language (LCEL).

    Uses create_history_aware_retriever to reformulate follow-up questions in
    context, then create_retrieval_chain to ground answers in retrieved chunks.
    History is read fresh from the DB on every call — no in-process state.
    """

    _CONTEXTUALIZE_PROMPT = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "Given a chat history and the latest user question which might reference "
                "context in the chat history, formulate a standalone question which can be "
                "understood without the chat history. Do NOT answer the question — just "
                "reformulate it if needed and otherwise return it as-is.",
            ),
            MessagesPlaceholder("chat_history"),
            ("human", "{input}"),
        ]
    )

    _QA_PROMPT = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an assistant for question-answering tasks. Use only the retrieved "
                "context below to answer the question. If the context does not contain "
                "enough information to answer confidently, say so clearly — do not "
                "fabricate an answer.\n\nContext:\n{context}",
            ),
            MessagesPlaceholder("chat_history"),
            ("human", "{input}"),
        ]
    )

    def __init__(self) -> None:
        self._llm = ChatOpenAI(
            openai_api_key=settings.OPENAI_API_KEY,
            model_name="gpt-4o-mini",
            temperature=0.2,
        )

    def chat(
        self,
        session_id: str,
        question: str,
        retriever: VectorStoreRetriever,
    ) -> dict[str, Any]:
        """Run the question through the RAG pipeline and return answer + sources.

        History is loaded from the DB before the call. Both messages are
        persisted by the caller after this method returns successfully.
        """
        logger.info("RAG query for session=%s: '%.80s'", session_id, question)

        history = DjangoDBChatHistory(session_id)

        try:
            chain = self._build_chain(retriever)
            response: dict[str, Any] = chain.invoke(
                {"input": question, "chat_history": history.messages}
            )
        except Exception as exc:
            raise RAGChainError(f"Failed to generate an answer: {exc}") from exc

        source_docs = response.get("context", [])
        if not source_docs:
            logger.warning(
                "No context retrieved for session=%s — answer may lack grounding.",
                session_id,
            )

        return {
            "answer": response.get("answer", ""),
            "sources": [
                {"content": doc.page_content, "metadata": doc.metadata}
                for doc in source_docs
            ],
        }

    def clear_session(self, session_id: str) -> None:
        """Remove all persisted messages for the session via the history object."""
        DjangoDBChatHistory(session_id).clear()

    def _build_chain(self, retriever: VectorStoreRetriever):
        history_aware_retriever = create_history_aware_retriever(
            self._llm, retriever, self._CONTEXTUALIZE_PROMPT
        )
        question_answer_chain = create_stuff_documents_chain(self._llm, self._QA_PROMPT)
        return create_retrieval_chain(history_aware_retriever, question_answer_chain)
