"""Read account credit balances from Exotel."""
import asyncio
import os
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import httpx

HOSTS = {"api.exotel.com", "api.in.exotel.com"}


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Invalid amount")
    return number


async def list_numbers(client, base, auth):
    numbers = {}
    page = 1
    while True:
        response = await client.get(
            base, auth=auth, params={"Page": page, "PageSize": 100},
        )
        response.raise_for_status()
        payload = response.json()
        items = payload.get("incoming_phone_numbers")
        if items is None:
            items = payload.get("response", payload.get("IncomingPhoneNumbers"))
        if not isinstance(items, list):
            raise ValueError("Invalid ExoPhone list")
        if not items:
            return list(numbers)

        previous_count = len(numbers)
        for item in items:
            data = item.get("data", item)
            number = data.get("phone_number") or data.get("PhoneNumber")
            if not isinstance(number, str) or not number:
                raise ValueError("Invalid ExoPhone number")
            numbers[number] = None
        if len(numbers) == previous_count:
            raise ValueError("ExoPhone pagination did not advance")
        # Exotel can supply a next URI even on a short final page.
        if "incoming_phone_numbers" in payload and len(items) < int(payload.get("page_size", 100)):
            return list(numbers)
        metadata = payload.get("metadata") or payload.get("Metadata") or payload
        for field in ("next_page_uri", "NextPageUri"):
            if field in metadata and not metadata[field]:
                return list(numbers)
        page += 1


async def load_numbers(client, host, sid, auth, row):
    url = f"https://{host}/v2_beta/Accounts/{quote(sid, safe='')}/IncomingPhoneNumbers"
    try:
        row["phones"] = await asyncio.wait_for(list_numbers(client, url, auth), timeout=20)
        row["phones_status"] = "No ExoPhones assigned"
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, asyncio.TimeoutError):
        row["phones_status"] = "ExoPhones unavailable"


async def connection(client, slot):
    prefix = f"EXOTEL_{slot}_"
    sid = os.getenv(prefix + "ACCOUNT_SID", "").strip()
    name = os.getenv(prefix + "CLIENT_NAME", "").strip()
    if not (sid or name):
        return None

    row = {"name": name or f"Account {slot}", "phones": [],
           "phones_status": "Setup required",
           "currency": os.getenv(prefix + "CURRENCY", "INR"),
           "threshold": None, "balance": None, "status": "Setup required"}
    key = os.getenv(prefix + "API_KEY")
    token = os.getenv(prefix + "API_TOKEN")
    host = os.getenv(prefix + "API_HOST", "api.in.exotel.com")
    try:
        threshold = amount(os.getenv(prefix + "RENTAL_AMOUNT"))
        if threshold >= 0:
            row["threshold"] = str(threshold)
    except (InvalidOperation, ValueError):
        pass
    if not (sid and key and token and host in HOSTS):
        return row

    auth = (key, token)
    await asyncio.gather(
        load_balance(client, host, sid, auth, row),
        load_numbers(client, host, sid, auth, row),
    )
    return row


async def load_balance(client, host, sid, auth, row):
    try:
        response = await client.get(
            f"https://{host}/v1/Accounts/{quote(sid, safe='')}/Balance.json",
            auth=auth,
        )
        response.raise_for_status()
        payload = response.json()
        currency = row["currency"]
        balance = payload["Balance"]
        if isinstance(balance, dict):
            row["currency"] = balance.get("Currency") or row["currency"]
            balance = balance.get("Amount", balance.get("Balance"))
        else:
            row["currency"] = payload.get("Currency") or row["currency"]
        if row["currency"] != currency:
            row["status"] = "Currency mismatch"
            return
        balance = amount(balance)
        row["balance"] = str(balance)
        threshold = row["threshold"]
        if balance < 0:
            row["status"] = "Negative balance"
        elif threshold is None:
            row["status"] = "Set rental threshold"
        else:
            row["status"] = "Low balance" if balance <= amount(threshold) else "OK"
    except (httpx.HTTPError, KeyError, TypeError, ValueError, InvalidOperation):
        row["status"] = "Balance unavailable"


async def connections():
    async with httpx.AsyncClient(timeout=8) as client:
        rows = await asyncio.gather(*(connection(client, slot) for slot in range(1, 7)))
    return [row for row in rows if row is not None]
