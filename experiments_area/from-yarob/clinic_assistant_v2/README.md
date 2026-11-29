# Clinic Assistant v2 (#314)

The clinic RAG chatbot from #306, refactored so that the **agent only decides
what to do** and every tool runs in its own **Dockerised FastMCP server**.
Customers sign in with **Google**; FastAPI issues a signed **JWT** that is sent
to every MCP server as `Authorization: Bearer <jwt>`, and each server takes the
user from the verified `sub`. So every customer only ever sees their own records.

Architecture diagram and trust model: [`docs/architecture.md`](docs/architecture.md).

## Files

| Path | Role | Item |
|---|---|---|
| `common/auth.py` | Shared contract: scopes, `create_token`, `verify_token`, `authorize_request` | all |
| `common/mcp_app.py` | Creates a FastMCP server with `/health`; runs it on `0.0.0.0:<port>/mcp` | 1–3, 5 |
| `common/rag.py` | Collection name, embedding model, Qdrant client, `embed_texts` | 4, 5 |
| `servers/appointments/` | Appointments MCP, port 8001 | 1 |
| `servers/pharmacy/` | Pharmacy Inventory MCP, port 8002 | 2 |
| `servers/records/` | Medical Records MCP, port 8003 | 3 |
| `ingestion/` | `ingest.py` (PDF → chunks → embeddings → Qdrant), sample PDFs | 4 |
| `servers/knowledge/` | Knowledge retrieval MCP (`search_clinic_docs`), port 8004 | 5 |
| `api/main.py`, `api/agent.py` | FastAPI + Google OAuth + JWT, LangGraph agent with MCP client | 6 |
| `docker-compose.yml`, `tests/` | Everything on network `clinic-net`; pytest suite | 7 |

## 1. Create the Google OAuth client (your own GCP account)

1. Open <https://console.cloud.google.com/>, create (or pick) a project.
2. **APIs & Services → OAuth consent screen**: user type *External*, fill in the
   app name and your email, add the scopes `openid` and `.../auth/userinfo.email`,
   and add your own Google account(s) under **Test users**.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   application type **Web application**, and under **Authorized redirect URIs**
   add exactly `http://localhost:8000/auth/callback`.
4. Copy the **Client ID** and **Client secret** into `.env` (next step). Never
   paste them anywhere else.

## 2. Fill `.env`

```bash
cp .env.example .env
```

Edit `.env`:

* `OPENAI_API_KEY`: ask Atyab.
* `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`: from step 1.
* `JWT_SECRET`: a long random string, for example
  `python -c "import secrets; print(secrets.token_urlsafe(64))"`.
* `STAFF_EMAILS` (optional): Google emails allowed to restock the pharmacy.

`.env` is in `.gitignore`. `docker-compose.yml` reads it with `${VAR}` and gives
each container only the variables it needs.

## 3. Start everything

```bash
docker compose up --build
```

This starts Qdrant (6333), the four MCP servers (8001–8004) and FastAPI (8000).
FastAPI waits until every MCP server's `/health` answers.

## 4. Ingest the clinic PDFs into Qdrant

```bash
docker compose run --rm ingestion
```

Expected output:

```
doctors.pdf: 3 chunks stored
facilities.pdf: 2 chunks stored
policies.pdf: 2 chunks stored
```

Re-running is safe: a file's old points are replaced, never duplicated.
(Without Docker: `uv run python -m ingestion.ingest` with Qdrant on localhost.)
The sample PDFs are in `ingestion/pdfs/`; `uv run python -m ingestion.make_sample_pdfs`
regenerates them.

## 5. Log in and chat

1. Open <http://localhost:8000/auth/login> in a browser and sign in with a Google
   account you added as a test user.
2. Google redirects back to `/auth/callback`, which shows JSON with your
   `access_token` (valid for 1 hour).
3. Chat with it:

```bash
TOKEN=<paste access_token>
curl -s localhost:8000/chat -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" -d '{"message": "Which doctor sees skin problems?"}'
```

PowerShell:

```powershell
$token = "<paste access_token>"
Invoke-RestMethod http://localhost:8000/chat -Method Post -Headers @{Authorization = "Bearer $token"} -ContentType "application/json" -Body '{"message": "Book me with Dr. Sara Al-Harthy next Sunday at 10:00"}'
```

A new Google account has no records or appointments yet (the seed data belongs
to the test users `user-a` and `user-b`). Booking, then "show my appointments",
shows the isolation working with real accounts.

## 6. Run the tests

```bash
uv sync
uv run pytest
```

The tests need neither Docker nor any key: they start the four MCP servers over
real HTTP on free ports, use an in-memory Qdrant filled from the sample PDFs with
a deterministic fake embedder, mock Google, and use a scripted chat model. pytest
prints one `PASSED`/`FAILED` line per test and a summary.

| File | Covers |
|---|---|
| `test_auth.py` | JWT has exactly `sub, email, scopes, exp`, HS256, 1 h; `verify_token` rejections |
| `test_token_rejection.py` | Every tool × missing token / bad signature / expired / missing scope → `{"error": "unauthorized"}`, no data |
| `test_isolation.py` | User A cannot read or cancel user B's records or appointments; an injected `patient_id` is refused |
| `test_api.py` | OAuth routes, `/chat` auth, "Show me the last medical record" returns A's record without an ID question, per-user memory |
| `test_same_behaviour.py` | Booking rules, pharmacy view/add, clinic-doc search (skin question → `doctors.pdf`) |
| `test_ingestion.py` | Chunking, payload `source` + `text`, re-runs create no duplicates |
| `test_live_agent.py` | The chat checks with the real OpenAI model; skipped unless `OPENAI_API_KEY` is exported |

To include the live model tests (they make paid OpenAI calls):

```bash
OPENAI_API_KEY=... uv run pytest tests/test_live_agent.py
```

## Configuration

Ports, model names, collection name and token lifetime are constants with env
overrides: `MCP_PORT`, `MCP_HOST`, `CHAT_MODEL`, `EMBEDDING_MODEL`,
`QDRANT_COLLECTION`, `QDRANT_URL`, `TOKEN_LIFETIME_SECONDS`, `OAUTH_REDIRECT_URI`,
`*_MCP_URL`.
