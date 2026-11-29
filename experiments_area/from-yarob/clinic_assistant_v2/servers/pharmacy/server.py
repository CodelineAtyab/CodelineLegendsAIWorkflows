"""Pharmacy Inventory MCP server (item 2, port 8002).

Tools: view_inventory (scope pharmacy:read), add_inventory (scope pharmacy:write).
The inventory is the clinic's shared stock, not personal data, so it is the
same for every authorized caller; the scope decides who may change it.
"""

import asyncio
import os
from typing import Any

from common.auth import (
    SCOPE_PHARMACY_READ,
    SCOPE_PHARMACY_WRITE,
    UNAUTHORIZED,
    authorize_request,
)
from common.mcp_app import create_server, run_server

PORT = int(os.environ.get("MCP_PORT", "8002"))


def seed_inventory() -> dict[str, dict[str, Any]]:
    """Starting stock, keyed by lower-case item name."""
    items: list[dict[str, Any]] = [
        {"item": "Paracetamol 500mg", "quantity": 120, "unit": "tablets"},
        {"item": "Amoxicillin 250mg", "quantity": 40, "unit": "capsules"},
        {"item": "Cetirizine 10mg", "quantity": 60, "unit": "tablets"},
        {"item": "Hydrocortisone cream 1%", "quantity": 15, "unit": "tubes"},
    ]
    return {item["item"].lower(): item for item in items}


inventory: dict[str, dict[str, Any]] = seed_inventory()
inventory_lock = asyncio.Lock()

mcp = create_server("pharmacy-inventory", "View and restock the clinic pharmacy inventory.")


@mcp.tool
async def view_inventory() -> list[dict] | dict:
    """List every pharmacy item with its quantity and unit."""
    if authorize_request(SCOPE_PHARMACY_READ) is None:
        return UNAUTHORIZED
    return sorted(inventory.values(), key=lambda item: item["item"])


@mcp.tool
async def add_inventory(item: str, quantity: int, unit: str = "units") -> dict:
    """Add stock to an item, creating the item if it is new.

    Args:
        item: Item name, for example "Paracetamol 500mg" (case-insensitive match).
        quantity: How many to add; must be a positive whole number.
        unit: Unit for a new item, for example "tablets". Ignored for existing items.
    """
    if authorize_request(SCOPE_PHARMACY_WRITE) is None:
        return UNAUTHORIZED
    name = item.strip()
    if not name:
        return {"error": "item name is required"}
    if quantity <= 0:
        return {"error": "quantity must be a positive number"}
    async with inventory_lock:
        entry = inventory.setdefault(name.lower(), {"item": name, "quantity": 0, "unit": unit})
        entry["quantity"] += quantity
        return dict(entry)


if __name__ == "__main__":
    run_server(mcp, PORT)
