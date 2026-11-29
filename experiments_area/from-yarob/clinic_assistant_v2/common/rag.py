"""Qdrant and embedding settings shared by ingestion and the knowledge server.

Both sides MUST use the same embedding model and collection: a query vector
from a different model lives in a different vector space, and the search
would return nonsense without any error.
"""

import os

from openai import AsyncOpenAI
from qdrant_client import AsyncQdrantClient

COLLECTION_NAME = os.environ.get("QDRANT_COLLECTION", "clinic_docs")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIMENSIONS = 1536  # output size of text-embedding-3-small
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")


def create_qdrant_client() -> AsyncQdrantClient:
    """Connect to Qdrant; QDRANT_API_KEY is optional (local Docker has none)."""
    return AsyncQdrantClient(url=QDRANT_URL, api_key=os.environ.get("QDRANT_API_KEY") or None)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed texts with EMBEDDING_MODEL (reads OPENAI_API_KEY from the environment)."""
    async with AsyncOpenAI() as client:
        response = await client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in response.data]
