"""PDF ingestion workflow (item 4): PDF text -> chunks -> embeddings -> Qdrant.

Run:  uv run python -m ingestion.ingest            (Qdrant on localhost:6333)
 or:  docker compose run --rm ingestion            (inside the compose network)

Safe to re-run: each chunk's point id is derived from (file name, chunk
number), and the old points of a file are deleted before its new ones are
written. Running twice, or after editing a PDF, never leaves duplicates.
"""

import asyncio
import os
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

from pypdf import PdfReader
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

from common.rag import (
    COLLECTION_NAME,
    EMBEDDING_DIMENSIONS,
    create_qdrant_client,
    embed_texts,
)

PDF_DIR = Path(os.environ.get("PDF_DIR", Path(__file__).parent / "pdfs"))
CHUNK_WORDS = 50
CHUNK_OVERLAP_WORDS = 10
# Fixed namespace so the same (file, chunk) always gets the same point id.
POINT_ID_NAMESPACE = uuid.UUID("6f1c3e1a-3b52-4c1e-9d0e-0c1a1b2c3d4e")

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]


def read_pdf_text(path: Path) -> str:
    """Return the text of every page, joined with newlines."""
    reader = PdfReader(path)
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def chunk_text(text: str, chunk_words: int = CHUNK_WORDS, overlap_words: int = CHUNK_OVERLAP_WORDS) -> list[str]:
    """Split text into windows of chunk_words words that overlap by overlap_words.

    The overlap keeps a sentence that falls on a boundary readable in at
    least one chunk.
    """
    words = text.split()
    step = chunk_words - overlap_words
    chunks = []
    for start in range(0, len(words), step):
        chunks.append(" ".join(words[start:start + chunk_words]))
        if start + chunk_words >= len(words):
            break
    return chunks


def point_id(source: str, chunk_number: int) -> str:
    return str(uuid.uuid5(POINT_ID_NAMESPACE, f"{source}:{chunk_number}"))


async def ensure_collection(client: AsyncQdrantClient, vector_size: int = EMBEDDING_DIMENSIONS) -> None:
    """Create the collection on the first run; keep it on later runs."""
    if not await client.collection_exists(COLLECTION_NAME):
        await client.create_collection(
            COLLECTION_NAME, vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE)
        )


async def ingest_pdf(client: AsyncQdrantClient, path: Path, embed: Embedder = embed_texts) -> int:
    """Store one PDF's chunks (replacing its old ones); return the chunk count."""
    source = path.name
    chunks = chunk_text(read_pdf_text(path))
    await client.delete(
        COLLECTION_NAME,
        points_selector=Filter(must=[FieldCondition(key="source", match=MatchValue(value=source))]),
    )
    if not chunks:
        return 0
    vectors = await embed(chunks)
    points = [
        PointStruct(id=point_id(source, number), vector=vector, payload={"source": source, "text": chunk})
        for number, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    ]
    await client.upsert(COLLECTION_NAME, points=points)
    return len(points)


async def ingest_folder(client: AsyncQdrantClient, folder: Path, embed: Embedder = embed_texts) -> dict[str, int]:
    """Ingest every PDF in folder; return {file name: chunks stored}."""
    await ensure_collection(client)
    stored = {}
    for path in sorted(folder.glob("*.pdf")):
        stored[path.name] = await ingest_pdf(client, path, embed)
        print(f"{path.name}: {stored[path.name]} chunks stored")
    return stored


async def main() -> None:
    client = create_qdrant_client()
    try:
        stored = await ingest_folder(client, PDF_DIR)
    finally:
        await client.close()
    if not stored:
        print(f"No PDFs found in {PDF_DIR}")


if __name__ == "__main__":
    asyncio.run(main())
