"""Integration Backend (FastAPI).

PDF 9-bo'limdagi endpointlar:
  POST /webhooks/amocrm          amoCRM event qabul qilish
  POST /calls/schedule           lead uchun qo'ng'iroq yaratish (qo'lda)
  POST /telephony/events         ringing / answered / completed / failed ...
  POST /voice/session            AI sessiyasini boshlash
  POST /voice/session/{id}/turn  mijoz gapi -> AI javobi
  POST /voice/handoff            operatorga ulash natijasi
  POST /calls/{id}/finalize      transcript, summary, outcome saqlash
  GET  /health                   servis holati
Qo'shimcha: /dashboard (KPI), / (laboratoriya bosh sahifasi)
"""
from __future__ import annotations

import asyncio
import hmac
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import config
from app.agent import knowledge
from app.backend import service
from app.backend.storage import ALL_TABLES, audit, db

log = logging.getLogger("backend")
WEB = config.ROOT / "app" / "web"


@asynccontextmanager
async def lifespan(_app):
    service.sync_knowledge_versions()

    async def loop():
        while True:
            try:
                await service.scheduler_tick()
            except Exception:  # scheduler hech qachon to'xtamasin
                log.exception("scheduler xatosi")
            await asyncio.sleep(config.SCHEDULER_TICK_SECONDS)

    task = asyncio.create_task(loop())
    yield
    task.cancel()


