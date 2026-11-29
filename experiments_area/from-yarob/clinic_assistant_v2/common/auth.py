"""The shared auth contract: JWT claims, scope names and verify_token.

FastAPI creates the token (create_token) after Google sign-in; every MCP
server checks it (verify_token) before a tool touches any data. Both sides
read the same JWT_SECRET, so a token that verifies was issued by our FastAPI
and its claims were not changed on the way (changing a claim breaks the
HS256 signature).

The identity a tool uses is always claims["sub"] (Google's stable user id),
never a value from a tool argument or the chat text.
"""

import logging
import os
import time

import jwt
from fastmcp.server.dependencies import get_http_headers

JWT_ALGORITHM = "HS256"
TOKEN_LIFETIME_SECONDS = int(os.environ.get("TOKEN_LIFETIME_SECONDS", "3600"))
REQUIRED_CLAIMS = ("sub", "email", "scopes", "exp")

SCOPE_APPOINTMENTS_READ = "appointments:read"
SCOPE_APPOINTMENTS_WRITE = "appointments:write"
SCOPE_RECORDS_READ = "records:read"
SCOPE_PHARMACY_READ = "pharmacy:read"
SCOPE_PHARMACY_WRITE = "pharmacy:write"
SCOPE_DOCS_READ = "docs:read"

ALL_SCOPES = [
    SCOPE_APPOINTMENTS_READ,
    SCOPE_APPOINTMENTS_WRITE,
    SCOPE_RECORDS_READ,
    SCOPE_PHARMACY_READ,
    SCOPE_PHARMACY_WRITE,
    SCOPE_DOCS_READ,
]

# The one error every tool returns for any auth problem. It does not say
# *why* (expired? wrong signature?), so a caller learns nothing it could use.
UNAUTHORIZED = {"error": "unauthorized"}

BEARER_SCHEME = "bearer"

logger = logging.getLogger(__name__)


class AuthError(Exception):
    """The token is missing, malformed, expired, wrongly signed or lacks a scope."""


def _jwt_secret() -> str:
    # Read at call time so tests (and a restarted container) can set it.
    secret = os.environ.get("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET is not set")
    return secret


def create_token(sub: str, email: str, scopes: list[str]) -> str:
    """Return a signed JWT with exactly the claims sub, email, scopes and exp."""
    claims = {
        "sub": sub,
        "email": email,
        "scopes": scopes,
        "exp": int(time.time()) + TOKEN_LIFETIME_SECONDS,
    }
    return jwt.encode(claims, _jwt_secret(), algorithm=JWT_ALGORITHM)


def verify_token(token: str | None, required_scope: str | None = None) -> dict:
    """Return the verified claims, or raise AuthError.

    Rejects a missing, malformed, expired or wrongly signed token, a token
    without one of the agreed claims, and (when required_scope is given) a
    token that does not grant that scope.
    """
    if not token:
        raise AuthError("missing token")
    try:
        claims = jwt.decode(
            token,
            _jwt_secret(),
            algorithms=[JWT_ALGORITHM],
            options={"require": list(REQUIRED_CLAIMS)},
        )
    except jwt.PyJWTError as error:
        raise AuthError(f"invalid token: {type(error).__name__}") from error

    if not isinstance(claims["sub"], str) or not claims["sub"]:
        raise AuthError("invalid sub claim")
    if not isinstance(claims["scopes"], list):
        raise AuthError("invalid scopes claim")
    if required_scope is not None and required_scope not in claims["scopes"]:
        raise AuthError(f"missing scope {required_scope}")
    return claims


def bearer_token(authorization_header: str | None) -> str | None:
    """Return the token from an "Authorization: Bearer <jwt>" header value.

    The scheme name is case-insensitive (RFC 6750); the space is required.
    """
    if not authorization_header:
        return None
    scheme, _, token = authorization_header.partition(" ")
    if scheme.lower() != BEARER_SCHEME:
        return None
    return token.strip() or None


def authorize_request(required_scope: str) -> dict | None:
    """Check the Bearer token of the current MCP request.

    Returns the verified claims, or None when the request must be refused.
    Tools call this as their first line:

        claims = authorize_request(SCOPE_RECORDS_READ)
        if claims is None:
            return UNAUTHORIZED
    """
    # FastMCP strips the Authorization header by default (so it is not
    # forwarded by proxies); we ask for it explicitly.
    headers = get_http_headers(include={"authorization"})
    try:
        claims = verify_token(bearer_token(headers.get("authorization")), required_scope)
    except AuthError as error:
        logger.warning("Refused tool call: %s", error)
        return None
    logger.info("Authorized sub=%s scope=%s", claims["sub"], required_scope)
    return claims
