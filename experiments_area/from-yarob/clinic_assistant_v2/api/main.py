"""FastAPI (item 6, port 8000): Google sign-in, JWT issuing and the chat API.

GET  /auth/login     -> redirect to Google's consent screen
GET  /auth/callback  -> exchange Google's code for the user's verified sub and
                        email, return our own JWT {sub, email, scopes, exp}
POST /chat           -> "Authorization: Bearer <jwt>" + {"message": "..."};
                        verifies the JWT and runs the agent with it

This service holds the Google OAuth client secret, the JWT_SECRET and the
OpenAI key for the chat model, but no tool secrets: it reaches appointments,
records, pharmacy and clinic docs only through the MCP servers.

Run locally:  uv run uvicorn api.main:app --port 8000
"""

import logging
import os
import secrets
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import RedirectResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langchain_core.messages import HumanMessage
from openai import OpenAIError
from pydantic import BaseModel, Field
from starlette.requests import Request

from api.agent import AgentContext, ClinicAgent, build_default_agent
from common.auth import (
    ALL_SCOPES,
    SCOPE_PHARMACY_WRITE,
    TOKEN_LIFETIME_SECONDS,
    AuthError,
    create_token,
    verify_token,
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_SCOPES = "openid email"
OAUTH_REDIRECT_URI = os.environ.get("OAUTH_REDIRECT_URI", "http://localhost:8000/auth/callback")
STATE_COOKIE = "oauth_state"
STATE_COOKIE_MAX_AGE_SECONDS = 600
GOOGLE_TIMEOUT_SECONDS = 10.0
MAX_MESSAGE_LENGTH = 2000

# Every signed-in patient may use their own appointments and records, read the
# pharmacy stock and the clinic docs. Restocking the pharmacy is for staff:
# only emails listed in STAFF_EMAILS get pharmacy:write.
PATIENT_SCOPES = [scope for scope in ALL_SCOPES if scope != SCOPE_PHARMACY_WRITE]

logger = logging.getLogger(__name__)


def staff_emails() -> set[str]:
    raw = os.environ.get("STAFF_EMAILS", "")
    return {email.strip().lower() for email in raw.split(",") if email.strip()}


def scopes_for(email: str) -> list[str]:
    return ALL_SCOPES if email.lower() in staff_emails() else PATIENT_SCOPES


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class ChatReply(BaseModel):
    reply: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = TOKEN_LIFETIME_SECONDS
    email: str


bearer_scheme = HTTPBearer(auto_error=False)


def create_app(agent: ClinicAgent | None = None, google_http: httpx.AsyncClient | None = None) -> FastAPI:
    """Build the app. Tests pass a fake agent and a mocked Google HTTP client."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.agent = agent or build_default_agent()
        app.state.google_http = google_http or httpx.AsyncClient(timeout=GOOGLE_TIMEOUT_SECONDS)
        yield
        if google_http is None:
            await app.state.google_http.aclose()

    app = FastAPI(title="Clinic Assistant v2", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/auth/login")
    async def login() -> RedirectResponse:
        """Send the browser to Google; `state` protects the callback against CSRF."""
        state = secrets.token_urlsafe(32)
        params = {
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "redirect_uri": OAUTH_REDIRECT_URI,
            "response_type": "code",
            "scope": GOOGLE_SCOPES,
            "state": state,
            "prompt": "select_account",
        }
        response = RedirectResponse(f"{GOOGLE_AUTH_URL}?{urlencode(params)}")
        response.set_cookie(
            STATE_COOKIE, state, max_age=STATE_COOKIE_MAX_AGE_SECONDS, httponly=True, samesite="lax"
        )
        return response

    @app.get("/auth/callback", response_model=TokenResponse)
    async def callback(request: Request, response: Response, code: str | None = None,
                       state: str | None = None, error: str | None = None) -> TokenResponse:
        """Exchange Google's code for the user's verified identity and issue our JWT."""
        if error:
            raise HTTPException(400, f"Google sign-in failed: {error}")
        expected_state = request.cookies.get(STATE_COOKIE)
        if not code or not state or not expected_state or not secrets.compare_digest(state, expected_state):
            raise HTTPException(400, "Invalid sign-in state; start again at /auth/login")

        google = request.app.state.google_http
        try:
            token_response = await google.post(GOOGLE_TOKEN_URL, data={
                "code": code,
                "client_id": os.environ["GOOGLE_CLIENT_ID"],
                "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
                "redirect_uri": OAUTH_REDIRECT_URI,
                "grant_type": "authorization_code",
            })
            if token_response.status_code != 200:
                raise HTTPException(401, "Google rejected the sign-in code")
            google_access_token = token_response.json()["access_token"]

            userinfo_response = await google.get(
                GOOGLE_USERINFO_URL, headers={"Authorization": f"Bearer {google_access_token}"}
            )
        except httpx.HTTPError as network_error:
            logger.error("Google request failed: %s", network_error)
            raise HTTPException(502, "Could not reach Google; try signing in again") from None
        if userinfo_response.status_code != 200:
            raise HTTPException(401, "Could not read the Google profile")
        userinfo = userinfo_response.json()
        if not userinfo.get("email_verified"):
            raise HTTPException(403, "Google account email is not verified")

        # sub, not email, is the user key: an email can change, sub never does.
        email = userinfo["email"]
        token = create_token(sub=userinfo["sub"], email=email, scopes=scopes_for(email))
        response.delete_cookie(STATE_COOKIE)
        return TokenResponse(access_token=token, email=email)

    def current_token(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    ) -> tuple[str, dict]:
        if credentials is None:
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
        try:
            claims = verify_token(credentials.credentials)
        except AuthError:
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"}) from None
        return credentials.credentials, claims

    @app.post("/chat", response_model=ChatReply)
    async def chat(body: ChatRequest, request: Request,
                   auth: Annotated[tuple[str, dict], Depends(current_token)]) -> ChatReply:
        """Run the agent for the signed-in user; the identity comes only from the JWT."""
        token, claims = auth
        try:
            result = await request.app.state.agent.ainvoke(
                {"messages": [HumanMessage(body.message)]},
                config={"configurable": {"thread_id": claims["sub"]}},
                context=AgentContext(access_token=token),
            )
        except OpenAIError as error:
            logger.error("Chat model call failed: %s", error)
            raise HTTPException(503, "The assistant is temporarily unavailable") from None
        return ChatReply(reply=result["messages"][-1].content)

    return app


app = create_app()
