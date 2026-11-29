"""Appointments MCP server (item 1, port 8001).

Tools: book_appointment, list_my_appointments, cancel_appointment.
None of them takes a user id: the patient is always the `sub` of the verified
Bearer JWT, so one user can never book, see or cancel for another.

Data lives in memory (seeded for two test users) and resets on restart.
"""

import asyncio
import datetime
import os
import re
import uuid

from common.auth import (
    SCOPE_APPOINTMENTS_READ,
    SCOPE_APPOINTMENTS_WRITE,
    UNAUTHORIZED,
    authorize_request,
)
from common.mcp_app import create_server, run_server

PORT = int(os.environ.get("MCP_PORT", "8001"))
# "Today" and "in the past" are judged in the clinic's own time zone, not the
# server's (a container usually runs on UTC). Oman has no daylight saving.
CLINIC_TIMEZONE = datetime.timezone(datetime.timedelta(hours=4), "Asia/Muscat")
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
TIME_PATTERN = re.compile(r"\d{2}:\d{2}")

# Same doctors and working days as the doctors PDF in ingestion/pdfs.
DOCTORS = {
    "Dr. Sara Al-Harthy": {"speciality": "Dermatology", "days": {"Sunday", "Tuesday"}},
    "Dr. Omar Al-Balushi": {
        "speciality": "General Practice",
        "days": {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"},
    },
    "Dr. Layla Al-Said": {"speciality": "Pediatrics", "days": {"Monday", "Wednesday"}},
    "Dr. Khalid Al-Rawahi": {"speciality": "Cardiology", "days": {"Tuesday", "Thursday"}},
}

STATUS_BOOKED = "booked"
STATUS_CANCELLED = "cancelled"


def _appointment(owner_sub: str, doctor: str, day: str, time: str) -> dict:
    return {
        "appointment_id": uuid.uuid4().hex[:8],
        "owner_sub": owner_sub,
        "doctor": doctor,
        "speciality": DOCTORS[doctor]["speciality"],
        "date": day,
        "time": time,
        "status": STATUS_BOOKED,
    }


def seed_appointments() -> dict[str, dict]:
    """Two test users with clearly different appointments."""
    seeded = [
        _appointment("user-a", "Dr. Sara Al-Harthy", "2027-01-05", "10:00"),
        _appointment("user-b", "Dr. Khalid Al-Rawahi", "2027-01-07", "11:30"),
    ]
    return {item["appointment_id"]: item for item in seeded}


appointments: dict[str, dict] = seed_appointments()
booking_lock = asyncio.Lock()


def public_view(appointment: dict) -> dict:
    """What the patient sees: everything except the internal owner id."""
    return {key: value for key, value in appointment.items() if key != "owner_sub"}


def validate_slot(doctor: str, day: str, time: str) -> str | None:
    """Return an error message, or None if the slot can be booked."""
    if doctor not in DOCTORS:
        return f"unknown doctor; choose one of: {', '.join(DOCTORS)}"
    format_error = "date must be YYYY-MM-DD and time must be HH:MM"
    if not (DATE_PATTERN.fullmatch(day) and TIME_PATTERN.fullmatch(time)):
        return format_error
    try:
        visit_date = datetime.date.fromisoformat(day)
        datetime.time.fromisoformat(time)
    except ValueError:
        return format_error
    if visit_date < datetime.datetime.now(CLINIC_TIMEZONE).date():
        return "date is in the past"
    weekday = visit_date.strftime("%A")
    if weekday not in DOCTORS[doctor]["days"]:
        return f"{doctor} does not work on {weekday}s"
    for existing in appointments.values():
        if (existing["status"] == STATUS_BOOKED and existing["doctor"] == doctor
                and existing["date"] == day and existing["time"] == time):
            # Do not reveal who holds the slot.
            return "this slot is already taken"
    return None


mcp = create_server(
    "appointments",
    "Book, list and cancel clinic appointments for the signed-in patient.",
)


@mcp.tool
async def book_appointment(doctor: str, date: str, time: str) -> dict:
    """Book an appointment for the signed-in patient.

    Args:
        doctor: Full doctor name, for example "Dr. Sara Al-Harthy".
        date: Visit date as YYYY-MM-DD.
        time: Visit time as HH:MM (24-hour clock).
    """
    claims = authorize_request(SCOPE_APPOINTMENTS_WRITE)
    if claims is None:
        return UNAUTHORIZED
    async with booking_lock:
        error = validate_slot(doctor, date, time)
        if error:
            return {"error": error}
        appointment = _appointment(claims["sub"], doctor, date, time)
        appointments[appointment["appointment_id"]] = appointment
    return public_view(appointment)


@mcp.tool
async def list_my_appointments() -> list[dict] | dict:
    """List the signed-in patient's appointments (booked and cancelled)."""
    claims = authorize_request(SCOPE_APPOINTMENTS_READ)
    if claims is None:
        return UNAUTHORIZED
    own = [item for item in appointments.values() if item["owner_sub"] == claims["sub"]]
    return [public_view(item) for item in sorted(own, key=lambda item: (item["date"], item["time"]))]


@mcp.tool
async def cancel_appointment(appointment_id: str) -> dict:
    """Cancel one of the signed-in patient's own appointments.

    Args:
        appointment_id: The id returned by book_appointment or list_my_appointments.
    """
    claims = authorize_request(SCOPE_APPOINTMENTS_WRITE)
    if claims is None:
        return UNAUTHORIZED
    appointment = appointments.get(appointment_id)
    # Someone else's appointment gets the same answer as a missing one, so
    # ids of other patients cannot be discovered by guessing.
    if appointment is None or appointment["owner_sub"] != claims["sub"]:
        return {"error": "appointment not found"}
    if appointment["status"] == STATUS_CANCELLED:
        return {"error": "appointment is already cancelled"}
    appointment["status"] = STATUS_CANCELLED
    return public_view(appointment)


if __name__ == "__main__":
    run_server(mcp, PORT)
