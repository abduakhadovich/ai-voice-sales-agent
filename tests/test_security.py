"""Xavfsizlik testlari: sirlar, webhook, ATS kaliti va dashboard autentifikatsiyasi."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config
from app.backend import app as backend

ROOT = Path(__file__).resolve().parent.parent
STRONG = "x" * 32

# Lifespan (scheduler) ishga tushmasligi uchun `with` ishlatilmaydi.
client = TestClient(backend.app)


# --------------------------------------------------------------- config
def _import_config(env: dict[str, str]) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items()
             if k not in {"APP_ENV", "AMO_TOKEN", "WEBHOOK_SECRET", "PBX_API_KEY", "DASHBOARD_PASSWORD"}}
    return subprocess.run(  # nosec B603 - test: o'zimizning interpretator va modul
        [sys.executable, "-c", "import app.config"], cwd=ROOT, env={**clean, **env},
        capture_output=True, text=True, check=False)


def test_lab_mode_starts_without_env():
    assert _import_config({"APP_ENV": "lab"}).returncode == 0


def test_production_refuses_missing_secrets():
    r = _import_config({"APP_ENV": "production"})
    assert r.returncode != 0
    assert "AMO_TOKEN" in r.stderr


@pytest.mark.parametrize("bad", ["lab-secret-token-but-long", "short"])
def test_production_refuses_lab_or_short_secret(bad):
    r = _import_config({"APP_ENV": "production", "AMO_TOKEN": bad, "WEBHOOK_SECRET": STRONG,
                        "PBX_API_KEY": STRONG, "DASHBOARD_PASSWORD": STRONG})
    assert r.returncode != 0
    assert "AMO_TOKEN" in r.stderr


def test_production_starts_with_strong_secrets():
    r = _import_config({"APP_ENV": "production", "AMO_TOKEN": STRONG, "WEBHOOK_SECRET": STRONG,
                        "PBX_API_KEY": STRONG, "DASHBOARD_PASSWORD": STRONG})
    assert r.returncode == 0, r.stderr


# --------------------------------------------------- webhook va ATS kaliti
def test_webhook_rejects_wrong_or_missing_secret():
    assert client.post("/webhooks/amocrm?secret=notogri", data={}).status_code == 401
    assert client.post("/webhooks/amocrm", data={}).status_code == 401


def test_webhook_accepts_correct_secret():
    r = client.post(f"/webhooks/amocrm?secret={config.WEBHOOK_SECRET}", data={})
    assert r.status_code == 200
    assert r.json() == {"accepted": 0}


def test_pbx_endpoints_need_api_key():
    assert client.post("/telephony/events", json={}).status_code == 401
    assert client.post("/telephony/events", json={}, headers={"X-Api-Key": "notogri"}).status_code == 401


def test_same_rejects_empty_expected():
    assert backend._same("", "") is False
    assert backend._same("abc", "abc") is True


# ------------------------------------------------------------- dashboard
ADMIN_PATHS = ["/api/kpi", "/api/calls", "/api/audit", "/api/knowledge", "/dashboard"]


@pytest.fixture
def protected(monkeypatch):
    monkeypatch.setattr(config, "DASHBOARD_USER", "admin")
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD", STRONG)


@pytest.mark.parametrize("path", ADMIN_PATHS)
def test_dashboard_requires_login_when_password_set(protected, path):
    r = client.get(path)
    assert r.status_code == 401
    assert r.headers["www-authenticate"].startswith("Basic")
    assert client.get(path, auth=("admin", "notogri")).status_code == 401
    assert client.get(path, auth=("boshqa", STRONG)).status_code == 401


@pytest.mark.parametrize("path", ADMIN_PATHS)
def test_dashboard_allows_correct_login(protected, path):
    assert client.get(path, auth=("admin", STRONG)).status_code == 200


def test_reset_needs_login(protected):
    assert client.post("/api/reset").status_code == 401


def test_reset_disabled_outside_lab(monkeypatch, protected):
    monkeypatch.setattr(config, "IS_LAB", False)
    assert client.post("/api/reset", auth=("admin", STRONG)).status_code == 404


def test_lab_without_password_stays_open(monkeypatch):
    monkeypatch.setattr(config, "IS_LAB", True)
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD", "")
    assert client.get("/api/kpi").status_code == 200


def test_production_without_password_is_closed(monkeypatch):
    # config buni ishga tushishda bloklaydi; bu yerda ikkinchi himoya qatlami tekshiriladi
    monkeypatch.setattr(config, "IS_LAB", False)
    monkeypatch.setattr(config, "DASHBOARD_PASSWORD", "")
    assert client.get("/api/kpi").status_code == 401


def test_health_is_public():
    assert client.get("/health").status_code == 200
