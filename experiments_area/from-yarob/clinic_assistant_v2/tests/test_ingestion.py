"""PDF ingestion: chunking, payloads and safe re-runs."""

from pathlib import Path

from qdrant_client import AsyncQdrantClient

from common.rag import COLLECTION_NAME
from ingestion.ingest import PDF_DIR, chunk_text, ingest_folder
from tests.conftest import fake_embed_texts


def test_chunks_overlap_and_cover_all_words():
    words = [f"w{number}" for number in range(25)]
    chunks = chunk_text(" ".join(words), chunk_words=10, overlap_words=2)

    assert chunks[0].split() == words[0:10]
    assert chunks[1].split()[:2] == words[8:10]
    assert chunks[-1].split()[-1] == words[-1]


def test_short_and_empty_text():
    assert chunk_text("just a few words") == ["just a few words"]
    assert chunk_text("   ") == []


async def test_ingestion_stores_source_and_text_and_prints_counts(capsys):
    client = AsyncQdrantClient(location=":memory:")

    stored = await ingest_folder(client, Path(PDF_DIR), embed=fake_embed_texts)

    assert set(stored) == {"doctors.pdf", "facilities.pdf", "policies.pdf"}
    output = capsys.readouterr().out
    for file_name, count in stored.items():
        assert count > 0
        assert f"{file_name}: {count} chunks stored" in output
    points, _ = await client.scroll(COLLECTION_NAME, limit=100, with_payload=True)
    assert all(set(point.payload) == {"source", "text"} for point in points)


async def test_rerunning_ingestion_creates_no_duplicates():
    client = AsyncQdrantClient(location=":memory:")

    first = await ingest_folder(client, Path(PDF_DIR), embed=fake_embed_texts)
    second = await ingest_folder(client, Path(PDF_DIR), embed=fake_embed_texts)

    assert first == second
    total = (await client.count(COLLECTION_NAME)).count
    assert total == sum(first.values())
