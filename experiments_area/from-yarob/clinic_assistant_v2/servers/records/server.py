"""Medical Records MCP server (item 3, port 8003).

Tools: get_my_medical_records, get_my_last_medical_record.
Read-only. The patient is always the `sub` of the verified Bearer JWT.
"""

import os

from common.auth import SCOPE_RECORDS_READ, UNAUTHORIZED, authorize_request
from common.mcp_app import create_server, run_server

PORT = int(os.environ.get("MCP_PORT", "8003"))

# Seeded so the two users' *last* records are clearly different (the
# "no ID question" test relies on that).
MEDICAL_RECORDS: dict[str, list[dict]] = {
    "user-a": [
        {"date": "2026-03-14", "diagnosis": "Seasonal allergy", "notes": "Antihistamine for 2 weeks"},
        {"date": "2026-10-02", "diagnosis": "Flu", "notes": "Rest"},
    ],
    "user-b": [
        {"date": "2026-05-20", "diagnosis": "Sprained ankle", "notes": "Ice and compression"},
        {"date": "2026-09-11", "diagnosis": "Migraine", "notes": "Hydration, follow-up in 1 month"},
    ],
}

mcp = create_server("medical-records", "Read the signed-in patient's own medical records.")


def records_for(sub: str) -> list[dict]:
    """Return the user's records, oldest first."""
    return sorted(MEDICAL_RECORDS.get(sub, []), key=lambda record: record["date"])


@mcp.tool
async def get_my_medical_records() -> list[dict] | dict:
    """Return all medical records of the signed-in patient, oldest first."""
    claims = authorize_request(SCOPE_RECORDS_READ)
    if claims is None:
        return UNAUTHORIZED
    return records_for(claims["sub"])


@mcp.tool
async def get_my_last_medical_record() -> dict:
    """Return the most recent medical record of the signed-in patient."""
    claims = authorize_request(SCOPE_RECORDS_READ)
    if claims is None:
        return UNAUTHORIZED
    records = records_for(claims["sub"])
    if not records:
        return {"error": "no medical records found"}
    return records[-1]


if __name__ == "__main__":
    run_server(mcp, PORT)
