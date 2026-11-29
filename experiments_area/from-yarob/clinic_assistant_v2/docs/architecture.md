# Clinic Assistant v2: Architecture

Everything runs on one host with Docker Compose, on the Docker network
**`clinic-net`**. Inside the network, services reach each other by service
name (`http://records-mcp:8003/mcp`, `http://qdrant:6333`); the ports are also
published on `localhost` for debugging.

```mermaid
flowchart TB
    customer([Customer / browser])
    google[[Google OAuth 2.0<br/>accounts.google.com]]

    subgraph net["Docker network: clinic-net"]
        direction TB
        api["<b>api</b> :8000<br/>FastAPI<br/>/auth/login · /auth/callback · /chat<br/><i>issues + verifies JWT</i>"]
        agent["LangGraph agent<br/>(inside api)<br/>assistant ⇄ tools"]

        subgraph mcp["FastMCP servers: each verifies the JWT with JWT_SECRET"]
            direction LR
            appt["<b>appointments-mcp</b> :8001<br/>book_appointment<br/>list_my_appointments<br/>cancel_appointment"]
            pharm["<b>pharmacy-mcp</b> :8002<br/>view_inventory<br/>add_inventory"]
            rec["<b>records-mcp</b> :8003<br/>get_my_medical_records<br/>get_my_last_medical_record"]
            know["<b>knowledge-mcp</b> :8004<br/>search_clinic_docs"]
        end

        qdrant[("<b>qdrant</b> :6333<br/>collection clinic_docs")]
        ingest["<b>ingestion</b> (one-off job)<br/>PDF → chunks → embeddings"]
    end

    pdfs[/"ingestion/pdfs<br/>doctors · facilities · policies"/]
    openai[[OpenAI API<br/>chat model + text-embedding-3-small]]

    customer -- "1 GET /auth/login" --> api
    api -- "2 redirect" --> google
    google -- "3 /auth/callback?code=…" --> api
    api -- "4 code → sub, email" --> google
    api -- "5 JWT {sub, email, scopes, exp}<br/>HS256, JWT_SECRET, 1 h" --> customer
    customer -- "6 POST /chat<br/>Authorization: Bearer &lt;jwt&gt;" --> api
    api --> agent
    agent -- "7 Authorization: Bearer &lt;jwt&gt;<br/>on every tool call" --> appt & pharm & rec & know
    agent -. chat model .-> openai
    know -- search --> qdrant
    know -. embed query .-> openai
    pdfs --> ingest -- upsert --> qdrant
    ingest -. embed chunks .-> openai
```

## Who holds which secret

| Service | Secrets it receives (from `.env` via `${VAR}`) |
|---|---|
| api | `JWT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OPENAI_API_KEY` (chat model) |
| appointments-mcp, pharmacy-mcp, records-mcp | `JWT_SECRET` only |
| knowledge-mcp | `JWT_SECRET`, `OPENAI_API_KEY` (embeddings), `QDRANT_API_KEY` (optional) |
| ingestion | `OPENAI_API_KEY`, `QDRANT_API_KEY` (optional) |

The api/agent side holds no tool secrets: it cannot reach patient data,
the inventory or Qdrant except by calling a tool on the MCP server that owns it.

## Who trusts whom, and why

FastAPI trusts **Google** for identity: it only issues a JWT after Google has
exchanged the one-time code (sent back to our registered redirect URI, with a
`state` value checked against a cookie) for the user's verified `sub` and
email. Every **MCP server** trusts **FastAPI**, and nothing else, because a
token only verifies with `JWT_SECRET`, which only FastAPI and the MCP containers
on this host have. Changing any claim (for example `sub`) breaks the HS256
signature, and an expired token or one missing the tool's scope is refused
before the tool runs. The **agent is not trusted with identity at all**: it
only forwards the token it was given, the tools that return personal data take
no user-id argument, and each server takes the user from the verified `sub`. So
no chat wording or model mistake can make one customer's request read another
customer's records. Conversation memory is keyed by the same verified `sub`.

## Shared contract

* **Tools:** names as in the table above; plain dict/list results; errors as
  `{"error": "..."}`; any auth failure is exactly `{"error": "unauthorized"}`.
* **JWT claims:** `sub` (str), `email` (str), `scopes` (list), `exp` (Unix time,
  1 hour after issue). Scopes: `appointments:read`, `appointments:write`,
  `records:read`, `pharmacy:read`, `pharmacy:write`, `docs:read`. Patients get all
  but `pharmacy:write`, which is given only to emails in `STAFF_EMAILS`.
* **`verify_token(token, required_scope)`** in `common/auth.py`: rejects a
  missing, malformed, expired or wrongly signed token, a missing claim, and a
  missing scope.
