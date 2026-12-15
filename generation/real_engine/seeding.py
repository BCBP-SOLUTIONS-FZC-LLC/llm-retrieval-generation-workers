"""Seed ``llm_corpus`` and Qdrant the way the engine's scope and retrieval read them.

Scope (``reresolve``) reads ``collections`` and ``index_generations``; dense search reads Qdrant; lexical
search reads Ingestion's chunk table. The engine's own domain object (``Collection.create(...).activate()``)
derives the collection id and its placement, so the rows are what the engine itself would write.

CAVEAT (what this does NOT prove): Ingestion owns the index writer. The placement spelling (``t_<tenant>``,
``tender_<hex>``), the point payload and the chunk table are the engine's documented ASSUMPTIONS about
Ingestion, so this proves the workers and the engine agree with each other, not with Ingestion's index.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import infra
from qdrant_client import AsyncQdrantClient, models
from rag.domain.corpus.collection import Collection

if TYPE_CHECKING:
    from conftest import Stack

DEPARTMENT = UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")
"""The department the seeded collection is owned by and the IAM stub's member belongs to."""
TEXTS = (
    "The contractor shall deliver the works in 18 months. The contract value is 100.",
    "Payment is made within 30 days of an approved invoice.",
)
CHUNK_DDL = """
CREATE TABLE IF NOT EXISTS document_chunks (
  chunk_id text NOT NULL, tenant_id uuid NOT NULL, tender_id uuid NOT NULL,
  collection_id uuid NOT NULL, index_generation int NOT NULL, is_current boolean NOT NULL,
  document_id uuid NOT NULL, document_version int NOT NULL, document_title text NOT NULL,
  document_role text NOT NULL, language text NOT NULL, heading_path text, clause_ref text,
  parent_chunk_id text, text text NOT NULL, tsv tsvector NOT NULL,
  PRIMARY KEY (collection_id, chunk_id));
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON document_chunks FOR SELECT USING (
  tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT ON document_chunks TO rag_activity;
"""


async def create_chunk_table(dsn: str) -> None:
    """Ingestion's chunk table (assumed shape, see ``lexical_chunks_table`` in the engine's settings)."""
    import asyncpg

    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(CHUNK_DDL)
    finally:
        await conn.close()


async def seed_corpus(
    stack: Stack, tenant: UUID, tender: UUID, texts: tuple[str, ...] = TEXTS
) -> tuple[Collection, list[str]]:
    """An active ordinary tender collection, generation 1, one chunk per text (ids ``v1:1``, ``v1:2``...).

    Returns the collection and the chunk ids. The same chunks go to Postgres (lexical half) and Qdrant
    (dense half), as the index writer would.
    """
    coll = Collection.create(tenant_id=tenant, tender_id=tender, restricted=False).activate()
    chunk_ids = [f"v1:{n}" for n, _ in enumerate(texts, start=1)]
    document = uuid4()
    import asyncpg

    conn = await asyncpg.connect(stack.dsn("llm_corpus"))
    try:
        await conn.execute(
            "INSERT INTO collections (id, tenant_id, type, tender_id, restricted, "
            "physical_collection, shard_key, status, owning_departments) "
            "VALUES ($1, $2, $3::collection_type, $4, false, $5, $6, 'active', $7)",
            coll.id, tenant, coll.type.value, tender, coll.physical_collection, coll.shard_key,
            [DEPARTMENT],
        )  # fmt: skip
        await conn.execute(
            "INSERT INTO index_generations (collection_id, generation, tenant_id, embedding_profile, "
            "chunker_version, status, verified_at, activated_at) "
            "VALUES ($1, 1, $2, 'en-nomic-embed-text@1', 'chunker-1', 'active', now(), now())",
            coll.id, tenant,
        )  # fmt: skip
        for chunk_id, text in zip(chunk_ids, texts, strict=True):
            await conn.execute(
                "INSERT INTO document_chunks VALUES ($1, $2, $3, $4, 1, true, $5, 1, 'Tender document', "
                "'specification', 'en-GB', NULL, NULL, NULL, $6, to_tsvector('simple', $6))",
                chunk_id, tenant, tender, coll.id, document, text,
            )  # fmt: skip
    finally:
        await conn.close()
    qdrant = AsyncQdrantClient(url=stack.qdrant_url, check_compatibility=False)
    try:
        if not await qdrant.collection_exists(coll.physical_collection):
            await qdrant.create_collection(
                coll.physical_collection,
                vectors_config=models.VectorParams(
                    size=len(infra.EMBEDDING), distance=models.Distance.COSINE
                ),
                sharding_method=models.ShardingMethod.CUSTOM,
            )
        await qdrant.create_shard_key(coll.physical_collection, coll.shard_key)
        await qdrant.upsert(
            coll.physical_collection,
            [
                models.PointStruct(
                    id=str(uuid4()),
                    vector=infra.EMBEDDING,
                    payload={
                        "tenant_id": str(tenant),
                        "tender_id": str(tender),
                        "collection_id": str(coll.id),
                        "index_generation": 1,
                        "is_current": True,
                        "document_role": "specification",
                        "language": "en-GB",
                        "entity_types": ["deadline"],
                        "chunk_id": chunk_id,
                        "document_id": str(document),
                        "document_version": 1,
                        "text": text,
                        "document_title": "Tender document",
                    },
                )
                for chunk_id, text in zip(chunk_ids, texts, strict=True)
            ],
            shard_key_selector=coll.shard_key,
        )
    finally:
        await qdrant.close()
    return coll, chunk_ids
