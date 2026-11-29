"""verify_token / create_token: the shared contract every server relies on."""

import time

import jwt
import pytest

from common.auth import (
    ALL_SCOPES,
    JWT_ALGORITHM,
    SCOPE_RECORDS_READ,
    TOKEN_LIFETIME_SECONDS,
    AuthError,
    bearer_token,
    create_token,
    verify_token,
)
from tests.conftest import TEST_JWT_SECRET, USER_A, make_token


def test_created_token_has_exactly_the_agreed_claims():
    token = create_token(sub=USER_A, email="a@example.com", scopes=ALL_SCOPES)

    assert jwt.get_unverified_header(token)["alg"] == "HS256"
    claims = jwt.decode(token, TEST_JWT_SECRET, algorithms=[JWT_ALGORITHM])
    assert set(claims) == {"sub", "email", "scopes", "exp"}
    assert claims["sub"] == USER_A
    assert claims["email"] == "a@example.com"
    assert claims["scopes"] == ALL_SCOPES


def test_created_token_expires_after_one_hour():
    token = create_token(sub=USER_A, email="a@example.com", scopes=[])
    claims = jwt.decode(token, TEST_JWT_SECRET, algorithms=[JWT_ALGORITHM])

    assert TOKEN_LIFETIME_SECONDS == 3600
    assert abs(claims["exp"] - (time.time() + 3600)) < 5


def test_valid_token_with_required_scope_returns_claims():
    claims = verify_token(make_token(scopes=[SCOPE_RECORDS_READ]), SCOPE_RECORDS_READ)
    assert claims["sub"] == USER_A


@pytest.mark.parametrize(
    ("case", "token"),
    [
        ("missing", None),
        ("empty", ""),
        ("malformed", "not-a-jwt"),
        ("expired", make_token(expires_in=-10)),
        ("bad signature", make_token(secret="some-other-secret-with-enough-length-0000")),
        ("missing scope", make_token(scopes=["docs:read"])),
    ],
)
def test_invalid_tokens_are_rejected(case, token):
    with pytest.raises(AuthError):
        verify_token(token, SCOPE_RECORDS_READ)


def test_token_without_an_agreed_claim_is_rejected():
    token = jwt.encode({"sub": USER_A, "scopes": [], "exp": int(time.time()) + 60},
                       TEST_JWT_SECRET, algorithm=JWT_ALGORITHM)
    with pytest.raises(AuthError):
        verify_token(token)


def test_token_signed_with_another_algorithm_is_rejected():
    token = jwt.encode({"sub": USER_A, "email": "a@x", "scopes": [], "exp": int(time.time()) + 60},
                       TEST_JWT_SECRET, algorithm="HS512")
    with pytest.raises(AuthError):
        verify_token(token)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("Bearer abc.def.ghi", "abc.def.ghi"),
        ("bearer abc", "abc"),
        ("Bearerabc", None),
        ("Basic abc", None),
        ("Bearer ", None),
        (None, None),
    ],
)
def test_bearer_token_parsing(header, expected):
    assert bearer_token(header) == expected
