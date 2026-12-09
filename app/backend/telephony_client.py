"""Telephony Gateway: ATS (3CX / Asterisk / SIP provayder) bilan aloqa.

Laboratoriyada mock 3CX'ga ulanadi. Real ATS'ga o'tganda faqat shu fayl
(va config'dagi PBX_BASE_URL / PBX_API_KEY) moslashtiriladi.
"""
from __future__ import annotations

import httpx

from app import config


class TelephonyError(Exception):
    pass


class TelephonyClient:
    def __init__(self, base_url: str = config.PBX_BASE_URL, api_key: str = config.PBX_API_KEY):
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-Api-Key": api_key}

    async def make_call(self, to: str, call_ref: str) -> str:
        body = {"to": to, "caller_id": config.CALLER_ID, "call_ref": call_ref,
                "callback_url": f"{config.BACKEND_URL}/telephony/events"}
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.post(f"{self.base_url}/api/calls", json=body, headers=self.headers)
        except httpx.HTTPError as e:
            raise TelephonyError(f"ATS bilan aloqa yo'q: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise TelephonyError(f"ATS HTTP {r.status_code}: {r.text[:200]}")
        return r.json()["call_id"]

    async def ping(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                r = await client.get(f"{self.base_url}/ui/api/state")
            return r.status_code == 200
        except httpx.HTTPError:
            return False
