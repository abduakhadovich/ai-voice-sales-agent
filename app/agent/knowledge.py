"""Bilimlar bazasi (Knowledge Base).

Faqat tasdiqlangan va muddati o'tmagan yozuvlar javob manbasi bo'ladi.
"""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache

from app.config import DATA_DIR

KB_FILE = DATA_DIR / "knowledge_base.json"


@lru_cache(maxsize=1)
def _raw() -> dict:
    return json.loads(KB_FILE.read_text(encoding="utf-8"))


def reload() -> None:
    _raw.cache_clear()


def _is_valid(item: dict, today: date | None = None) -> bool:
    today = today or date.today()
    try:
        start = date.fromisoformat(item["valid_from"])
        end = date.fromisoformat(item["valid_to"])
    except (KeyError, ValueError):
        return False  # sanasi yo'q yozuv ishlatilmaydi
    return start <= today <= end and bool(item.get("approved_by"))


def agency() -> dict:
    return _raw()["agency"]


def vacancies(country: str | None = None, today: date | None = None) -> list[dict]:
    items = [v for v in _raw()["vacancies"] if _is_valid(v, today)]
    if country:
        items = [v for v in items if v["country"] == country]
    return items


def all_vacancy_records() -> list[dict]:
    """Audit uchun: barcha yozuvlar (muddati o'tganlari ham) holati bilan."""
    return [{**v, "active": _is_valid(v)} for v in _raw()["vacancies"]]


def countries_with_vacancies() -> list[str]:
    seen: list[str] = []
    for v in vacancies():
        if v["country"] not in seen:
            seen.append(v["country"])
    return seen


def faq(key: str, lang: str) -> str:
    text = _raw()["faq"][key][lang]
    a = agency()
    return text.format(license=a["license"], office=a["office"])
