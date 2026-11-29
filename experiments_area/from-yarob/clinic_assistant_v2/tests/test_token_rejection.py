"""Every tool on every MCP server refuses a bad token and returns no data."""

import pytest

from common.auth import (
    ALL_SCOPES,
    SCOPE_APPOINTMENTS_READ,
    SCOPE_APPOINTMENTS_WRITE,
    SCOPE_DOCS_READ,
    SCOPE_PHARMACY_READ,
    SCOPE_PHARMACY_WRITE,
    SCOPE_RECORDS_READ,
    UNAUTHORIZED,
)
from tests.conftest import call_tool, make_token, next_weekday

# (server, tool, arguments, scope the tool needs)
TOOLS = [
    ("appointments", "book_appointment",
     {"doctor": "Dr. Omar Al-Balushi", "date": next_weekday("Monday", 5), "time": "08:00"},
     SCOPE_APPOINTMENTS_WRITE),
    ("appointments", "list_my_appointments", {}, SCOPE_APPOINTMENTS_READ),
    ("appointments", "cancel_appointment", {"appointment_id": "whatever"}, SCOPE_APPOINTMENTS_WRITE),
    ("pharmacy", "view_inventory", {}, SCOPE_PHARMACY_READ),
    ("pharmacy", "add_inventory", {"item": "Ibuprofen 200mg", "quantity": 5}, SCOPE_PHARMACY_WRITE),
    ("records", "get_my_medical_records", {}, SCOPE_RECORDS_READ),
    ("records", "get_my_last_medical_record", {}, SCOPE_RECORDS_READ),
    ("knowledge", "search_clinic_docs", {"query": "parking"}, SCOPE_DOCS_READ),
]

BAD_TOKENS = {
    "missing token": lambda scope: None,
    "bad signature": lambda scope: make_token(secret="an-attacker-secret-that-is-long-enough-000"),
    "expired token": lambda scope: make_token(expires_in=-60),
    "missing scope": lambda scope: make_token(scopes=[s for s in ALL_SCOPES if s != scope]),
}


@pytest.mark.parametrize("bad_token", BAD_TOKENS)
@pytest.mark.parametrize(("server", "tool", "arguments", "scope"), TOOLS, ids=[t[1] for t in TOOLS])
async def test_tool_rejects_bad_token(mcp_urls, server, tool, arguments, scope, bad_token):
    result = await call_tool(mcp_urls[server], tool, arguments, BAD_TOKENS[bad_token](scope))
    assert result == UNAUTHORIZED


async def test_rejected_write_changes_nothing(mcp_urls):
    good = make_token()
    before = await call_tool(mcp_urls["pharmacy"], "view_inventory", token=good)

    await call_tool(mcp_urls["pharmacy"], "add_inventory", {"item": "Paracetamol 500mg", "quantity": 999},
                    make_token(expires_in=-60))

    assert await call_tool(mcp_urls["pharmacy"], "view_inventory", token=good) == before
