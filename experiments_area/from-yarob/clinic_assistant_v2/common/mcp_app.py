"""Small helpers every MCP server uses to start the same way."""

import logging
import os

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

# Inside Docker the server must listen on all interfaces; 127.0.0.1 would
# only accept connections from inside its own container.
MCP_HOST = os.environ.get("MCP_HOST", "0.0.0.0")
MCP_PATH = "/mcp"
HEALTH_PATH = "/health"


def create_server(name: str, instructions: str) -> FastMCP:
    """Create a FastMCP server with a /health route for Docker health checks."""
    mcp = FastMCP(name, instructions=instructions)

    @mcp.custom_route(HEALTH_PATH, methods=["GET"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "server": name})

    return mcp


def run_server(mcp: FastMCP, port: int) -> None:
    """Serve the MCP server over streamable HTTP at http://<host>:<port>/mcp."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    mcp.run(transport="http", host=MCP_HOST, port=port, path=MCP_PATH)
