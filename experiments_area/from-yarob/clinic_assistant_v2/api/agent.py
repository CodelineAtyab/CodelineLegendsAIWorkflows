"""The LangGraph agent. It decides what to do; the MCP servers do it.

The agent holds no tool logic and no tool secrets. For every tool call it
sends the signed-in user's JWT as "Authorization: Bearer <jwt>" to the MCP
server that owns the tool. The JWT travels in the LangGraph runtime context,
not in the graph state, so it is never written into the conversation memory
and the model never sees it.
"""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Protocol

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import MCPError
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from mcp.types import TextContent

CHAT_MODEL = os.environ.get("CHAT_MODEL", "gpt-4o-mini")

# Inside Docker these are the compose service names, set in docker-compose.yml.
MCP_SERVER_URLS = {
    "appointments": os.environ.get("APPOINTMENTS_MCP_URL", "http://localhost:8001/mcp"),
    "pharmacy": os.environ.get("PHARMACY_MCP_URL", "http://localhost:8002/mcp"),
    "records": os.environ.get("RECORDS_MCP_URL", "http://localhost:8003/mcp"),
    "knowledge": os.environ.get("KNOWLEDGE_MCP_URL", "http://localhost:8004/mcp"),
}

SYSTEM_PROMPT = """You are the assistant of Al Noor Clinic.
You help the signed-in patient book, list and cancel appointments, read their own
medical records, check or restock the pharmacy inventory, and answer questions
about the clinic using search_clinic_docs.

The patient is already identified by their sign-in. Every tool automatically acts
for the signed-in patient. Never ask for a user id, patient number, name or email
to identify them, and never try to look up another person's data.

Use search_clinic_docs for questions about doctors, departments, facilities,
opening hours and policies, and answer only from the chunks it returns.
If a tool returns {"error": "unauthorized"}, tell the patient they need to sign in
again or are not allowed to do that. Dates are YYYY-MM-DD and times HH:MM."""

logger = logging.getLogger(__name__)


@dataclass
class AgentContext:
    """Per-request data that must not be stored in the conversation memory."""

    access_token: str


ClinicAgent = CompiledStateGraph[MessagesState, AgentContext, MessagesState, MessagesState]


class ToolCallingModel(Protocol):
    """What the graph needs from a chat model (ChatOpenAI satisfies it)."""

    def bind_tools(self, tools: list[dict]) -> Any: ...


class McpToolbox:
    """Knows which MCP server owns each tool and calls it with the user's JWT."""

    def __init__(self, server_urls: dict[str, str]):
        self.server_urls = server_urls
        self.tool_specs: list[dict] = []
        self.tool_server: dict[str, str] = {}

    @staticmethod
    def _client(url: str, access_token: str) -> Client:
        headers = {"Authorization": f"Bearer {access_token}"}
        return Client(StreamableHttpTransport(url, headers=headers))

    async def load_tools(self, access_token: str) -> list[dict]:
        """Return the tools of every server in OpenAI tool format (cached).

        The cache is kept only when every server answered, so a server that
        was still starting is picked up on the next request.
        """
        if self.tool_specs:
            return self.tool_specs
        specs, owners, complete = [], {}, True
        for server_name, url in self.server_urls.items():
            try:
                async with self._client(url, access_token) as client:
                    tools = await client.list_tools()
            except (RuntimeError, MCPError) as error:
                logger.warning("MCP server %s unavailable: %s", server_name, error)
                complete = False
                continue
            for tool in tools:
                owners[tool.name] = url
                specs.append({
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": tool.input_schema,
                    },
                })
        if complete:
            self.tool_specs, self.tool_server = specs, owners
        else:
            self.tool_server.update(owners)
        return specs

    async def call(self, name: str, arguments: dict, access_token: str) -> str:
        """Run one tool on its server and return the result as JSON text."""
        url = self.tool_server.get(name)
        if url is None:
            return json.dumps({"error": f"unknown tool {name}"})
        try:
            async with self._client(url, access_token) as client:
                result = await client.call_tool(name, arguments, raise_on_error=False)
        except (RuntimeError, MCPError) as error:
            logger.warning("Tool %s failed: %s", name, error)
            return json.dumps({"error": "service temporarily unavailable"})
        # Successful results are read from the structured content: an empty
        # list has no text block at all. A validation error (for example an
        # unexpected "patient_id" argument) is is_error with an explanation text.
        if not result.is_error and result.structured_content is not None:
            return json.dumps(result.data)
        return "".join(block.text for block in result.content if isinstance(block, TextContent))


def build_agent(model: ToolCallingModel, toolbox: McpToolbox) -> ClinicAgent:
    """Graph: assistant -> (tool calls?) -> tools -> assistant ... -> END.

    Conversation memory is kept per thread; FastAPI uses the verified `sub`
    as thread id, so one user's history is never loaded for another.
    """

    async def assistant(state: MessagesState, runtime: Runtime[AgentContext]) -> dict:
        tools = await toolbox.load_tools(runtime.context.access_token)
        messages: list[BaseMessage] = [SystemMessage(SYSTEM_PROMPT), *state["messages"]]
        reply = await model.bind_tools(tools).ainvoke(messages)
        return {"messages": [reply]}

    async def run_tools(state: MessagesState, runtime: Runtime[AgentContext]) -> dict:
        last_message = state["messages"][-1]
        tool_calls = last_message.tool_calls if isinstance(last_message, AIMessage) else []
        results = []
        for tool_call in tool_calls:
            content = await toolbox.call(tool_call["name"], tool_call["args"], runtime.context.access_token)
            results.append(ToolMessage(content=content, tool_call_id=tool_call["id"]))
        return {"messages": results}

    def needs_tools(state: MessagesState) -> str:
        last_message = state["messages"][-1]
        if isinstance(last_message, AIMessage) and last_message.tool_calls:
            return "tools"
        return END

    graph = StateGraph(MessagesState, context_schema=AgentContext)
    graph.add_node("assistant", assistant)
    graph.add_node("tools", run_tools)
    graph.add_edge(START, "assistant")
    graph.add_conditional_edges("assistant", needs_tools, ["tools", END])
    graph.add_edge("tools", "assistant")
    return graph.compile(checkpointer=InMemorySaver())


def build_default_agent() -> ClinicAgent:
    """The production agent: OpenAI chat model + the four MCP servers."""
    return build_agent(ChatOpenAI(model=CHAT_MODEL, temperature=0), McpToolbox(MCP_SERVER_URLS))
