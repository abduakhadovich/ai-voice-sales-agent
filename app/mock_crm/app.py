"""MOCK amoCRM (laboratoriya uchun soxta amoCRM).

Real amoCRM REST API v4 ning kerakli qismini taqlid qiladi:
  GET   /api/v4/leads/{id}?with=contacts
  PATCH /api/v4/leads/{id}
  GET   /api/v4/contacts/{id}
  POST  /api/v4/leads/{id}/notes
  POST  /api/v4/tasks
  GET   /api/v4/leads/custom_fields
Webhook'ni ham amoCRM formatida (x-www-form-urlencoded) yuboradi:
  leads[add][0][id]=1001&leads[add][0][status_id]=101 ...

Backend real amoCRM bilan ham xuddi shu kod orqali ishlaydi - faqat
AMO_BASE_URL va AMO_TOKEN o'zgaradi.
"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import config
from app.common.db import Database, dumps, loads, now_iso

log = logging.getLogger("mock_crm")
HERE = config.ROOT / "app" / "mock_crm"
STATIC = config.ROOT / "app" / "web" / "static"

PIPELINE_ID = 7001
STATUSES = {
    101: "Yangi lead",
    102: "AI bilan aloqa qilindi",
    103: "Operator bilan ishlash",
    104: "Konsultatsiya belgilandi",
    142: "Muvaffaqiyatli (shartnoma)",
    143: "Yopilgan / rad etilgan",
}
CUSTOM_FIELDS = [
    {"id": config.FIELD_IDS["ai_call_status"], "name": "AI call status", "code": "AI_CALL_STATUS"},
    {"id": config.FIELD_IDS["preferred_language"], "name": "Preferred language", "code": "PREF_LANG"},
    {"id": config.FIELD_IDS["target_country"], "name": "Target country", "code": "TARGET_COUNTRY"},
    {"id": config.FIELD_IDS["work_direction"], "name": "Work direction", "code": "WORK_DIRECTION"},
    {"id": config.FIELD_IDS["experience"], "name": "Experience", "code": "EXPERIENCE"},
    {"id": config.FIELD_IDS["ai_qualification"], "name": "AI qualification", "code": "AI_QUALIFICATION"},
    {"id": config.FIELD_IDS["next_action"], "name": "Next action", "code": "NEXT_ACTION"},
    {"id": config.FIELD_IDS["consent_basis"], "name": "Consent / contact basis", "code": "CONSENT"},
]
FIELD_NAMES = {f["id"]: f["name"] for f in CUSTOM_FIELDS}

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, status_id INTEGER, pipeline_id INTEGER,
    contact_id INTEGER, source TEXT, custom_fields TEXT, tags TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER, note_type TEXT, text TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER, text TEXT, complete_till INTEGER,
    task_type_id INTEGER, is_completed INTEGER DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS webhook_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, event TEXT, result TEXT, created_at TEXT);
"""

db = Database(config.VAR_DIR / "mock_crm.db", SCHEMA)
if not db.one("SELECT id FROM leads LIMIT 1"):
    # Lead ID'lar real amoCRM'dagidek katta sondan boshlansin
    db.execute("INSERT OR REPLACE INTO sqlite_sequence(name, seq) VALUES ('leads', 1000)")
    db.execute("INSERT OR REPLACE INTO sqlite_sequence(name, seq) VALUES ('contacts', 5000)")

app = FastAPI(title="MOCK amoCRM (laboratoriya)")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# --- Avtorizatsiya (OAuth access token o'rnida Bearer token) ---------------
def require_token(authorization: str = Header(default="")) -> None:
    if authorization != f"Bearer {config.AMO_TOKEN}":
        raise HTTPException(status_code=401, detail="Unauthorized: noto'g'ri token")


# --- Yordamchilar ----------------------------------------------------------
def _lead_json(row: dict) -> dict:
    fields = loads(row["custom_fields"], {})
    return {
        "id": row["id"],
        "name": row["name"],
        "status_id": row["status_id"],
        "pipeline_id": row["pipeline_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "custom_fields_values": [
            {"field_id": int(fid), "field_name": FIELD_NAMES.get(int(fid), fid), "values": [{"value": v}]}
            for fid, v in fields.items()
        ] or None,
        "_embedded": {
            "tags": [{"name": t} for t in loads(row["tags"], [])],
            "contacts": [{"id": row["contact_id"], "is_main": True}],
        },
    }


