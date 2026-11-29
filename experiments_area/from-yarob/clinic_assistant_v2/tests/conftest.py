"""Shared test setup.

The MCP servers run for real over HTTP (uvicorn in a background thread, one
free port each), so every test goes through the same path as production:
HTTP request -> Authorization header -> verify_token -> tool.

Nothing external is needed: the knowledge server gets an in-memory Qdrant
and a deterministic fake embedder instead of OpenAI.
"""

import asyncio
import hashlib
import math
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import jwt
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from mcp.types import TextContent
from qdrant_client import AsyncQdrantClient

# A throwaway value used only by the tests; the real one lives in .env.
TEST_JWT_SECRET = "test-only-secret-not-used-anywhere-else-0123456789-0123456789-0123456789"
# Set before the project modules below are imported.
os.environ["JWT_SECRET"] = TEST_JWT_SECRET

from common.auth import ALL_SCOPES, JWT_ALGORITHM
from common.mcp_app import MCP_PATH
from common.rag import EMBEDDING_DIMENSIONS
from ingestion.ingest import PDF_DIR, ingest_folder
from servers.appointments import server as appointments_server
from servers.appointments.server import CLINIC_TIMEZONE
from servers.knowledge import server as knowledge_server
from servers.pharmacy import server as pharmacy_server
from servers.records import server as records_server

USER_A = "user-a"
USER_B = "user-b"
SERVER_START_TIMEOUT_SECONDS = 10

# Catches a reply that asks the user to identify themselves.
ID_QUESTION = re.compile(r"(\bids?\b|identif|patient (number|no)|user ?name|your (name|email))[^?]*\?", re.IGNORECASE)


def make_token(sub: str = USER_A, scopes: list[str] | None = None, secret: str = TEST_JWT_SECRET,
               expires_in: int = 3600, email: str | None = None) -> str:
    """Build a JWT like FastAPI does, with knobs to make it wrong on purpose."""
    claims = {
        "sub": sub,
        "email": email or f"{sub}@example.com",
        "scopes": ALL_SCOPES if scopes is None else scopes,
        "exp": int(time.time()) + expires_in,
    }
    return jwt.encode(claims, secret, algorithm=JWT_ALGORITHM)


async def call_tool(url: str, tool: str, arguments: dict | None = None, token: str | None = None):
    """Call one MCP tool over HTTP and return its parsed JSON result."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with Client(StreamableHttpTransport(url, headers=headers)) as client:
        result = await client.call_tool(tool, arguments or {}, raise_on_error=False)
    if result.is_error:
        return {"error": "".join(block.text for block in result.content if isinstance(block, TextContent))}
    return result.data


def next_weekday(weekday_name: str, weeks_ahead: int = 1) -> str:
    """A future date (YYYY-MM-DD) on the given weekday."""
    day = datetime.now(CLINIC_TIMEZONE).date() + timedelta(days=1)
    while day.strftime("%A") != weekday_name:
        day += timedelta(days=1)
    return (day + timedelta(weeks=weeks_ahead - 1)).isoformat()


async def fake_embed_texts(texts: list[str]) -> list[list[float]]:
    """Bag-of-words vectors: texts that share words get a high cosine score."""
    vectors = []
    for text in texts:
        vector = [0.0] * EMBEDDING_DIMENSIONS
        for word in re.findall(r"[a-z]+", text.lower()):
            bucket = int(hashlib.md5(word.encode()).hexdigest(), 16) % EMBEDDING_DIMENSIONS
            vector[bucket] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        vectors.append([value / norm for value in vector])
    return vectors


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _start_in_thread(asgi_app) -> tuple[uvicorn.Server, str]:
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(asgi_app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    return server, f"http://127.0.0.1:{port}{MCP_PATH}"


@pytest.fixture(scope="session")
def knowledge_qdrant() -> AsyncQdrantClient:
    """In-memory Qdrant filled from the real sample PDFs with the fake embedder."""
    client = AsyncQdrantClient(location=":memory:")
    asyncio.run(ingest_folder(client, Path(PDF_DIR), embed=fake_embed_texts))
    return client


@pytest.fixture(scope="session")
def mcp_urls(knowledge_qdrant) -> Iterator[dict[str, str]]:
    """Start the four MCP servers once for the whole test run."""
    knowledge_server.qdrant = knowledge_qdrant
    knowledge_server.embed_texts = fake_embed_texts
    servers = {
        "appointments": appointments_server.mcp,
        "pharmacy": pharmacy_server.mcp,
        "records": records_server.mcp,
        "knowledge": knowledge_server.mcp,
    }
    running, urls = [], {}
    for name, mcp in servers.items():
        server, urls[name] = _start_in_thread(mcp.http_app(path=MCP_PATH))
        running.append(server)
    yield urls
    for server in running:
        server.should_exit = True
