"""Context layer — everything that grounds the agent in knowledge.

client.py      QdrantClient singleton + collection init
embeddings.py  OpenAIEmbeddings(text-embedding-3-small) singleton
indexers/      ingestion pipelines (doc upload + offline collection seeding)
retrievers/    retrieve(collection, query, topK, filter) — sole retrieval entry point
memory/        long-term semantic memory (user_preferences, infra_patterns upserts)
"""