def _get_lead_row(lead_id: int) -> dict:
    row = db.one("SELECT * FROM leads WHERE id=?", (lead_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Lead topilmadi")
    return row


async def _send_webhook(event: str, lead: dict, old_status: int | None = None) -> None:
    """amoCRM formatidagi webhook (form-urlencoded), 3 marta qayta urinish bilan."""
    data = {
        f"leads[{event}][0][id]": str(lead["id"]),
        f"leads[{event}][0][status_id]": str(lead["status_id"]),
        f"leads[{event}][0][pipeline_id]": str(lead["pipeline_id"]),
        "account[subdomain]": "lab",
        "account[id]": "1",
    }
    if old_status is not None:
        data[f"leads[{event}][0][old_status_id]"] = str(old_status)
    url = f"{config.BACKEND_URL}/webhooks/amocrm?secret={config.WEBHOOK_SECRET}"
    result = "failed"
    for attempt in range(1, 4):
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.post(url, data=data)
            result = f"HTTP {r.status_code}"
            if r.status_code < 500:
                break
        except httpx.HTTPError as e:
            result = f"xato: {e.__class__.__name__}"
        await asyncio.sleep(2 * attempt)
    db.execute("INSERT INTO webhook_log(lead_id, event, result, created_at) VALUES (?,?,?,?)",
               (lead["id"], event, result, now_iso()))


# --- amoCRM API v4 (taqlid) -----------------------------------------------
@app.get("/api/v4/leads/custom_fields", dependencies=[Depends(require_token)])
def custom_fields():
    return {"_embedded": {"custom_fields": CUSTOM_FIELDS}}


@app.get("/api/v4/leads/{lead_id}", dependencies=[Depends(require_token)])
def get_lead(lead_id: int):
    return _lead_json(_get_lead_row(lead_id))


@app.patch("/api/v4/leads/{lead_id}", dependencies=[Depends(require_token)])
def patch_lead(lead_id: int, body: dict):
    row = _get_lead_row(lead_id)
    fields = loads(row["custom_fields"], {})
    for cf in body.get("custom_fields_values") or []:
        values = cf.get("values") or []
        fields[str(cf["field_id"])] = values[0]["value"] if values else None
    tags = loads(row["tags"], [])
    if "_embedded" in body and "tags" in body["_embedded"]:
        tags = [t["name"] for t in body["_embedded"]["tags"]]  # amoCRM: ro'yxat almashtiriladi
    status_id = body.get("status_id", row["status_id"])
    db.execute("UPDATE leads SET custom_fields=?, tags=?, status_id=?, updated_at=? WHERE id=?",
               (dumps(fields), dumps(tags), status_id, now_iso(), lead_id))
    return {"id": lead_id, "updated_at": int(time.time())}


@app.get("/api/v4/contacts/{contact_id}", dependencies=[Depends(require_token)])
def get_contact(contact_id: int):
    row = db.one("SELECT * FROM contacts WHERE id=?", (contact_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Kontakt topilmadi")
    return {
        "id": row["id"],
        "name": row["name"],
        "custom_fields_values": [
            {"field_code": "PHONE", "values": [{"value": row["phone"], "enum_code": "WORK"}]}
        ],
    }


@app.post("/api/v4/leads/{lead_id}/notes", dependencies=[Depends(require_token)])
def add_notes(lead_id: int, body: list[dict]):
    _get_lead_row(lead_id)
    ids = []
    for n in body:
        ids.append(db.execute(
            "INSERT INTO notes(entity_id, note_type, text, created_at) VALUES (?,?,?,?)",
            (lead_id, n.get("note_type", "common"), (n.get("params") or {}).get("text", ""), now_iso())))
    return {"_embedded": {"notes": [{"id": i, "entity_id": lead_id} for i in ids]}}


@app.post("/api/v4/tasks", dependencies=[Depends(require_token)])
def add_tasks(body: list[dict]):
    ids = []
    for t in body:
        _get_lead_row(int(t["entity_id"]))
        ids.append(db.execute(
            "INSERT INTO tasks(entity_id, text, complete_till, task_type_id, created_at) VALUES (?,?,?,?,?)",
            (int(t["entity_id"]), t.get("text", ""), int(t.get("complete_till", time.time() + 86400)),
             int(t.get("task_type_id", 1)), now_iso())))
    return {"_embedded": {"tasks": [{"id": i} for i in ids]}}


# --- Laboratoriya UI uchun ichki API (real amoCRM'da bu interfeys) ----------
class NewLead(BaseModel):
    name: str
    phone: str
    source: str = "Landing forma"
    preferred_language: str = "uz"
    consent: bool = True
    status_id: int = 101


@app.get("/")
def ui_page():
    return FileResponse(HERE / "crm.html")


@app.get("/ui/api/meta")
def ui_meta():
    return {"statuses": STATUSES, "fields": CUSTOM_FIELDS}


@app.get("/ui/api/leads")
def ui_leads():
    leads = db.all("SELECT * FROM leads ORDER BY id DESC LIMIT 100")
    out = []
    for row in leads:
        contact = db.one("SELECT * FROM contacts WHERE id=?", (row["contact_id"],)) or {}
        fields = loads(row["custom_fields"], {})
        out.append({
            "id": row["id"], "name": row["name"], "phone": contact.get("phone"),
            "status_id": row["status_id"], "status": STATUSES.get(row["status_id"], row["status_id"]),
            "source": row["source"], "created_at": row["created_at"], "updated_at": row["updated_at"],
            "fields": {FIELD_NAMES.get(int(k), k): v for k, v in fields.items()},
            "tags": loads(row["tags"], []),
            "notes": db.all("SELECT * FROM notes WHERE entity_id=? ORDER BY id DESC", (row["id"],)),
            "tasks": db.all("SELECT * FROM tasks WHERE entity_id=? ORDER BY id DESC", (row["id"],)),
            "webhooks": db.all("SELECT * FROM webhook_log WHERE lead_id=? ORDER BY id DESC", (row["id"],)),
        })
    return out


@app.post("/ui/api/leads")
async def ui_create_lead(body: NewLead, request: Request):
    ts = now_iso()
    contact_id = db.execute("INSERT INTO contacts(name, phone, created_at) VALUES (?,?,?)",
                            (body.name, body.phone, ts))
    fields = {str(config.FIELD_IDS["preferred_language"]): body.preferred_language}
    if body.consent:
        fields[str(config.FIELD_IDS["consent_basis"])] = f"{body.source}: aloqa uchun rozilik belgilangan ({ts})"
    lead_id = db.execute(
        "INSERT INTO leads(name, status_id, pipeline_id, contact_id, source, custom_fields, tags, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (f"{body.name} - chet elda ish", body.status_id, PIPELINE_ID, contact_id, body.source,
         dumps(fields), dumps(["marketing"]), ts, ts))
    lead = _get_lead_row(lead_id)
    asyncio.create_task(_send_webhook("add", lead))
    return {"id": lead_id}


@app.post("/ui/api/leads/{lead_id}/status")
async def ui_change_status(lead_id: int, body: dict):
    row = _get_lead_row(lead_id)
    old = row["status_id"]
    db.execute("UPDATE leads SET status_id=?, updated_at=? WHERE id=?", (int(body["status_id"]), now_iso(), lead_id))
    asyncio.create_task(_send_webhook("status", _get_lead_row(lead_id), old_status=old))
    return {"ok": True}


@app.post("/ui/api/tasks/{task_id}/complete")
def ui_complete_task(task_id: int):
    db.execute("UPDATE tasks SET is_completed=1 WHERE id=?", (task_id,))
    return {"ok": True}


@app.post("/ui/api/reset")
def ui_reset():
    db.reset(["notes", "tasks", "webhook_log", "leads", "contacts"])
    return {"ok": True}
