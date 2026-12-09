"""Backend ma'lumotlar bazasi (PDF 9-bo'lim: ma'lumotlar modeli).

Laboratoriyada SQLite, productionda PostgreSQL. Telefon raqami bazada
ochiq saqlanmaydi - faqat hash (phone_hash). Raqam qo'ng'iroq paytida
amoCRM'dan o'qiladi.
"""
from __future__ import annotations

import hashlib
import re

from app import config
from app.common.db import Database, now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads_map (
    amo_lead_id INTEGER PRIMARY KEY, amo_contact_id INTEGER, phone_hash TEXT, source TEXT,
    consent_ref TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS calls (
    call_id TEXT PRIMARY KEY, lead_id INTEGER, provider_call_id TEXT, status TEXT, attempt INTEGER DEFAULT 0,
    next_attempt_at TEXT, started_at TEXT, answered_at TEXT, ended_at TEXT, duration INTEGER,
    outcome TEXT, end_reason TEXT, session_id TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS call_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, provider_call_id TEXT, result TEXT,
    started_at TEXT, ended_at TEXT);
CREATE TABLE IF NOT EXISTS conversation_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, speaker TEXT, text TEXT, timestamp TEXT,
    language TEXT, confidence REAL, state TEXT, latency_ms INTEGER);
CREATE TABLE IF NOT EXISTS qualification (
    call_id TEXT PRIMARY KEY, country TEXT, profession TEXT, experience TEXT, abroad_before TEXT,
    language_level TEXT, start_time TEXT, interest TEXT, interest_score INTEGER, next_action TEXT,
    handoff_reason TEXT, callback_time TEXT, summary TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT, action TEXT, object_id TEXT, timestamp TEXT,
    result TEXT, correlation_id TEXT);
CREATE TABLE IF NOT EXISTS knowledge_versions (
    document_id TEXT, version TEXT, approved_by TEXT, valid_from TEXT, valid_to TEXT, source TEXT,
    PRIMARY KEY (document_id, version));
CREATE TABLE IF NOT EXISTS processed_events (key TEXT PRIMARY KEY, created_at TEXT);
CREATE TABLE IF NOT EXISTS do_not_call (phone_hash TEXT PRIMARY KEY, reason TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT, lead_id INTEGER, kind TEXT, payload TEXT, status TEXT DEFAULT 'pending',
    attempts INTEGER DEFAULT 0, next_try_at TEXT, last_error TEXT, correlation_id TEXT, created_at TEXT);
"""

db = Database(config.VAR_DIR / "backend.db", SCHEMA)

ALL_TABLES = ["leads_map", "calls", "call_attempts", "conversation_turns", "qualification", "audit_logs",
              "processed_events", "do_not_call", "outbox"]


def phone_digits(phone: str | None) -> str:
    return re.sub(r"\D", "", phone or "")


def phone_hash(phone: str | None) -> str:
    return hashlib.sha256(phone_digits(phone).encode()).hexdigest()[:24]


def audit(actor: str, action: str, object_id, result: str = "ok", correlation_id: str | None = None) -> None:
    db.execute(
        "INSERT INTO audit_logs(actor, action, object_id, timestamp, result, correlation_id) VALUES (?,?,?,?,?,?)",
        (actor, action, str(object_id), now_iso(), result, correlation_id))


def first_time(key: str) -> bool:
    """Idempotency: shu kalit birinchi marta kelyaptimi?"""
    if db.one("SELECT key FROM processed_events WHERE key=?", (key,)):
        return False
    db.execute("INSERT INTO processed_events(key, created_at) VALUES (?,?)", (key, now_iso()))
    return True
