"""Returns the retrieve() function for whichever vector-store provider is
configured in config.yaml's `rag.provider` setting.

Only "qdrant" is implemented — RunwayAI's design docs (docs/summary.md)
commit to Qdrant Cloud specifically — but keeping this factory indirection
(instead of every skill file importing qdrant_retriever directly) means
adding a second provider later never requires touching app/skills/*.py.
"""
from app.config import config
from app.observability.logger import get_logger

logger = get_logger(__name__)


def get_retriever():
    """Return the retrieve(collection, query, top_k, filter_dict) function
    for the provider named in config.yaml's `rag.provider` key.

    Usage (from any skill file):
        from app.context.retrievers.factory import get_retriever
        retrieve = get_retriever()
        chunks = retrieve("policies", "encryption rules", top_k=10, filter_dict={...})
    """
    provider = config["rag"]["provider"]
    logger.debug(f"Resolving retriever for provider: {provider}")

    if provider == "qdrant":
        # Import happens inside the branch (not at module top) so that only
        # the provider actually in use gets its dependencies imported.
        from app.context.retrievers.qdrant_retriever import retrieve
        return retrieve

    raise ValueError(f"Unsupported RAG provider: {provider}")
