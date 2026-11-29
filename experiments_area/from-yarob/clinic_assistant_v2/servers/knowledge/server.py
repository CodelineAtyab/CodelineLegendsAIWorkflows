"""Clinic Knowledge MCP server (item 5, port 8004).

Tool: search_clinic_docs(query, top_k). Embeds the question with the same
model the ingestion used, searches the Qdrant collection clinic_docs and
returns the best chunks with their source PDF and similarity score.

This is the only server (besides ingestion) that holds the Qdrant address,
its optional API key and the OpenAI key for embeddings.
"""

import logging
import os

from openai import OpenAIError
from qdrant_client.http.exceptions import ApiException

from common.auth import SCOPE_DOCS_READ, UNAUTHORIZED, authorize_request
from common.mcp_app import create_server, run_server
from common.rag import COLLECTION_NAME, create_qdrant_client, embed_texts

PORT = int(os.environ.get("MCP_PORT", "8004"))
DEFAULT_TOP_K = 3
MAX_TOP_K = 10

logger = logging.getLogger(__name__)

qdrant = create_qdrant_client()

mcp = create_server("clinic-knowledge", "Search the clinic documents: doctors, facilities and policies.")


@mcp.tool
async def search_clinic_docs(query: str, top_k: int = DEFAULT_TOP_K) -> list[dict] | dict:
    """Find the clinic document chunks that best answer a question.

    Args:
        query: The question in plain words, for example "Which doctor sees skin problems?".
        top_k: How many chunks to return (1 to 10).

    Returns a list of {"text", "source", "score"}, best match first.
    """
    if authorize_request(SCOPE_DOCS_READ) is None:
        return UNAUTHORIZED
    if not query.strip():
        return {"error": "query must not be empty"}
    if not 1 <= top_k <= MAX_TOP_K:
        return {"error": f"top_k must be between 1 and {MAX_TOP_K}"}
    try:
        [query_vector] = await embed_texts([query])
        response = await qdrant.query_points(
            COLLECTION_NAME, query=query_vector, limit=top_k, with_payload=True
        )
    except (OpenAIError, ApiException) as error:
        logger.error("Search failed: %s", error)
        return {"error": "clinic knowledge base is unavailable"}
    # Every point written by ingestion has a payload; skip any that do not.
    return [
        {"text": point.payload["text"], "source": point.payload["source"], "score": round(point.score, 4)}
        for point in response.points
        if point.payload
    ]


if __name__ == "__main__":
    run_server(mcp, PORT)
