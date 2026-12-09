"""MOCK 3CX / IP-telefoniya (laboratoriya uchun soxta ATS).

Real hayotda: ATS SIP orqali mijozga qo'ng'iroq qiladi, audio oqimini
ovozli AI'ga uzatadi, operatorga transfer qiladi va call status webhook
yuboradi. Laboratoriyada:
  * "mijoz telefoni" = brauzerdagi Softphone sahifasi
  * "audio oqim"     = matn (STT/TTS o'rnida), brauzer uni robot ovozida o'qiydi
  * "operator"       = Operator paneli sahifasi

Backend uchun API (X-Api-Key bilan):
  POST /api/calls                  -> chiquvchi qo'ng'iroq
  POST /api/calls/{id}/hangup      -> qo'ng'iroqni tugatish
Backend'ga yuboriladigan eventlar: ringing, answered, busy, no_answer,
failed, completed (POST {callback_url}).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import config
from app.common.db import now_iso

log = logging.getLogger("mock_pbx")
HERE = config.ROOT / "app" / "mock_pbx"
STATIC = config.ROOT / "app" / "web" / "static"

@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(_transfer_watchdog())
    yield
    task.cancel()


app = FastAPI(title="MOCK 3CX (laboratoriya)", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

CALLS: dict[str, dict] = {}
ACTIVE = {"ringing", "answered", "transfer_pending", "with_operator"}
LAB_NO_ANSWER_SECONDS = 6


# --- Yordamchilar ----------------------------------------------------------
def _msg(call: dict, speaker: str, text: str, lang: str | None = None) -> None:
    if text:
        call["messages"].append({"speaker": speaker, "text": text, "lang": lang or call.get("lang", "uz"),
                                 "ts": now_iso()})


async def _event(call: dict, event: str, reason: str = "") -> None:
    payload = {
        "provider_call_id": call["id"], "call_ref": call["call_ref"], "event": event, "reason": reason,
        "duration": int(time.time() - call["answered_ts"]) if call.get("answered_ts") else 0,
        "ts": now_iso(),
    }
    call["events"].append(f"{now_iso()} {event} {reason}".strip())
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(call["callback_url"], json=payload, headers={"X-Api-Key": config.PBX_API_KEY})
    except httpx.HTTPError as e:
        log.warning("Event yuborilmadi %s: %s", event, e)


async def _backend(path: str, body: dict) -> dict:
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(f"{config.BACKEND_URL}{path}", json=body,
                              headers={"X-Api-Key": config.PBX_API_KEY})
        r.raise_for_status()
        return r.json()


async def _end(call: dict, reason: str, event: str = "completed") -> None:
    if call["state"] == "ended":
        return
    call["state"] = "ended"
    call["end_reason"] = reason
    call["ended_ts"] = time.time()
    _msg(call, "system", f"Qo'ng'iroq tugadi ({reason})")
    await _event(call, event, reason)


async def _apply_agent_reply(call: dict, reply: dict) -> None:
    call["lang"] = reply.get("lang", call.get("lang"))
    _msg(call, "agent", reply.get("say", ""), reply.get("lang"))
    action = reply.get("action", "continue")
    if action == "hangup":
        await _end(call, "agent_hangup")
    elif action == "transfer":
        call["state"] = "transfer_pending"
        call["transfer"] = {"extension": config.OPERATOR_EXTENSION, "since": time.time(),
                            "summary": reply.get("transfer_summary") or ""}
        _msg(call, "system", f"Operatorga ({config.OPERATOR_EXTENSION}) uzatilmoqda... (kutish musiqasi)")


async def _agent_failure(call: dict, err: Exception) -> None:
    """STT/LLM/backend ishlamasa: xavfsiz yo'l - operatorga uzatish."""
    log.error("AI agent xatosi: %s", err)
    _msg(call, "system", "AI agent javob bermadi - qo'ng'iroq operatorga uzatilmoqda")
    call["state"] = "transfer_pending"
    call["transfer"] = {"extension": config.OPERATOR_EXTENSION, "since": time.time(),
                        "summary": "AI agent texnik xatosi sababli uzatildi"}


