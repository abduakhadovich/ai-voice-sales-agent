"""AI suhbat ssenariylari testlari (PDF 14-bo'lim: pilot testlar).

Ishga tushirish:  .venv\\Scripts\\python -m pytest -q
"""
from datetime import date

from app.agent import knowledge
from app.agent.dialog import DialogSession
from app.agent.nlu import analyze, detect_language, mask_sensitive


def run(*client_lines, lang="uz"):
    s = DialogSession(call_id="t1", lead_name="Test", lang=lang)
    s.start()
    replies = [s.handle(line) for line in client_lines]
    return s, replies


# --- NLU ---------------------------------------------------------------------
def test_language_detection():
    assert detect_language("Ha, gaplashamiz") == "uz"
    assert detect_language("Да, удобно") == "ru"
    assert detect_language("Ҳа, қулай") == "uz"
    assert detect_language("Польша") is None   # noaniq -> joriy til saqlanadi


def test_russian_stays_russian_on_single_word():
    s, r = run("Да, удобно", "Польша")
    assert s.lang == "ru"
    assert "профессии" in r[-1].say


def test_short_words_do_not_match_inside_words():
    a = analyze("haydovchi bo'lib ishlamoqchiman")
    assert "affirm" not in a.intents
    assert a.professions == ["Haydovchi"]


def test_mask_sensitive():
    assert "AA1234567" not in mask_sensitive("pasportim AA1234567")
    assert "8600" not in mask_sensitive("kartam 8600 1234 5678 9012")


# --- To'liq suhbat -----------------------------------------------------------
def test_happy_path_uz_hot_lead():
    s, r = run("Ha, qulay", "Germaniya", "Ombor ishchisi", "Ha, 3 yil", "Yo'q",
               "Nemis tili ozgina", "Hozir, imkon qadar tezroq", "Ha, yozib qo'ying")
    assert r[-1].action == "hangup"
    assert s.slots["country"] == "Germaniya"
    assert s.slots["experience"] == "3 yil"
    assert s.slots["abroad_before"] == "yo'q"
    assert s.next_action == "operator_call"
    assert s.interest() == "hot"


def test_info_mentions_only_valid_vacancies():
    s, r = run("Ha", "Janubiy Koreya")
    # KR-001 muddati o'tgan -> aytilmasligi kerak
    s2, r2 = run("Ha", "Janubiy Koreya", "zavod", "yo'q", "yo'q", "yo'q", "kelasi yil")
    assert "EPS" not in r2[-1].say
    assert s2.state == "INTEREST"


def test_expired_vacancy_filtered():
    assert knowledge.vacancies("Janubiy Koreya", today=date(2026, 12, 9)) == []
    assert knowledge.vacancies("Janubiy Koreya", today=date(2026, 7, 1))


def test_russian_conversation():
    s, r = run("Да, удобно", "Польша", "сварщик", "5 лет", "нет", "русский свободно", "через 2 месяца",
               "Да, запишите", lang="uz")
    assert s.lang == "ru"
    assert s.slots["country"] == "Polsha"
    assert s.slots["profession"] == "Payvandchi"
    assert s.next_action == "operator_call"
    assert s.interest() == "hot"


def test_busy_callback():
    s, r = run("Hozir bandman, keyinroq", "Ertaga kechqurun")
    assert s.next_action == "call_back"
    assert r[-1].action == "hangup"
    assert "Ertaga kechqurun" in s.callback_time


def test_do_not_call():
    s, r = run("Menga boshqa qo'ng'iroq qilmang")
    assert s.dnc is True
    assert r[-1].action == "hangup"
    assert s.interest() == "cold"


def test_operator_request_transfers():
    s, r = run("Ha", "Operator bilan gaplashmoqchiman")
    assert r[-1].action == "transfer"
    assert r[-1].transfer_summary


def test_visa_guarantee_never_promised():
    s, r = run("Ha", "Vizani 100 foiz kafolat berasizmi?")
    assert r[-1].action == "transfer"
    assert "kafolat bermayman" in r[-1].say


def test_complaint_goes_to_human_as_unclear():
    s, r = run("Sizlar firibgarsizlar, shikoyat qilaman")
    assert r[-1].action == "transfer"
    assert s.interest() == "unclear"


def test_price_question_mid_discovery():
    s, r = run("Ha", "Polsha", "payvandchi", "Narxi qancha?")
    assert s.slots["experience"] is None          # narx savoli tajriba deb yozilmasin
    assert "narx" in r[-1].say.lower()


def test_greeting_has_no_duplicate_words():
    s = DialogSession(call_id="g", lead_name="Aziz")
    text = s.start().say
    assert text.lower().count("agentlig") == 1


def test_price_offer_then_decline_continues():
    s, r = run("Ha", "Narxi qancha turadi?", "Yo'q, kerakmas hozir")
    assert r[1].action == "continue"
    assert "mutaxassis" in r[1].say.lower()


def test_sensitive_data_warning_and_masking():
    s, r = run("Ha", "Pasportim AA1234567")
    assert "pasport" in r[-1].say.lower()
    assert all("1234567" not in t["text"] for t in s.turns)


def test_two_misunderstandings_handoff():
    s, r = run("Ha", "blabla", "qwerty")
    assert r[-1].action == "transfer"
    assert s.handoff_reason == "ikki marta tushunmadi"


def test_silence_twice_ends_call():
    s, r = run("", "")
    assert r[-1].action == "hangup"
    assert s.next_action == "call_back"


def test_robot_question_is_honest():
    s, r = run("Siz robotmisiz?")
    assert "inson emasman" in r[-1].say


def test_operator_busy_creates_callback():
    s, r = run("Operator kerak")
    reply = s.operator_result(accepted=False)
    assert reply.action == "hangup"
    assert s.next_action == "call_back"