app = FastAPI(title="AI Voice Sales Agent - Backend (laboratoriya)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


def _same(given: str | None, expected: str) -> bool:
    """Sirlarni vaqtga bog'liq bo'lmagan usulda solishtirish (timing attack'dan himoya)."""
    return bool(expected) and hmac.compare_digest((given or "").encode(), expected.encode())


def _check_pbx(key: str) -> None:
    if not _same(key, config.PBX_API_KEY):
        raise HTTPException(status_code=401, detail="Noto'g'ri API kalit")


_basic = HTTPBasic(auto_error=False)


def require_dashboard(creds: HTTPBasicCredentials | None = Depends(_basic)) -> None:
    """Dashboard va /api/* uchun HTTP Basic auth.

    Lab rejimida parol berilmagan bo'lsa ochiq qoladi (servislar 127.0.0.1'da).
    Productionda config DASHBOARD_PASSWORD'ni majburiy qiladi.
    """
    if config.IS_LAB and not config.DASHBOARD_PASSWORD:
        return
    ok = creds is not None and _same(creds.username, config.DASHBOARD_USER) & _same(
        creds.password, config.DASHBOARD_PASSWORD)
    if not ok:
        raise HTTPException(status_code=401, detail="Login talab qilinadi",
                            headers={"WWW-Authenticate": 'Basic realm="dashboard"'})


admin = [Depends(require_dashboard)]


# ------------------------------------------------------------------ amoCRM
@app.post("/webhooks/amocrm")
async def amocrm_webhook(request: Request, secret: str = ""):
    if not _same(secret, config.WEBHOOK_SECRET):
        audit("webhook", "rejected_bad_secret", "-", "401")
        raise HTTPException(status_code=401, detail="Webhook imzosi noto'g'ri")
    form = dict(await request.form())
    events = service.parse_amocrm_webhook(form)
    # amoCRM tez javob kutadi: ishlov fon rejimida
    for event, data in events:
        asyncio.create_task(service.process_lead_event(event, data))
    return {"accepted": len(events)}


class ScheduleBody(BaseModel):
    amo_lead_id: int


@app.post("/calls/schedule", dependencies=admin)
async def calls_schedule(body: ScheduleBody):
    try:
        lead = await service.crm.get_lead_full(body.amo_lead_id)
    except service.CRMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return await service.schedule_lead(lead, source="manual")


@app.post("/calls/{call_id}/finalize", dependencies=admin)
async def calls_finalize(call_id: str):
    try:
        return await service.finalize(call_id, "manual")
    except KeyError as e:
        raise HTTPException(status_code=404, detail="Qo'ng'iroq topilmadi") from e


# --------------------------------------------------------------- telefoniya
@app.post("/telephony/events")
async def telephony_events(ev: dict, x_api_key: str = Header(default="")):
    _check_pbx(x_api_key)
    await service.on_telephony_event(ev)
    return {"ok": True}


class VoiceStart(BaseModel):
    call_ref: str
    provider_call_id: str | None = None


class VoiceTurn(BaseModel):
    text: str = ""


class VoiceHandoff(BaseModel):
    call_ref: str
    session_id: str | None = None
    result: str  # accepted | operator_busy


@app.post("/voice/session")
async def voice_session(body: VoiceStart, x_api_key: str = Header(default="")):
    _check_pbx(x_api_key)
    try:
        return await service.start_voice(body.call_ref)
    except KeyError as e:
        raise HTTPException(status_code=404, detail="Qo'ng'iroq topilmadi") from e


@app.post("/voice/session/{session_id}/turn")
async def voice_turn(session_id: str, body: VoiceTurn, x_api_key: str = Header(default="")):
    _check_pbx(x_api_key)
    if session_id not in service.SESSIONS:
        raise HTTPException(status_code=404, detail="Sessiya topilmadi")
    return await service.voice_turn(session_id, body.text)


@app.post("/voice/handoff")
async def voice_handoff(body: VoiceHandoff, x_api_key: str = Header(default="")):
    _check_pbx(x_api_key)
    sid = body.session_id
    if not sid:
        call = service.get_call(body.call_ref)
        sid = call and call["session_id"]
    if not sid or sid not in service.SESSIONS:
        return {"say": "", "action": "hangup", "lang": "uz"}
    return await service.voice_handoff(sid, body.result)


# ------------------------------------------------------------------ holat
@app.get("/health")
async def health():
    crm_ok, pbx_ok = await asyncio.gather(service.crm.ping(), service.tel.ping())
    pending = db.one("SELECT COUNT(*) n FROM outbox WHERE status='pending'")["n"]
    return {"status": "ok" if crm_ok and pbx_ok else "degraded", "backend": True, "amocrm": crm_ok,
            "telephony": pbx_ok, "outbox_pending": pending, "active_sessions": len(service.SESSIONS)}


# -------------------------------------------------------------- dashboard
def _pct(a: int, b: int) -> float | None:
    return round(100 * a / b, 1) if b else None


@app.get("/api/kpi", dependencies=admin)
def kpi():
    q = db.one
    attempts = q("SELECT COUNT(*) n FROM call_attempts")["n"]
    answered = q("SELECT COUNT(*) n FROM call_attempts WHERE result='answered'")["n"]
    sessions = q("SELECT COUNT(*) n FROM qualification")["n"]
    full = q("SELECT COUNT(*) n FROM qualification WHERE country IS NOT NULL AND profession IS NOT NULL AND "
             "experience IS NOT NULL AND abroad_before IS NOT NULL AND language_level IS NOT NULL AND start_time IS NOT NULL")["n"]
    handoff = q("SELECT COUNT(*) n FROM calls WHERE outcome IN ('handoff','handoff_missed')")["n"]
    converted = q("SELECT COUNT(*) n FROM calls WHERE outcome IN ('consultation','handoff')")["n"]
    ob_done = q("SELECT COUNT(*) n FROM outbox WHERE status='done'")["n"]
    ob_failed = q("SELECT COUNT(*) n FROM outbox WHERE status='failed'")["n"]
    ob_pending = q("SELECT COUNT(*) n FROM outbox WHERE status='pending'")["n"]
    lat = q("SELECT AVG(latency_ms) a, MAX(latency_ms) m FROM conversation_turns WHERE latency_ms IS NOT NULL")
    dnc = q("SELECT COUNT(*) n FROM do_not_call")["n"]
    return {
        "attempts": attempts, "answered": answered, "contact_rate": _pct(answered, attempts),
        "conversations": sessions, "qualification_completion": _pct(full, sessions),
        "handoff_rate": _pct(handoff, sessions), "conversion": _pct(converted, sessions),
        "crm_write_success": _pct(ob_done, ob_done + ob_failed), "crm_pending": ob_pending, "crm_failed": ob_failed,
        "latency_avg_ms": round(lat["a"] or 0, 1), "latency_max_ms": lat["m"] or 0, "do_not_call": dnc,
        "interest": db.all("SELECT interest, COUNT(*) n FROM qualification GROUP BY interest"),
        "next_action": db.all("SELECT next_action, COUNT(*) n FROM qualification GROUP BY next_action"),
        "outcomes": db.all("SELECT outcome, COUNT(*) n FROM calls WHERE outcome IS NOT NULL GROUP BY outcome"),
        "handoff_reasons": db.all("SELECT handoff_reason, COUNT(*) n FROM qualification WHERE handoff_reason IS NOT NULL "
                                  "GROUP BY handoff_reason"),
    }


@app.get("/api/calls", dependencies=admin)
def list_calls():
    return db.all("SELECT c.*, q.interest, q.next_action FROM calls c LEFT JOIN qualification q ON q.call_id=c.call_id "
                  "ORDER BY c.created_at DESC LIMIT 200")


@app.get("/api/calls/{call_id}", dependencies=admin)
def call_detail(call_id: str):
    call = service.get_call(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Topilmadi")
    return {
        "call": call,
        "attempts": db.all("SELECT * FROM call_attempts WHERE call_id=? ORDER BY id", (call_id,)),
        "turns": db.all("SELECT * FROM conversation_turns WHERE call_id=? ORDER BY id", (call_id,)),
        "qualification": db.one("SELECT * FROM qualification WHERE call_id=?", (call_id,)),
        "audit": db.all("SELECT * FROM audit_logs WHERE object_id=? ORDER BY id", (call_id,)),
    }


@app.get("/api/audit", dependencies=admin)
def audit_list():
    return db.all("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 200")


@app.get("/api/knowledge", dependencies=admin)
def knowledge_list():
    return {"agency": knowledge.agency(), "vacancies": knowledge.all_vacancy_records()}


@app.post("/api/reset", dependencies=admin)
async def reset_all():
    """Laboratoriyani toza holatga qaytarish (barcha 3 servis). Faqat lab rejimida."""
    if not config.IS_LAB:
        raise HTTPException(status_code=404, detail="Topilmadi")
    db.reset(ALL_TABLES)
    service.SESSIONS.clear()
    service.PERSISTED.clear()
    service.LEAD_CACHE.clear()
    async with httpx.AsyncClient(timeout=5) as client:
        for url in (f"{config.AMO_BASE_URL}/ui/api/reset", f"{config.PBX_BASE_URL}/ui/api/reset"):
            try:
                await client.post(url)
            except httpx.HTTPError:
                pass
    return {"ok": True}


# ------------------------------------------------------------------ sahifalar
@app.get("/")
def home():
    return FileResponse(WEB / "home.html")


@app.get("/dashboard", dependencies=admin)
def dashboard():
    return FileResponse(WEB / "dashboard.html")