# --- Qo'ng'iroq hayot sikli ------------------------------------------------
async def _ring(call: dict) -> None:
    await _event(call, "ringing")
    digits = re.sub(r"\D", "", call["to"])
    if len(digits) < 9 or digits.endswith("9999"):
        await asyncio.sleep(1)
        await _end(call, "invalid_number", "failed")
        return
    if digits.endswith("0000"):
        await asyncio.sleep(2)
        await _end(call, "busy", "busy")
        return
    timeout = LAB_NO_ANSWER_SECONDS if digits.endswith("1111") else config.RING_TIMEOUT_SECONDS
    deadline = time.time() + timeout
    while time.time() < deadline:
        if call["state"] != "ringing":
            return
        await asyncio.sleep(0.5)
    if call["state"] == "ringing":
        await _end(call, "no_answer", "no_answer")


async def _transfer_watchdog() -> None:
    while True:
        await asyncio.sleep(1)
        for call in list(CALLS.values()):
            t = call.get("transfer")
            if call["state"] == "transfer_pending" and t and time.time() - t["since"] > config.TRANSFER_TIMEOUT_SECONDS:
                await _operator_unavailable(call, "operator javob bermadi")


async def _operator_unavailable(call: dict, why: str) -> None:
    _msg(call, "system", f"Operator ulanmadi: {why}")
    call["state"] = "answered"
    try:
        reply = await _backend("/voice/handoff", {"call_ref": call["call_ref"], "session_id": call.get("session_id"),
                                                  "result": "operator_busy"})
        await _apply_agent_reply(call, reply)
    except Exception as e:  # noqa: BLE001
        log.error("handoff xatosi: %s", e)
        await _end(call, "handoff_error")


# --- Backend uchun API -----------------------------------------------------
class MakeCall(BaseModel):
    to: str
    caller_id: str = config.CALLER_ID
    call_ref: str
    callback_url: str


def _check_key(key: str) -> None:
    if key != config.PBX_API_KEY:
        raise HTTPException(status_code=401, detail="Noto'g'ri API kalit")


@app.post("/api/calls")
async def make_call(body: MakeCall, x_api_key: str = Header(default="")):
    _check_key(x_api_key)
    busy = sum(1 for c in CALLS.values() if c["state"] in ACTIVE)
    if busy >= 10:
        raise HTTPException(status_code=503, detail="Bo'sh SIP kanal yo'q")
    call_id = "3cx-" + uuid.uuid4().hex[:8]
    call = {
        "id": call_id, "to": body.to, "caller_id": body.caller_id, "call_ref": body.call_ref,
        "callback_url": body.callback_url, "state": "ringing", "created_ts": time.time(),
        "created_at": now_iso(), "answered_ts": None, "ended_ts": None, "end_reason": None,
        "messages": [], "events": [], "session_id": None, "transfer": None, "lang": "uz",
    }
    CALLS[call_id] = call
    asyncio.create_task(_ring(call))
    return {"call_id": call_id, "state": "ringing"}


@app.post("/api/calls/{call_id}/hangup")
async def api_hangup(call_id: str, x_api_key: str = Header(default="")):
    _check_key(x_api_key)
    call = _get(call_id)
    await _end(call, "backend_hangup")
    return {"ok": True}


