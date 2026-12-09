"""amoCRM connector (REST API v4).

Laboratoriyada mock amoCRM'ga, productionda real akkauntga ulanadi.
Real amoCRM uchun: AMO_BASE_URL=https://<subdomain>.amocrm.ru va
AMO_TOKEN = OAuth 2.0 access token (yoki uzoq muddatli token).
AI modelga CRM'ning to'liq huquqi berilmaydi: faqat shu klassdagi
cheklangan amallar bajariladi.
"""
from __future__ import annotations

import time

import httpx

from app import config


class CRMError(Exception):
    pass


class AmoCRMClient:
    def __init__(self, base_url: str = config.AMO_BASE_URL, token: str = config.AMO_TOKEN):
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    async def _req(self, method: str, path: str, **kw) -> dict:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.request(method, self.base_url + path, headers=self.headers, **kw)
        except httpx.HTTPError as e:
            raise CRMError(f"CRM bilan aloqa yo'q: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise CRMError(f"CRM HTTP {r.status_code}: {r.text[:200]}")
        return r.json() if r.content else {}

    # --- O'qish ------------------------------------------------------------
    async def get_lead(self, lead_id: int) -> dict:
        return await self._req("GET", f"/api/v4/leads/{lead_id}", params={"with": "contacts"})

    async def get_contact(self, contact_id: int) -> dict:
        return await self._req("GET", f"/api/v4/contacts/{contact_id}")

    async def get_lead_full(self, lead_id: int) -> dict:
        """Lead + asosiy kontakt (ism, telefon) + custom field'lar lug'ati."""
        lead = await self.get_lead(lead_id)
        contacts = (lead.get("_embedded") or {}).get("contacts") or []
        contact = await self.get_contact(contacts[0]["id"]) if contacts else {}
        phone = None
        for cf in contact.get("custom_fields_values") or []:
            if cf.get("field_code") == "PHONE" and cf.get("values"):
                phone = cf["values"][0]["value"]
        fields = {}
        for cf in lead.get("custom_fields_values") or []:
            fields[int(cf["field_id"])] = (cf.get("values") or [{}])[0].get("value")
        return {
            "id": lead["id"], "name": contact.get("name") or lead.get("name"), "phone": phone,
            "status_id": lead.get("status_id"), "contact_id": contact.get("id"), "fields": fields,
            "tags": [t["name"] for t in (lead.get("_embedded") or {}).get("tags", [])],
        }

    # --- Yozish ------------------------------------------------------------
    async def update_fields(self, lead_id: int, values: dict[str, str], status_id: int | None = None) -> None:
        body: dict = {"custom_fields_values": [
            {"field_id": config.FIELD_IDS[k], "values": [{"value": v}]} for k, v in values.items() if v is not None
        ]}
        if status_id:
            body["status_id"] = status_id
        await self._req("PATCH", f"/api/v4/leads/{lead_id}", json=body)

    async def add_tags(self, lead_id: int, tags: list[str]) -> None:
        # amoCRM PATCH'da teglar ro'yxati almashtiriladi -> mavjudlariga qo'shamiz
        lead = await self.get_lead(lead_id)
        current = [t["name"] for t in (lead.get("_embedded") or {}).get("tags", [])]
        merged = current + [t for t in tags if t not in current]
        await self._req("PATCH", f"/api/v4/leads/{lead_id}", json={"_embedded": {"tags": [{"name": t} for t in merged]}})

    async def add_note(self, lead_id: int, text: str) -> None:
        await self._req("POST", f"/api/v4/leads/{lead_id}/notes",
                        json=[{"note_type": "common", "params": {"text": text}}])

    async def add_task(self, lead_id: int, text: str, hours: float = 24) -> None:
        await self._req("POST", "/api/v4/tasks", json=[{
            "text": text, "complete_till": int(time.time() + hours * 3600),
            "entity_id": lead_id, "entity_type": "leads", "task_type_id": 1,
        }])

    async def ping(self) -> bool:
        try:
            await self._req("GET", "/api/v4/leads/custom_fields")
            return True
        except CRMError:
            return False
