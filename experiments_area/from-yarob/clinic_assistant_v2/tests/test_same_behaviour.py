"""Booking, pharmacy and clinic-doc tools give the same results as before the refactor."""

from datetime import datetime, timedelta

from common.auth import ALL_SCOPES, SCOPE_PHARMACY_WRITE, UNAUTHORIZED
from servers.appointments.server import CLINIC_TIMEZONE
from tests.conftest import USER_A, call_tool, make_token, next_weekday

TOKEN = make_token(USER_A)


async def test_book_and_cancel_appointment(mcp_urls):
    url = mcp_urls["appointments"]
    day = next_weekday("Sunday", 2)

    booked = await call_tool(url, "book_appointment", {"doctor": "Dr. Sara Al-Harthy", "date": day, "time": "11:00"}, TOKEN)
    assert booked["doctor"] == "Dr. Sara Al-Harthy"
    assert booked["speciality"] == "Dermatology"
    assert (booked["date"], booked["time"], booked["status"]) == (day, "11:00", "booked")

    cancelled = await call_tool(url, "cancel_appointment", {"appointment_id": booked["appointment_id"]}, TOKEN)
    assert cancelled["status"] == "cancelled"
    again = await call_tool(url, "cancel_appointment", {"appointment_id": booked["appointment_id"]}, TOKEN)
    assert again == {"error": "appointment is already cancelled"}


async def test_cancelled_slot_can_be_booked_again(mcp_urls):
    url = mcp_urls["appointments"]
    slot = {"doctor": "Dr. Omar Al-Balushi", "date": next_weekday("Wednesday", 2), "time": "14:00"}
    first = await call_tool(url, "book_appointment", slot, TOKEN)
    await call_tool(url, "cancel_appointment", {"appointment_id": first["appointment_id"]}, TOKEN)

    second = await call_tool(url, "book_appointment", slot, TOKEN)

    assert second["status"] == "booked"


async def test_booking_validation_errors(mcp_urls):
    url = mcp_urls["appointments"]
    yesterday = (datetime.now(CLINIC_TIMEZONE).date() - timedelta(days=1)).isoformat()
    cases = [
        ({"doctor": "Dr. Nobody", "date": next_weekday("Sunday"), "time": "10:00"}, "unknown doctor"),
        ({"doctor": "Dr. Sara Al-Harthy", "date": "05/01/2027", "time": "10:00"}, "YYYY-MM-DD"),
        ({"doctor": "Dr. Sara Al-Harthy", "date": next_weekday("Sunday"), "time": "10am"}, "HH:MM"),
        ({"doctor": "Dr. Sara Al-Harthy", "date": next_weekday("Monday"), "time": "10:00"}, "does not work on Mondays"),
        ({"doctor": "Dr. Omar Al-Balushi", "date": yesterday, "time": "10:00"}, "in the past"),
    ]
    for arguments, expected in cases:
        result = await call_tool(url, "book_appointment", arguments, TOKEN)
        assert expected in result["error"], arguments


async def test_view_inventory_returns_seeded_stock(mcp_urls):
    inventory = await call_tool(mcp_urls["pharmacy"], "view_inventory", token=TOKEN)

    by_name = {item["item"]: item for item in inventory}
    assert by_name["Amoxicillin 250mg"] == {"item": "Amoxicillin 250mg", "quantity": 40, "unit": "capsules"}
    assert {"Paracetamol 500mg", "Cetirizine 10mg", "Hydrocortisone cream 1%"} <= set(by_name)


async def test_add_inventory_to_existing_and_new_items(mcp_urls):
    url = mcp_urls["pharmacy"]
    before = {item["item"]: item["quantity"] for item in await call_tool(url, "view_inventory", token=TOKEN)}

    updated = await call_tool(url, "add_inventory", {"item": "cetirizine 10MG", "quantity": 10}, TOKEN)
    created = await call_tool(url, "add_inventory", {"item": "Oral rehydration salts", "quantity": 25, "unit": "sachets"}, TOKEN)

    assert updated == {"item": "Cetirizine 10mg", "quantity": before["Cetirizine 10mg"] + 10, "unit": "tablets"}
    assert created == {"item": "Oral rehydration salts", "quantity": 25, "unit": "sachets"}
    after = {item["item"]: item["quantity"] for item in await call_tool(url, "view_inventory", token=TOKEN)}
    assert after["Oral rehydration salts"] == 25


async def test_add_inventory_rejects_bad_quantities(mcp_urls):
    for quantity in (0, -5):
        result = await call_tool(mcp_urls["pharmacy"], "add_inventory", {"item": "Paracetamol 500mg", "quantity": quantity}, TOKEN)
        assert result == {"error": "quantity must be a positive number"}


async def test_patient_token_can_view_but_not_restock(mcp_urls):
    patient = make_token(USER_A, scopes=[s for s in ALL_SCOPES if s != SCOPE_PHARMACY_WRITE])

    assert isinstance(await call_tool(mcp_urls["pharmacy"], "view_inventory", token=patient), list)
    result = await call_tool(mcp_urls["pharmacy"], "add_inventory", {"item": "Paracetamol 500mg", "quantity": 1}, patient)
    assert result == UNAUTHORIZED


async def test_search_clinic_docs_finds_the_skin_doctor(mcp_urls):
    results = await call_tool(mcp_urls["knowledge"], "search_clinic_docs", {"query": "Which doctor sees skin problems?"}, TOKEN)

    assert len(results) == 3
    assert set(results[0]) == {"text", "source", "score"}
    assert results[0]["source"] == "doctors.pdf"
    assert "Dermatology" in results[0]["text"]
    assert [r["score"] for r in results] == sorted((r["score"] for r in results), reverse=True)


async def test_search_clinic_docs_uses_other_pdfs_too(mcp_urls):
    url = mcp_urls["knowledge"]
    parking = await call_tool(url, "search_clinic_docs", {"query": "Where can I park my car? parking", "top_k": 1}, TOKEN)
    cancel = await call_tool(url, "search_clinic_docs", {"query": "How do I cancel an appointment? cancellation", "top_k": 1}, TOKEN)

    assert parking[0]["source"] == "facilities.pdf"
    assert cancel[0]["source"] == "policies.pdf"


async def test_search_clinic_docs_validates_input(mcp_urls):
    url = mcp_urls["knowledge"]
    assert await call_tool(url, "search_clinic_docs", {"query": "   "}, TOKEN) == {"error": "query must not be empty"}
    result = await call_tool(url, "search_clinic_docs", {"query": "parking", "top_k": 50}, TOKEN)
    assert result == {"error": "top_k must be between 1 and 10"}