# --- Softphone (mijoz) va Operator UI --------------------------------------
def _get(call_id: str) -> dict:
    call = CALLS.get(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Qo'ng'iroq topilmadi")
    return call


def _public(call: dict) -> dict:
    out = {k: v for k, v in call.items() if k not in ("callback_url",)}
    if call.get("transfer"):
        out["transfer_left"] = max(0, int(config.TRANSFER_TIMEOUT_SECONDS - (time.time() - call["transfer"]["since"])))
    return out


class Say(BaseModel):
    text: str = ""


@app.get("/")
def softphone_page():
    return FileResponse(HERE / "softphone.html")


@app.get("/operator")
def operator_page():
    return FileResponse(HERE / "operator.html")


@app.get("/ui/api/state")
def ui_state():
    now = time.time()
    calls = [c for c in CALLS.values() if c["state"] in ACTIVE or (c["ended_ts"] and now - c["ended_ts"] < 120)]
    calls.sort(key=lambda c: c["created_ts"], reverse=True)
    return {"calls": [_public(c) for c in calls], "operator_extension": config.OPERATOR_EXTENSION}


@app.post("/ui/api/calls/{call_id}/answer")
async def ui_answer(call_id: str):
    call = _get(call_id)
    if call["state"] != "ringing":
        return _public(call)
    call["state"] = "answered"
    call["answered_ts"] = time.time()
    await _event(call, "answered")
    try:
        reply = await _backend("/voice/session", {"call_ref": call["call_ref"], "provider_call_id": call_id})
        call["session_id"] = reply["session_id"]
        await _apply_agent_reply(call, reply)
    except Exception as e:  # noqa: BLE001
        await _agent_failure(call, e)
    return _public(call)


@app.post("/ui/api/calls/{call_id}/decline")
async def ui_decline(call_id: str):
    call = _get(call_id)
    if call["state"] == "ringing":
        await _end(call, "rejected", "busy")
    return _public(call)


@app.post("/ui/api/calls/{call_id}/say")
async def ui_say(call_id: str, body: Say):
    call = _get(call_id)
    text = body.text.strip()
    if call["state"] == "with_operator":
        _msg(call, "client", text)
        return _public(call)
    if call["state"] == "transfer_pending":
        _msg(call, "client", text)
        _msg(call, "system", "(mijoz kutish musiqasini eshitmoqda)")
        return _public(call)
    if call["state"] != "answered" or not call.get("session_id"):
        return _public(call)
    _msg(call, "client", text or "(sukut)")
    try:
        reply = await _backend(f"/voice/session/{call['session_id']}/turn", {"text": text})
        await _apply_agent_reply(call, reply)
    except Exception as e:  # noqa: BLE001
        await _agent_failure(call, e)
    return _public(call)


@app.post("/ui/api/calls/{call_id}/hangup")
async def ui_hangup(call_id: str):
    call = _get(call_id)
    await _end(call, "client_hangup")
    return _public(call)


@app.post("/ui/api/operator/{call_id}/accept")
async def op_accept(call_id: str):
    call = _get(call_id)
    if call["state"] != "transfer_pending":
        return _public(call)
    call["state"] = "with_operator"
    _msg(call, "system", f"Operator {config.OPERATOR_EXTENSION} ulandi")
    try:
        await _backend("/voice/handoff", {"call_ref": call["call_ref"], "session_id": call.get("session_id"),
                                          "result": "accepted"})
    except Exception as e:  # noqa: BLE001
        log.error("handoff accepted xatosi: %s", e)
    return _public(call)


@app.post("/ui/api/operator/{call_id}/decline")
async def op_decline(call_id: str):
    call = _get(call_id)
    if call["state"] == "transfer_pending":
        await _operator_unavailable(call, "operator band")
    return _public(call)


@app.post("/ui/api/operator/{call_id}/say")
async def op_say(call_id: str, body: Say):
    call = _get(call_id)
    if call["state"] == "with_operator":
        _msg(call, "operator", body.text.strip())
    return _public(call)


@app.post("/ui/api/operator/{call_id}/hangup")
async def op_hangup(call_id: str):
    call = _get(call_id)
    await _end(call, "operator_hangup")
    return _public(call)


@app.post("/ui/api/reset")
def ui_reset():
    CALLS.clear()
    return {"ok": True}
