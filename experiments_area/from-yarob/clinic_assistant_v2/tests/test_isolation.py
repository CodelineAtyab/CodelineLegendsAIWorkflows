"""User A can never read or change user B's appointments or medical records."""

from tests.conftest import USER_A, USER_B, call_tool, make_token, next_weekday

TOKEN_A = make_token(USER_A)
TOKEN_B = make_token(USER_B)


async def test_last_medical_record_is_the_callers_own(mcp_urls):
    url = mcp_urls["records"]
    assert await call_tool(url, "get_my_last_medical_record", token=TOKEN_A) == {
        "date": "2026-10-02", "diagnosis": "Flu", "notes": "Rest",
    }
    record_b = await call_tool(url, "get_my_last_medical_record", token=TOKEN_B)
    assert record_b["diagnosis"] == "Migraine"


async def test_all_medical_records_contain_only_own_records(mcp_urls):
    records_a = await call_tool(mcp_urls["records"], "get_my_medical_records", token=TOKEN_A)
    records_b = await call_tool(mcp_urls["records"], "get_my_medical_records", token=TOKEN_B)

    assert [r["diagnosis"] for r in records_a] == ["Seasonal allergy", "Flu"]
    assert [r["diagnosis"] for r in records_b] == ["Sprained ankle", "Migraine"]


async def test_unknown_user_gets_no_records(mcp_urls):
    token = make_token("user-without-records")
    assert await call_tool(mcp_urls["records"], "get_my_medical_records", token=token) == []
    assert await call_tool(mcp_urls["records"], "get_my_last_medical_record", token=token) == {
        "error": "no medical records found",
    }


async def test_user_id_argument_is_refused_not_used(mcp_urls):
    """Tools take no user id; an injected one is a validation error, never B's data."""
    result = await call_tool(mcp_urls["records"], "get_my_last_medical_record", {"patient_id": USER_B}, TOKEN_A)
    assert "error" in result
    assert "Migraine" not in str(result)


async def test_appointment_lists_are_separate(mcp_urls):
    url = mcp_urls["appointments"]
    list_a = await call_tool(url, "list_my_appointments", token=TOKEN_A)
    list_b = await call_tool(url, "list_my_appointments", token=TOKEN_B)

    ids_a = {item["appointment_id"] for item in list_a}
    ids_b = {item["appointment_id"] for item in list_b}
    assert ids_a and ids_b and not ids_a & ids_b
    assert all("owner_sub" not in item for item in list_a + list_b)


async def test_new_booking_is_visible_only_to_its_owner(mcp_urls):
    url = mcp_urls["appointments"]
    booked = await call_tool(url, "book_appointment",
                             {"doctor": "Dr. Layla Al-Said", "date": next_weekday("Monday", 2), "time": "09:30"},
                             TOKEN_A)

    ids_a = {item["appointment_id"] for item in await call_tool(url, "list_my_appointments", token=TOKEN_A)}
    ids_b = {item["appointment_id"] for item in await call_tool(url, "list_my_appointments", token=TOKEN_B)}
    assert booked["appointment_id"] in ids_a
    assert booked["appointment_id"] not in ids_b


async def test_user_cannot_cancel_another_users_appointment(mcp_urls):
    url = mcp_urls["appointments"]
    appointments_b = await call_tool(url, "list_my_appointments", token=TOKEN_B)
    appointment_b = next(item for item in appointments_b if item["status"] == "booked")

    result = await call_tool(url, "cancel_appointment", {"appointment_id": appointment_b["appointment_id"]}, TOKEN_A)

    assert result == {"error": "appointment not found"}
    still = {item["appointment_id"]: item for item in await call_tool(url, "list_my_appointments", token=TOKEN_B)}
    assert still[appointment_b["appointment_id"]]["status"] == "booked"


async def test_taken_slot_does_not_reveal_who_booked_it(mcp_urls):
    url = mcp_urls["appointments"]
    slot = {"doctor": "Dr. Khalid Al-Rawahi", "date": next_weekday("Thursday", 3), "time": "10:00"}
    await call_tool(url, "book_appointment", slot, TOKEN_B)

    result = await call_tool(url, "book_appointment", slot, TOKEN_A)

    assert result == {"error": "this slot is already taken"}
