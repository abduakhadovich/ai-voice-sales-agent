"""Backend biznes mantig'i.

  webhook -> eligibility -> navbat (queue) -> qo'ng'iroq -> AI suhbat ->
  natija -> amoCRM (outbox orqali, retry bilan)
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import datetime, timedelta

from app import config
from app.agent import knowledge
from app.agent.dialog import DialogSession
from app.backend.crm_client import AmoCRMClient, CRMError
from app.backend.storage import audit, db, first_time, phone_digits, phone_hash
from app.backend.telephony_client import TelephonyClient, TelephonyError
from app.common.db import dumps, loads, now_iso

log = logging.getLogger("backend")
crm = AmoCRMClient()
tel = TelephonyClient()

SESSIONS: dict[str, DialogSession] = {}
PERSISTED: dict[str, int] = {}          # session_id -> bazaga yozilgan gaplar soni
LEAD_CACHE: dict[str, dict] = {}        # call_id -> {name, lang} (telefon bazaga yozilmaydi)
_outbox_lock = asyncio.Lock()

ACTIVE_STATUSES = ("queued", "calling", "answered")
CONSENT_FIELD = config.FIELD_IDS["consent_basis"]
LANG_FIELD = config.FIELD_IDS["preferred_language"]


def _ts(dt: datetime | None = None) -> str:
    return (dt or datetime.now()).isoformat(timespec="seconds")


CALL_COLUMNS = frozenset({
    "lead_id", "provider_call_id", "status", "attempt", "next_attempt_at", "started_at", "answered_at",
    "ended_at", "duration", "outcome", "end_reason", "session_id", "updated_at"})


def _update_call(call_id: str, **cols) -> None:
    cols["updated_at"] = now_iso()
    unknown = set(cols) - CALL_COLUMNS
    if unknown:  # ustun nomlari SQL'ga qo'shiladi -> faqat oq ro'yxatdagilar
        raise ValueError(f"calls jadvalida bunday ustun yo'q: {sorted(unknown)}")
    sets = ", ".join(f"{k}=?" for k in cols)
    db.execute(f"UPDATE calls SET {sets} WHERE call_id=?",  # nosec B608 - ustunlar CALL_COLUMNS'dan
               (*cols.values(), call_id))


def get_call(call_id: str) -> dict | None:
    return db.one("SELECT * FROM calls WHERE call_id=?", (call_id,))


# =========================================================================
# CRM OUTBOX: CRM'ga yozishlar navbati (CRM ishlamasa yo'qolmaydi)
# =========================================================================
def crm_write(lead_id: int, ops: list[tuple[str, dict]], correlation_id: str | None = None) -> None:
    for kind, payload in ops:
        db.execute("INSERT INTO outbox(lead_id, kind, payload, correlation_id, created_at, next_try_at)"
                   " VALUES (?,?,?,?,?,?)", (lead_id, kind, dumps(payload), correlation_id, now_iso(), now_iso()))
    asyncio.create_task(flush_outbox())


async def _exec_outbox(item: dict) -> None:
    p = loads(item["payload"], {})
    lead_id = item["lead_id"]
    if item["kind"] == "fields":
        await crm.update_fields(lead_id, p["values"], p.get("status_id"))
    elif item["kind"] == "tags":
        await crm.add_tags(lead_id, p["tags"])
    elif item["kind"] == "note":
        await crm.add_note(lead_id, p["text"])
    elif item["kind"] == "task":
        await crm.add_task(lead_id, p["text"], p.get("hours", 24))


async def flush_outbox() -> None:
    async with _outbox_lock:
        items = db.all("SELECT * FROM outbox WHERE status='pending' AND next_try_at<=? ORDER BY id", (now_iso(),))
        for item in items:
            try:
                await _exec_outbox(item)
                db.execute("UPDATE outbox SET status='done', attempts=attempts+1 WHERE id=?", (item["id"],))
            except CRMError as e:
                attempts = item["attempts"] + 1
                if attempts >= 6:
                    db.execute("UPDATE outbox SET status='failed', attempts=?, last_error=? WHERE id=?",
                               (attempts, str(e), item["id"]))
                    audit("outbox", f"crm_{item['kind']}_failed", item["lead_id"], str(e), item["correlation_id"])
                else:
                    nxt = _ts(datetime.now() + timedelta(seconds=2 ** attempts))  # exponential backoff
                    db.execute("UPDATE outbox SET attempts=?, last_error=?, next_try_at=? WHERE id=?",
                               (attempts, str(e), nxt, item["id"]))


# =========================================================================
# 1) WEBHOOK -> ELIGIBILITY -> NAVBAT
# =========================================================================
_WEBHOOK_KEY = re.compile(r"^leads\[(add|status|update)\]\[(\d+)\]\[(\w+)\]$")


def parse_amocrm_webhook(form: dict[str, str]) -> list[tuple[str, dict]]:
    """amoCRM form-urlencoded webhook'ini [(event, {id, status_id, ...})] ko'rinishiga keltirish."""
    grouped: dict[tuple[str, str], dict] = {}
    for key, value in form.items():
        m = _WEBHOOK_KEY.match(key)
        if m:
            grouped.setdefault((m.group(1), m.group(2)), {})[m.group(3)] = value
    return [(event, data) for (event, _), data in grouped.items() if "id" in data]


async def process_lead_event(event: str, data: dict) -> None:
    lead_id = int(data["id"])
    key = f"amo:{lead_id}:{event}:{data.get('status_id', '')}:{data.get('old_status_id', '')}"
    if not first_time(key):
        audit("webhook", "duplicate_ignored", lead_id, key)
        return
    if data.get("status_id") and int(data["status_id"]) != config.AMO_TARGET_STATUS_ID:
        audit("webhook", "ignored_other_status", lead_id, f"status_id={data['status_id']}")
        return
    try:
        lead = await crm.get_lead_full(lead_id)   # ma'lumotni har doim API'dan qayta o'qiymiz
    except CRMError as e:
        audit("webhook", "lead_read_failed", lead_id, str(e))
        return
    if lead["status_id"] != config.AMO_TARGET_STATUS_ID:
        audit("webhook", "ignored_other_status", lead_id, f"status_id={lead['status_id']}")
        return
    await schedule_lead(lead, source=f"webhook:{event}")


def check_eligibility(lead: dict) -> tuple[bool, str]:
    digits = phone_digits(lead.get("phone"))
    if not digits:
        return False, "telefon raqami yo'q"
    if not 9 <= len(digits) <= 15:
        return False, "telefon formati noto'g'ri"
    ph = phone_hash(lead["phone"])
    if db.one("SELECT 1 FROM do_not_call WHERE phone_hash=?", (ph,)):
        return False, "raqam do-not-call ro'yxatida"
    active = db.one(
        "SELECT c.call_id FROM calls c LEFT JOIN leads_map m ON m.amo_lead_id=c.lead_id "
        "WHERE (c.lead_id=? OR m.phone_hash=?) AND c.status IN (?,?,?)", (lead["id"], ph, *ACTIVE_STATUSES))
    if active:
        return False, "dublikat: bu lead/raqam uchun faol qo'ng'iroq bor"
    if not lead["fields"].get(CONSENT_FIELD):
        return False, "aloqa uchun rozilik yoki qonuniy asos qayd etilmagan"
    return True, ""


async def schedule_lead(lead: dict, source: str) -> dict:
    corr = uuid.uuid4().hex[:8]
    db.execute("INSERT OR REPLACE INTO leads_map(amo_lead_id, amo_contact_id, phone_hash, source, consent_ref, created_at)"
               " VALUES (?,?,?,?,?,?)", (lead["id"], lead.get("contact_id"), phone_hash(lead.get("phone")), source,
                                         lead["fields"].get(CONSENT_FIELD), now_iso()))
    ok, reason = check_eligibility(lead)
    if not ok:
        audit("eligibility", "rejected", lead["id"], reason, corr)
        ops = [("note", {"text": f"AI qo'ng'iroq qilinmadi: {reason}."})]
        if "telefon" in reason or "rozilik" in reason:
            ops.append(("task", {"text": f"Lead tekshirilsin: {reason}", "hours": 4}))
        crm_write(lead["id"], ops, corr)
        return {"scheduled": False, "reason": reason}

    call_id = uuid.uuid4().hex[:12]
    db.execute("INSERT INTO calls(call_id, lead_id, status, attempt, next_attempt_at, created_at, updated_at)"
               " VALUES (?,?,?,?,?,?,?)", (call_id, lead["id"], "queued", 0, now_iso(), now_iso(), now_iso()))
    audit("scheduler", "call_queued", call_id, source, corr)
    crm_write(lead["id"], [
        ("fields", {"values": {"ai_call_status": "queued"}}),
        ("note", {"text": f"AI qo'ng'iroq navbatiga qo'yildi (call_id: {call_id})."}),
    ], corr)
    return {"scheduled": True, "call_id": call_id}


# =========================================================================
# 2) SCHEDULER: navbatdagi qo'ng'iroqlarni terish
# =========================================================================
def in_call_window(now: datetime | None = None) -> bool:
    h = (now or datetime.now()).hour
    return config.CALL_WINDOW_START <= h < config.CALL_WINDOW_END


async def scheduler_tick() -> None:
    await flush_outbox()
    if not in_call_window():
        return
    active = db.one("SELECT COUNT(*) n FROM calls WHERE status IN ('calling','answered')")["n"]
    free = config.MAX_PARALLEL_CALLS - active
    if free <= 0:
        return
    due = db.all("SELECT * FROM calls WHERE status='queued' AND next_attempt_at<=? ORDER BY next_attempt_at LIMIT ?",
                 (now_iso(), free))
    for call in due:
        await dial(call)


async def dial(call: dict) -> None:
    call_id = call["call_id"]
    _update_call(call_id, status="calling")
    try:
        lead = await crm.get_lead_full(call["lead_id"])
    except CRMError as e:
        _update_call(call_id, status="queued", next_attempt_at=_ts(datetime.now() + timedelta(seconds=30)))
        audit("scheduler", "dial_crm_error", call_id, str(e))
        return
    if db.one("SELECT 1 FROM do_not_call WHERE phone_hash=?", (phone_hash(lead.get("phone")),)):
        _update_call(call_id, status="cancelled", outcome="do_not_call")
        audit("scheduler", "dial_cancelled_dnc", call_id)
        return
    LEAD_CACHE[call_id] = {"name": lead.get("name") or "", "lang": lead["fields"].get(LANG_FIELD) or "uz"}
    try:
        provider_id = await tel.make_call(lead["phone"], call_id)
    except TelephonyError as e:
        _update_call(call_id, status="queued",
                     next_attempt_at=_ts(datetime.now() + timedelta(seconds=config.RETRY_DELAY_SECONDS)))
        audit("telephony", "dial_failed", call_id, str(e))
        return
    attempt = call["attempt"] + 1
    _update_call(call_id, provider_call_id=provider_id, attempt=attempt, started_at=now_iso())
    db.execute("INSERT INTO call_attempts(call_id, provider_call_id, result, started_at) VALUES (?,?,?,?)",
               (call_id, provider_id, "calling", now_iso()))
    audit("telephony", "dial", call_id, f"attempt {attempt}, provider {provider_id}")
    crm_write(call["lead_id"], [("fields", {"values": {"ai_call_status": "calling"}})])


# =========================================================================
# 3) TELEFONIYA EVENTLARI
# =========================================================================
async def on_telephony_event(ev: dict) -> None:
    call = get_call(ev.get("call_ref", ""))
    if not call:
        audit("telephony", "unknown_call_event", ev.get("call_ref"), ev.get("event", ""))
        return
    event = ev["event"]
    if not first_time(f"tel:{ev['provider_call_id']}:{event}"):
        return
    pid = ev["provider_call_id"]
    if event != "ringing":
        db.execute("UPDATE call_attempts SET result=?, ended_at=? WHERE provider_call_id=?",
                   (event if event != "completed" else "answered", now_iso(), pid))
    audit("telephony", f"event_{event}", call["call_id"], ev.get("reason", ""))

    if event == "answered":
        _update_call(call["call_id"], status="answered", answered_at=now_iso())
        crm_write(call["lead_id"], [("fields", {"values": {"ai_call_status": "answered"}})])
    elif event in ("busy", "no_answer"):
        await _handle_no_contact(call, event)
    elif event == "failed":
        _update_call(call["call_id"], status="failed", outcome="invalid_number", end_reason=ev.get("reason"),
                     ended_at=now_iso())
        crm_write(call["lead_id"], [
            ("fields", {"values": {"ai_call_status": "failed", "next_action": "operator_call"}}),
            ("note", {"text": f"AI qo'ng'iroq: raqamga ulanib bo'lmadi ({ev.get('reason')}). Qayta qo'ng'iroq qilinmaydi."}),
            ("task", {"text": "Telefon raqamini tekshiring (AI ulana olmadi: noto'g'ri raqam)", "hours": 4}),
        ])
    elif event == "completed":
        await finalize(call["call_id"], ev.get("reason", ""), int(ev.get("duration") or 0))


async def _handle_no_contact(call: dict, event: str) -> None:
    label = {"busy": "band / rad etdi", "no_answer": "javob bermadi"}[event]
    attempt = call["attempt"]
    if attempt < config.MAX_ATTEMPTS:
        nxt = datetime.now() + timedelta(seconds=config.RETRY_DELAY_SECONDS)
        _update_call(call["call_id"], status="queued", next_attempt_at=_ts(nxt), end_reason=event)
        crm_write(call["lead_id"], [
            ("fields", {"values": {"ai_call_status": "no_answer"}}),
            ("note", {"text": f"AI qo'ng'iroq: mijoz {label} ({attempt}/{config.MAX_ATTEMPTS}). "
                              f"Keyingi urinish: {nxt.strftime('%H:%M:%S')}."}),
        ])
    else:
        _update_call(call["call_id"], status="no_answer", outcome="unreachable", end_reason=event, ended_at=now_iso())
        crm_write(call["lead_id"], [
            ("fields", {"values": {"ai_call_status": "no_answer", "next_action": "operator_call"}}),
            ("note", {"text": f"AI qo'ng'iroq: {config.MAX_ATTEMPTS} marta urinildi, mijoz {label}."}),
            ("task", {"text": f"AI {config.MAX_ATTEMPTS} marta bog'lana olmadi. Operator qo'ng'iroq qilsin.", "hours": 24}),
        ])


# =========================================================================
# 4) OVOZLI AI SESSIYA
# =========================================================================
def _persist_turns(s: DialogSession, latency_ms: int | None = None) -> None:
    done = PERSISTED.get(s.session_id, 0)
    for t in s.turns[done:]:
        db.execute("INSERT INTO conversation_turns(call_id, speaker, text, timestamp, language, confidence, state, latency_ms)"
                   " VALUES (?,?,?,?,?,?,?,?)", (s.call_id, t["speaker"], t["text"], t["ts"], t["language"],
                                                 t["confidence"], t["state"],
                                                 latency_ms if t["speaker"] == "agent" else None))
    PERSISTED[s.session_id] = len(s.turns)


def _reply_dict(s: DialogSession, r) -> dict:
    return {"session_id": s.session_id, "say": r.say, "lang": r.lang, "action": r.action, "state": r.state,
            "transfer_summary": r.transfer_summary}


async def start_voice(call_ref: str) -> dict:
    call = get_call(call_ref)
    if not call:
        raise KeyError(call_ref)
    info = LEAD_CACHE.get(call_ref)
    if info is None:
        lead = await crm.get_lead_full(call["lead_id"])
        info = {"name": lead.get("name") or "", "lang": lead["fields"].get(LANG_FIELD) or "uz"}
    first_name = (info["name"] or "").split(" ")[0]
    s = DialogSession(call_id=call_ref, lead_name=first_name, lang=info["lang"] if info["lang"] in ("uz", "ru") else "uz")
    SESSIONS[s.session_id] = s
    _update_call(call_ref, session_id=s.session_id)
    t0 = time.perf_counter()
    r = s.start()
    _persist_turns(s, int((time.perf_counter() - t0) * 1000))
    audit("voice", "session_started", call_ref, s.session_id)
    return _reply_dict(s, r)


async def voice_turn(session_id: str, text: str) -> dict:
    s = SESSIONS[session_id]
    t0 = time.perf_counter()
    r = s.handle(text)
    _persist_turns(s, int((time.perf_counter() - t0) * 1000))
    if r.action == "transfer":
        audit("voice", "handoff_requested", s.call_id, s.handoff_reason or "")
    return _reply_dict(s, r)


async def voice_handoff(session_id: str, result: str) -> dict:
    s = SESSIONS[session_id]
    call = get_call(s.call_id)
    r = s.operator_result(accepted=(result == "accepted"))
    _persist_turns(s)
    audit("voice", f"handoff_{result}", s.call_id, s.handoff_reason or "")
    if result == "accepted" and call:
        crm_write(call["lead_id"], [("fields", {"values": {"ai_call_status": "handoff"}}),
                                    ("note", {"text": f"AI qo'ng'iroqni operatorga uzatdi. Sabab: {s.handoff_reason}.\n\n{s.summary()}"})])
    return _reply_dict(s, r)


# =========================================================================
# 5) YAKUNLASH: natijani saqlash va amoCRM'ga yozish
# =========================================================================
def _outcome(s: DialogSession) -> tuple[str, int, str | None]:
    """(outcome, amoCRM status_id, operator uchun task matni)"""
    interest = s.interest()
    if s.dnc:
        return "do_not_call", 143, None
    if s.state == "HUMAN":
        return "handoff", 103, f"AI operatorga uzatdi ({s.handoff_reason}). Suhbat natijasini CRM'ga kiriting."
    if s.state == "HANDOFF":
        return "handoff_missed", 103, f"Mijoz operatorni kutmay uzildi ({s.handoff_reason}). Qayta qo'ng'iroq qiling."
    if s.next_action == "operator_call":
        return "consultation", 104, f"Konsultatsiya: mijozga 1 ish kuni ichida qo'ng'iroq qiling (qiziqish: {interest})."
    if s.next_action == "call_back":
        reason = f" Sabab: {s.handoff_reason}." if s.handoff_reason else ""
        return "callback", 102, f"Qayta qo'ng'iroq qiling: {s.callback_time or 'vaqt kelishilmagan'}.{reason}"
    if s.next_action == "send_info":
        return "send_info", 102, "Mijozga umumiy ma'lumot yuboring (Telegram/SMS)."
    if s.next_action == "disqualified":
        return "not_interested", 143, None
    return "incomplete", 102, "AI suhbati yakunlanmadi (mijoz uzdi). Tekshirib, qayta bog'laning."


async def finalize(call_id: str, end_reason: str = "", duration: int = 0) -> dict:
    call = get_call(call_id)
    if not call:
        raise KeyError(call_id)
    if db.one("SELECT 1 FROM qualification WHERE call_id=?", (call_id,)):
        return {"already": True}                      # idempotent
    s = SESSIONS.get(call["session_id"] or "")
    if s is None:
        _update_call(call_id, status="completed", outcome="no_dialog", end_reason=end_reason, ended_at=now_iso(),
                     duration=duration)
        crm_write(call["lead_id"], [("fields", {"values": {"ai_call_status": "completed"}}),
                                    ("note", {"text": "AI qo'ng'iroq: ulanish bo'ldi, lekin suhbat boshlanmadi."})])
        return {"outcome": "no_dialog"}

    if not s.ended and s.state not in ("HUMAN", "HANDOFF") and not s.next_action:
        s.next_action = "call_back"
        s.handoff_reason = "mijoz suhbat o'rtasida uzildi"
    _persist_turns(s)
    outcome, status_id, task = _outcome(s)
    interest = s.interest()
    db.execute(
        "INSERT INTO qualification(call_id, country, profession, experience, abroad_before, language_level, start_time,"
        " interest, interest_score, next_action, handoff_reason, callback_time, summary, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (call_id, s.slots["country"], s.slots["profession"], s.slots["experience"], s.slots["abroad_before"],
         s.slots["language_level"], s.slots["start_time"], interest, s.interest_score(), s.next_action,
         s.handoff_reason, s.callback_time, s.summary(), now_iso()))
    final_status = "handoff" if outcome in ("handoff", "handoff_missed") else "completed"
    _update_call(call_id, status=final_status, outcome=outcome, end_reason=end_reason, ended_at=now_iso(),
                 duration=duration)

    if s.dnc:
        m = db.one("SELECT phone_hash FROM leads_map WHERE amo_lead_id=?", (call["lead_id"],))
        if m:
            db.execute("INSERT OR IGNORE INTO do_not_call(phone_hash, reason, created_at) VALUES (?,?,?)",
                       (m["phone_hash"], "mijoz so'radi (AI qo'ng'iroq)", now_iso()))
        audit("compliance", "do_not_call_added", call["lead_id"])

    experience = "; ".join(x for x in [
        s.slots["experience"] and f"tajriba: {s.slots['experience']}",
        s.slots["abroad_before"] and f"chet elda: {s.slots['abroad_before']}",
        s.slots["language_level"] and f"tillar: {s.slots['language_level']}",
        s.slots["start_time"] and f"boshlash: {s.slots['start_time']}",
    ] if x)
    tags = ["AI-call", f"AI-{interest}"] + (["do-not-call"] if s.dnc else [])
    note = (f"{s.summary()}\n\nNatija: {outcome}\nDavomiyligi: {duration} s\n"
            f"Transcript: {config.BACKEND_URL}/dashboard?call={call_id}")
    ops: list[tuple[str, dict]] = [
        ("fields", {"values": {
            "ai_call_status": "handoff" if final_status == "handoff" else "completed",
            "preferred_language": s.lang,
            "target_country": s.slots["country"],
            "work_direction": s.slots["profession"],
            "experience": experience or None,
            "ai_qualification": interest,
            "next_action": s.next_action,
        }, "status_id": status_id}),
        ("tags", {"tags": tags}),
        ("note", {"text": note}),
    ]
    if task:
        ops.append(("task", {"text": task, "hours": 2 if interest == "hot" else 24}))
    crm_write(call["lead_id"], ops)
    audit("voice", "call_finalized", call_id, outcome)
    return {"outcome": outcome, "interest": interest}


# =========================================================================
# Bilimlar bazasi versiyalarini audit jadvaliga yozish
# =========================================================================
def sync_knowledge_versions() -> None:
    knowledge.reload()
    a = knowledge.agency()
    rows = [("agency", a)] + [(v["id"], v) for v in knowledge.all_vacancy_records()]
    for doc_id, item in rows:
        db.execute("INSERT OR REPLACE INTO knowledge_versions(document_id, version, approved_by, valid_from, valid_to, source)"
                   " VALUES (?,?,?,?,?,?)", (doc_id, item.get("version"), item.get("approved_by"), item.get("valid_from"),
                                             item.get("valid_to"), item.get("source", "agentlik")))
