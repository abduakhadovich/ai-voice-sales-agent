"""AI suhbat mantiqi: holatlar mashinasi (state machine).

Holatni KOD boshqaradi, matnni esa texts.py beradi. Keyinchalik LLM
ulanganda ham holatlar va xavfsizlik qoidalari shu yerda qoladi:
LLM faqat tushunish (nlu) va gap tuzishda yordam beradi.

Holatlar: INTRO -> DISCOVERY -> INFO -> INTEREST -> END
          istalgan joyda: CALLBACK, HANDOFF, END(DNC)
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime

from app import config
from app.agent import knowledge
from app.agent.nlu import Analysis, analyze, mask_sensitive
from app.agent.texts import say

SLOT_ORDER = ["country", "profession", "experience", "abroad_before", "language_level", "start_time"]
SLOT_QUESTION = {
    "country": "ask_country",
    "profession": "ask_profession",
    "experience": "ask_experience",
    "abroad_before": "ask_abroad",
    "language_level": "ask_language",
    "start_time": "ask_start",
}
SLOT_LABELS = {
    "country": "Davlat",
    "profession": "Kasb / yo'nalish",
    "experience": "Tajriba",
    "abroad_before": "Chet elda ishlagan",
    "language_level": "Chet tillari",
    "start_time": "Ish boshlash vaqti",
}
RISK_REASONS = {"complaint", "legal", "refund", "angry"}
HOT_START = {"darhol", "keyingi oy", "1 oy ichida", "2 oy ichida", "3 oy ichida"}


@dataclass
class Reply:
    say: str
    lang: str
    action: str = "continue"          # continue | hangup | transfer
    state: str = ""
    transfer_summary: str | None = None


@dataclass
class DialogSession:
    call_id: str
    lead_name: str = ""
    lang: str = "uz"
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    state: str = "INTRO"
    slots: dict = field(default_factory=lambda: {k: None for k in SLOT_ORDER})
    current_slot: str | None = None
    last_question: str = "greeting"
    misunderstand: int = 0
    silence: int = 0
    pending_offer: str | None = None
    next_action: str | None = None
    handoff_reason: str | None = None
    callback_time: str | None = None
    dnc: bool = False
    ended: bool = False
    turns: list = field(default_factory=list)

    # ------------------------------------------------------------------ util
    def _record(self, speaker: str, text: str, lang: str | None = None, confidence: float = 1.0) -> None:
        self.turns.append({
            "speaker": speaker,
            "text": mask_sensitive(text),
            "language": lang or self.lang,
            "state": self.state,
            "confidence": confidence,
            "ts": datetime.now().isoformat(timespec="seconds"),
        })

    def _reply(self, text: str, action: str = "continue") -> Reply:
        self._record("agent", text)
        summary = self.summary() if action == "transfer" else None
        if action == "hangup":
            self.ended = True
        return Reply(say=text, lang=self.lang, action=action, state=self.state, transfer_summary=summary)

    def _ask(self, key: str, prefix: str = "") -> Reply:
        self.last_question = key
        return self._reply(prefix + say(key, self.lang))

    def _repeat(self, prefix: str = "") -> Reply:
        if self.last_question == "greeting":
            return self._ask("ask_ok", prefix)
        return self._ask(self.last_question, prefix)

    def _end(self, key: str, next_action: str, **kw) -> Reply:
        self.state = "END"
        self.next_action = next_action
        a = knowledge.agency()
        return self._reply(say(key, self.lang, phone=a["phone"], **kw), action="hangup")

    def _handoff(self, reason: str, prefix: str = "") -> Reply:
        self.state = "HANDOFF"
        self.handoff_reason = reason
        self.next_action = "operator_call"
        return self._reply(prefix + say("handoff", self.lang), action="transfer")

    def _misunderstood(self, retry_key: str) -> Reply:
        self.misunderstand += 1
        if self.misunderstand >= 2:
            return self._handoff("ikki marta tushunmadi")
        return self._ask(retry_key)

    # ----------------------------------------------------------------- start
    def start(self) -> Reply:
        name = f", {self.lead_name}" if self.lead_name else ""
        a = knowledge.agency()
        text = say("greeting", self.lang, name=name, agency=a["name"], agent=config.AGENT_NAME)
        self.last_question = "greeting"
        return self._reply(text)

    # ---------------------------------------------------------------- handle
    def handle(self, text: str, confidence: float = 1.0) -> Reply:
        a = analyze(text)
        if a.language and len((text or "").strip()) > 3:
            self.lang = a.language
        self._record("client", text or "(sukut)", a.language, confidence)

        if self.ended:
            return Reply(say="", lang=self.lang, action="hangup", state=self.state)

        # --- Sukut ---------------------------------------------------------
        if a.is_silence:
            self.silence += 1
            if self.silence >= 2:
                return self._end("end_silence", "call_back")
            return self._repeat(say("silence", self.lang))
        self.silence = 0

        # --- Global qoidalar (har qanday holatda) ---------------------------
        if a.has("stop_dnc"):
            self.dnc = True
            return self._end("end_dnc", "disqualified")
        if a.sensitive:
            return self._repeat(say("sensitive_warning", self.lang) + " ")
        for risk in ("complaint", "legal", "refund", "angry"):
            if a.has(risk):
                return self._handoff(risk)
        if a.has("operator"):
            return self._handoff("mijoz operator so'radi")
        if a.has("visa_guarantee"):
            return self._handoff("viza/kafolat savoli", knowledge.faq("visa_guarantee", self.lang) + " ")

        if self.pending_offer == "operator":
            self.pending_offer = None
            if a.has("affirm", "consult"):
                return self._handoff("narx savoli")
            if a.has("deny", "not_interested"):
                return self._repeat(say("ok_continue", self.lang))
        if a.has("price"):
            self.pending_offer = "operator"
            self.last_question = "offer_operator"
            return self._reply(knowledge.faq("price", self.lang) + " " + say("offer_operator", self.lang))
        if a.has("trust"):
            return self._repeat(knowledge.faq("trust", self.lang) + " ")
        if a.has("robot"):
            return self._repeat(knowledge.faq("robot", self.lang) + " ")
        if a.has("repeat"):
            return self._repeat()

        # --- Holatlar ------------------------------------------------------
        handler = {
            "INTRO": self._on_intro,
            "CALLBACK": self._on_callback,
            "DISCOVERY": self._on_discovery,
            "INTEREST": self._on_interest,
        }.get(self.state)
        if handler is None:
            return Reply(say="", lang=self.lang, action="continue", state=self.state)
        return handler(a)

    # ---------------------------------------------------------------- states
    def _on_intro(self, a: Analysis) -> Reply:
        if a.has("not_interested"):
            return self._end("end_not_interested", "disqualified")
        if a.has("busy_later") or (a.has("deny") and not a.countries):
            self.state = "CALLBACK"
            return self._ask("ask_callback_time")
        if a.has("affirm") or a.countries or a.professions:
            self.misunderstand = 0
            self.state = "DISCOVERY"
            self._absorb(a)
            return self._next_question()
        return self._misunderstood("ask_ok")

    def _on_callback(self, a: Analysis) -> Reply:
        self.callback_time = a.start_time if a.start_time not in (None, "darhol") else mask_sensitive(a.text.strip())
        when = self.callback_time or ("keyinroq" if self.lang == "uz" else "позже")
        return self._end("end_callback", "call_back", time=when)

    def _on_discovery(self, a: Analysis) -> Reply:
        if a.has("not_interested"):
            return self._end("end_not_interested", "disqualified")
        if a.has("busy_later"):
            self.state = "CALLBACK"
            return self._ask("ask_callback_time")

        slot = self.current_slot
        ok = self._fill_slot(slot, a) if slot else True
        if not ok:
            retry = "ask_country_retry" if slot == "country" else "ask_abroad_retry"
            return self._misunderstood(retry)
        self.misunderstand = 0
        self._absorb(a)

        prefix = ""
        if a.has("vacancy_question") and self.slots["country"] and slot != "country":
            prefix = self._vacancy_text()
        return self._next_question(prefix)

    def _on_interest(self, a: Analysis) -> Reply:
        if a.has("info_only"):
            return self._end("end_info", "send_info")
        if a.has("not_interested", "deny"):
            return self._end("end_not_interested", "disqualified")
        if a.has("consult", "affirm"):
            return self._end("end_consult", "operator_call")
        return self._misunderstood("ask_interest_retry")

    # ----------------------------------------------------------------- slots
    def _absorb(self, a: Analysis) -> None:
        """Mijoz o'zi aytib yuborgan qo'shimcha ma'lumotni olish."""
        if a.countries and not self.slots["country"]:
            self.slots["country"] = a.countries[0]
        if a.professions and not self.slots["profession"]:
            self.slots["profession"] = a.professions[0]

    def _fill_slot(self, slot: str, a: Analysis) -> bool:
        raw = mask_sensitive(a.text.strip())
        if slot == "country":
            if a.countries:
                self.slots["country"] = a.countries[0]
                return True
            return False
        if slot == "profession":
            if a.professions:
                self.slots["profession"] = a.professions[0]
            elif a.has("deny"):
                self.slots["profession"] = "aniq emas"
            else:
                self.slots["profession"] = raw[:80]
            return True
        if slot == "experience":
            if a.years is not None:
                self.slots["experience"] = f"{a.years} yil"
            elif a.has("deny"):
                self.slots["experience"] = "yo'q"
            elif a.has("affirm"):
                self.slots["experience"] = "bor"
            else:
                self.slots["experience"] = raw[:80]
            return True
        if slot == "abroad_before":
            if a.has("deny"):
                self.slots["abroad_before"] = "yo'q"
                return True
            if a.has("affirm") or a.countries:
                where = f" ({a.countries[0]})" if a.countries else ""
                self.slots["abroad_before"] = "ha" + where
                return True
            return False
        if slot == "language_level":
            if a.languages:
                level = f" ({a.level})" if a.level else ""
                self.slots["language_level"] = ", ".join(a.languages) + level
            elif a.has("deny"):
                self.slots["language_level"] = "chet tili bilmaydi"
            else:
                self.slots["language_level"] = raw[:80]
            return True
        if slot == "start_time":
            self.slots["start_time"] = a.start_time or raw[:80]
            return True
        return True

    def _next_question(self, prefix: str = "") -> Reply:
        for slot in SLOT_ORDER:
            if not self.slots[slot]:
                self.current_slot = slot
                return self._ask(SLOT_QUESTION[slot], prefix)
        # Hammasi to'ldi -> INFO -> INTEREST
        self.current_slot = None
        self.state = "INTEREST"
        return self._ask("ask_interest", prefix + self._vacancy_text())

    def _vacancy_text(self) -> str:
        country = self.slots["country"]
        items = knowledge.vacancies(country)
        if not items:
            return say("info_none", self.lang, country=country)
        text = say("info_intro", self.lang, country=country)
        for v in items[:2]:
            text += say("info_item", self.lang, title=v[f"title_{self.lang}"],
                        req=v[f"requirements_{self.lang}"], salary=v["salary_range"])
        return text + say("info_disclaimer", self.lang)

    # ------------------------------------------------------------- operator
    def operator_result(self, accepted: bool) -> Reply:
        if accepted:
            self.state = "HUMAN"
            self.next_action = "operator_call"
            self._record("system", "Operator suhbatni qabul qildi")
            return Reply(say="", lang=self.lang, action="continue", state=self.state)
        self.handoff_reason = (self.handoff_reason or "") + " (operator band)"
        return self._end("handoff_busy", "call_back")

    # -------------------------------------------------------------- natija
    def interest(self) -> str:
        if self.dnc or self.next_action == "disqualified":
            return "cold"
        filled = sum(1 for v in self.slots.values() if v)
        if self.next_action == "operator_call":
            if self.handoff_reason and self.handoff_reason.split(" ")[0] in RISK_REASONS:
                return "unclear"
            if self.state in ("HANDOFF", "HUMAN") and filled < 2:
                return "warm" if self.slots["country"] else "unclear"
            has_vacancy = bool(self.slots["country"] and knowledge.vacancies(self.slots["country"]))
            if has_vacancy and self.slots["start_time"] in HOT_START:
                return "hot"
            return "warm"
        if self.next_action == "send_info":
            return "warm"
        if self.next_action == "call_back":
            return "warm" if filled >= 2 else "unclear"
        return "unclear"

    def interest_score(self) -> int:
        return {"hot": 3, "warm": 2, "cold": 1, "unclear": 0}[self.interest()]

    def summary(self) -> str:
        lines = ["AI qo'ng'iroq xulosasi:", f"- Suhbat tili: {self.lang}"]
        for slot in SLOT_ORDER:
            lines.append(f"- {SLOT_LABELS[slot]}: {self.slots[slot] or '-'}")
        lines.append(f"- Qiziqish darajasi: {self.interest()}")
        lines.append(f"- Keyingi qadam: {self.next_action or '-'}")
        if self.handoff_reason:
            lines.append(f"- Operatorga uzatish sababi: {self.handoff_reason}")
        if self.callback_time:
            lines.append(f"- Qayta qo'ng'iroq vaqti: {self.callback_time}")
        if self.dnc:
            lines.append("- DIQQAT: mijoz qo'ng'iroq qilmaslikni so'radi (do-not-call)")
        return "\n".join(lines)
