"""Qdrant-backed retrieve() — the sole entry point for RAG queries.

Every skill file (requirements.py, design.py, ...) must call retrieve()
via app.context.retrievers.factory.get_retriever() rather than talking to
QdrantClient directly — see docs/tasks.md "Rules everyone must follow".
"""
from qdrant_client.models import Filter, FieldCondition, MatchValue

from app.context.client import get_qdrant_client, COLLECTIONS
from app.llm.factory import get_embedder
from app.observability.logger import get_logger

logger = get_logger(__name__)


def retrieve(
    collection: str,
    query: str,
    top_k: int | None = None,
    filter_dict: dict | None = None,
) -> list[dict]:
    """Embed `query` and return the top_k most similar chunks from `collection`.

    Args:
        collection:  one of app.context.client.COLLECTIONS keys
                     (user_requirements, reference_architectures, policies,
                     user_preferences, infra_patterns)
        query:       natural-language text to search for
        top_k:       how many results to return; defaults to that
                     collection's configured default in client.py COLLECTIONS
        filter_dict: exact-match filter, e.g. {"session_id": "abc123"} —
                     the key should match that collection's filter_key
                     (see COLLECTIONS) so results are scoped correctly

    Returns:
        list of dicts ordered by descending similarity score, each shaped
        like: {**original_payload, "score": 0.87}
    """
    if collection not in COLLECTIONS:
        raise ValueError(f"Unknown collection: {collection}. Valid: {list(COLLECTIONS)}")

    top_k = top_k or COLLECTIONS[collection]["top_k"]
    client = get_qdrant_client()
    embedder = get_embedder()

    # Turn the query text into a vector using the same embedding model that
    # indexed the data (text-embedding-3-small, 1536 dims) — embed_query()
    # is the single-text variant of OpenAIEmbeddings (vs embed_documents()
    # for batches, used in the indexer).
    query_vector = embedder.embed_query(query)

    # Build a Qdrant exact-match filter if the caller passed one. Example:
    # filter_dict={"session_id": "abc123"} becomes a Filter that only
    # matches points whose payload has session_id == "abc123" — this is how
    # retrieval stays scoped per-session / per-user / per-app-type instead
    # of searching across every document ever indexed.
    qdrant_filter = None
    if filter_dict:
        qdrant_filter = Filter(
            must=[
                FieldCondition(key=key, match=MatchValue(value=value))
                for key, value in filter_dict.items()
            ]
        )

    logger.info(f"Retrieving top {top_k} from '{collection}' for query: {query[:80]!r}")
    # NOTE: qdrant-client >=1.10 deprecated/removed .search() in favor of
    # .query_points() (confirmed against the installed 1.18.0 — .search()
    # raises AttributeError). query_points() takes the vector via `query=`
    # (not `query_vector=`) and returns a QueryResponse wrapping .points.
    response = client.query_points(
        collection_name=collection,
        query=query_vector,
        query_filter=qdrant_filter,
        limit=top_k,
    )
    results = response.points

    # Qdrant returns ScoredPoint objects; flatten each into a plain dict so
    # callers (skill files) never need to import qdrant_client types.
    chunks = []
    for point in results:
        chunk = dict(point.payload or {})
        chunk["score"] = point.score
        chunks.append(chunk)

    logger.info(f"Retrieved {len(chunks)} chunk(s) from '{collection}'")
    return chunks
