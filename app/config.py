"""Laboratoriya sozlamalari.

Barcha qiymatlar environment o'zgaruvchilaridan (.env) o'qiladi.
Real amoCRM / 3CX'ga o'tganda faqat shu yerdagi URL va tokenlar o'zgaradi,
kodning qolgan qismi o'zgarmaydi.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VAR_DIR = ROOT / "var"
DATA_DIR = ROOT / "data"
VAR_DIR.mkdir(exist_ok=True)


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


# --- Portlar (laboratoriyada 3 ta alohida servis) -------------------------
BACKEND_PORT = _int("BACKEND_PORT", 8000)
CRM_PORT = _int("CRM_PORT", 8001)
PBX_PORT = _int("PBX_PORT", 8002)

BACKEND_URL = os.environ.get("BACKEND_URL", f"http://127.0.0.1:{BACKEND_PORT}")

# --- amoCRM ---------------------------------------------------------------
# Laboratoriyada mock amoCRM. Real akkauntda: https://<subdomain>.amocrm.ru
AMO_BASE_URL = os.environ.get("AMO_BASE_URL", f"http://127.0.0.1:{CRM_PORT}")
AMO_TOKEN = os.environ.get("AMO_TOKEN", "lab-secret-token")
# Webhook imzosini tekshirish uchun umumiy kalit (lab uchun oddiy query-token)
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "lab-webhook-secret")
# Qaysi pipeline bosqichidagi lead'larga AI qo'ng'iroq qiladi
AMO_TARGET_STATUS_ID = _int("AMO_TARGET_STATUS_ID", 101)  # "Yangi lead"

# amoCRM custom field ID'lari (real akkauntda bular boshqacha bo'ladi)
FIELD_IDS = {
    "ai_call_status": _int("FIELD_AI_CALL_STATUS", 5001),
    "preferred_language": _int("FIELD_PREFERRED_LANGUAGE", 5002),
    "target_country": _int("FIELD_TARGET_COUNTRY", 5003),
    "work_direction": _int("FIELD_WORK_DIRECTION", 5004),
    "experience": _int("FIELD_EXPERIENCE", 5005),
    "ai_qualification": _int("FIELD_AI_QUALIFICATION", 5006),
    "next_action": _int("FIELD_NEXT_ACTION", 5007),
    "consent_basis": _int("FIELD_CONSENT_BASIS", 5008),
}

# --- Telefoniya (3CX) -----------------------------------------------------
PBX_BASE_URL = os.environ.get("PBX_BASE_URL", f"http://127.0.0.1:{PBX_PORT}")
PBX_API_KEY = os.environ.get("PBX_API_KEY", "lab-pbx-key")
CALLER_ID = os.environ.get("CALLER_ID", "+998712000000")
OPERATOR_EXTENSION = os.environ.get("OPERATOR_EXTENSION", "101")

# --- Qo'ng'iroq qoidalari -------------------------------------------------
CALL_WINDOW_START = _int("CALL_WINDOW_START", 0)   # lab: kun bo'yi; real: 9
CALL_WINDOW_END = _int("CALL_WINDOW_END", 24)      # lab: kun bo'yi; real: 20
MAX_ATTEMPTS = _int("MAX_ATTEMPTS", 3)
RETRY_DELAY_SECONDS = _int("RETRY_DELAY_SECONDS", 20)  # real: 2 soat
MAX_PARALLEL_CALLS = _int("MAX_PARALLEL_CALLS", 2)
RING_TIMEOUT_SECONDS = _int("RING_TIMEOUT_SECONDS", 30)
TRANSFER_TIMEOUT_SECONDS = _int("TRANSFER_TIMEOUT_SECONDS", 25)
SCHEDULER_TICK_SECONDS = 2

# --- Agent ----------------------------------------------------------------
AGENCY_NAME = os.environ.get("AGENCY_NAME", "Namuna Bandlik Agentligi")
AGENT_NAME = os.environ.get("AGENT_NAME", "Lola")
