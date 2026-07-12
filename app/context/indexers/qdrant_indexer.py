"""Qdrant-backed upsert_chunks() — writes embedded chunks into a collection.

Used by:
  - app/skills/requirements.py's ingest_requirements_doc (Person 2, Phase 1)
  - scripts/ingest_reference_arches.py / ingest_policies.py (offline seeding)
  - app/context/memory/semantic.py's post-approval upserts (later)
"""
import uuid

from qdrant_client.models import PointStruct

from app.context.client import get_qdrant_client, COLLECTIONS
from app.llm.factory import get_embedder
from app.observability.logger import get_logger

logger = get_logger(__name__)


def upsert_chunks(collection: str, chunks: list[dict]) -> int:
    """Embed and store a batch of chunks into `collection`.

    Args:
        collection: one of app.context.client.COLLECTIONS keys
        chunks: list of dicts, each must include a "content" key (the text
                to embed) plus whatever extra payload fields should be
                stored alongside it — those extra fields are what
                filter_dict in retrieve() later matches against, e.g.:
                    {"content": "...", "session_id": "abc", "filename": "prd.pdf"}

    Returns:
        Number of chunks written (0 if `chunks` was empty).
    """
    if collection not in COLLECTIONS:
        raise ValueError(f"Unknown collection: {collection}. Valid: {list(COLLECTIONS)}")
    if not chunks:
        return 0

    client = get_qdrant_client()
    embedder = get_embedder()

    # Batch-embed every chunk's text in a single API call — embed_documents()
    # is the batch variant of OpenAIEmbeddings (vs embed_query() for single
    # strings, used in the retriever) and is much cheaper/faster than
    # embedding one chunk at a time in a loop.
    texts = [c["content"] for c in chunks]
    vectors = embedder.embed_documents(texts)

    # Build one Qdrant PointStruct per chunk: a random UUID as its id, the
    # embedding vector, and the original chunk dict as the payload — the
    # payload is exactly what retrieve() hands back later (plus a score).
    # NOTE: client.upsert() requires PointStruct objects, not plain dicts —
    # passing raw dicts fails with AttributeError deep inside qdrant-client.
    points = [
        PointStruct(id=str(uuid.uuid4()), vector=vector, payload=chunk)
        for chunk, vector in zip(chunks, vectors)
    ]

    logger.info(f"Upserting {len(points)} chunk(s) into '{collection}'")
    client.upsert(collection_name=collection, points=points)
    return len(points)
