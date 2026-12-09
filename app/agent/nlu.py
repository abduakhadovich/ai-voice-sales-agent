"""Oddiy qoidalarga asoslangan NLU (tushunish) moduli.

Laboratoriyada LLM o'rniga kalit so'zlar ishlatiladi. Keyinchalik shu
modul o'rniga LLM (intent + entity extraction) ulanadi: interfeys bir xil
qoladi -> `analyze(text) -> Analysis`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- Normalizatsiya --------------------------------------------------------
_APOSTROPHES = "’‘ʻʼ`´"
_CYR2LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "s", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'",
    "ь": "", "ы": "i", "э": "e", "ю": "yu", "я": "ya", "ў": "o'", "қ": "q",
    "ғ": "g'", "ҳ": "h",
}
_UZ_CYR_ONLY = set("ўқғҳ")
_RU_MARKERS = re.compile(
    r"\b(да|нет|я|не|хочу|работ\w*|здравствуйте|сейчас|можно|удобно|спасибо|"
    r"скажите|сколько|какие|какая|когда|звоните|пожалуйста|оператор\w*|"
    r"меня|мне|есть|был|была|опыт\w*|лет|года?|месяц\w*|в|на|и)\b"
)
_CYRILLIC = re.compile(r"[а-яёўқғҳ]")


def normalize(text: str) -> str:
    t = (text or "").lower().strip()
    for ch in _APOSTROPHES:
        t = t.replace(ch, "'")
    t = t.replace("o'", "o'").replace("g'", "g'")
    return re.sub(r"\s+", " ", t)


def to_latin(text: str) -> str:
    return "".join(_CYR2LAT.get(ch, ch) for ch in text)


def detect_language(text: str) -> str | None:
    """uz / ru / None (aniqlab bo'lmasa)."""
    t = normalize(text)
    if len(t) < 2:
        return None
    if not _CYRILLIC.search(t):
        return "uz" if re.search(r"[a-z]", t) else None
    if any(ch in _UZ_CYR_ONLY for ch in t):
        return "uz"
    if re.search(r"[ыщ]", t) or _RU_MARKERS.search(t):
        return "ru"
    # "Польша" kabi bitta kirill so'z: tilni aniqlab bo'lmaydi -> joriy til saqlanadi
    return None


# --- Kalit so'zlar ---------------------------------------------------------
# Har bir ro'yxat ham lotin (o'zbek), ham kirill (rus) bo'laklarini o'z ichiga
# oladi. Moslik "so'z boshidan" tekshiriladi.
INTENT_KEYWORDS: dict[str, list[str]] = {
    "stop_dnc": [
        "qo'ng'iroq qilmang", "qongiroq qilmang", "boshqa qo'ng'iroq", "bezovta qilmang",
        "raqamimni o'chir", "o'chirib tashlang", "не звоните", "больше не звон",
        "не беспокойте", "удалите мой номер",
    ],
    "operator": [
        "operator", "jonli odam", "odam bilan", "inson bilan", "menejer", "mutaxassis bilan gaplash",
        "оператор", "живым человек", "с человеком", "менеджер", "соедините",
    ],
    "complaint": [
        "shikoyat", "aldad", "firibgar", "aldamchi", "jinoyat", "жалоб", "обман",
        "мошенни", "развод",
    ],
    "legal": [
        "shartnoma", "sud", "huquq", "qonun", "advokat", "prokuratura", "договор",
        "суд", "юрист", "адвокат", "закон",
    ],
    "refund": ["pulimni qaytar", "qaytarib ber", "qaytarish", "вернуть деньги", "возврат"],
    "visa_guarantee": [
        "kafolat", "aniq viza", "100 foiz", "yuz foiz", "vizani berasiz", "гарант",
        "точно дадут", "100 процент",
    ],
    "angry": [
        "jahlim", "asabim", "jinni", "bosh qotirma", "tinch qo'y", "надоел", "отстаньте",
        "достали", "бесит",
    ],
    "price": [
        "narx", "qancha turadi", "qancha pul", "to'lov", "pul to'la", "xizmat haqi",
        "цена", "стоимост", "сколько стоит", "оплат", "сколько денег",
    ],
    "trust": [
        "ishonch", "litsenziya", "rasmiymi", "aldashmaydi", "qayerdasiz", "ofis",
        "лиценз", "официальн", "можно доверять", "где вы находитесь", "офис",
    ],
    "robot": [
        "robotmisiz", "robot", "odammisiz", "sun'iy intellekt", "робот",
        "вы человек", "искусственный интеллект",
    ],
    "repeat": [
        "tushunmadim", "qaytaring", "yana bir bor", "eshitmadim", "nima dedingiz",
        "не понял", "повторите", "не расслышал", "что вы сказали",
    ],
    "vacancy_question": [
        "qanday ish", "vakansiya", "qanaqa ish", "maosh", "oylik", "ish haqi",
        "ваканси", "какая работа", "какие работы", "зарплат",
    ],
    "busy_later": [
        "keyinroq", "hozir bandman", "hozir band", "vaqtim yo'q", "keyin gaplash",
        "keyin qo'ng'iroq", "ishdaman", "rulda", "позже", "занят", "нет времени",
        "перезвоните", "неудобно",
    ],
    "consult": [
        "yozib qo'y", "yozing", "konsultatsiya", "mutaxassis", "batafsil", "qo'ng'iroq qilsin",
        "запишите", "консультац", "специалист", "подробн", "пусть позвонит",
    ],
    "info_only": [
        "faqat ma'lumot", "umumiy ma'lumot", "telegram", "yuboring", "sms yubor",
        "только информац", "отправьте", "пришлите", "телеграм",
    ],
    "not_interested": [
        "kerak emas", "qiziqmayman", "qiziqtirmaydi", "xohlamayman", "fikrimdan qaytdim",
        "не интересно", "не нужно", "не надо", "передумал", "не хочу",
    ],
    "affirm": [
        "ha", "xa", "albatta", "mayli", "bo'ladi", "qulay", "gaplashamiz", "to'g'ri",
        "bor", "ishlaganman", "xo'p", "ok", "okay", "da", "да", "конечно", "удобно",
        "хорошо", "можно", "давайте", "ладно", "был", "работал", "есть",
    ],
    "deny": [
        "yo'q", "yoq", "emas", "noqulay", "ishlamaganman", "bilmayman", "нет", "не был",
        "не работал", "нету", "не знаю",
    ],
}

COUNTRIES: dict[str, list[str]] = {
    "Germaniya": ["germaniya", "germaniy", "германи"],
    "Polsha": ["polsha", "польш"],
    "Janubiy Koreya": ["janubiy koreya", "koreya", "корея", "корее", "корею", "кореи"],
    "Buyuk Britaniya": ["britaniya", "angliya", "англи", "британи", "великобритан"],
    "Yaponiya": ["yaponiya", "япони"],
    "Turkiya": ["turkiya", "турци"],
    "Chexiya": ["chexiya", "чехи"],
    "BAA": ["baa", "dubay", "amirlik", "дубай", "эмират", "оаэ"],
    "Rossiya": ["rossiya", "russiya", "россия", "россии", "рф"],
    "Litva": ["litva", "литв"],
    "Latviya": ["latviya", "латви"],
}

PROFESSIONS: dict[str, list[str]] = {
    "Haydovchi": ["haydovchi", "shofyor", "voditel", "водител", "шофер", "дальнобой"],
    "Quruvchi": ["quruvchi", "qurilish", "stroitel", "строител", "стройк"],
    "Payvandchi": ["payvand", "svarshik", "сварщ", "сварк"],
    "Oshpaz": ["oshpaz", "povar", "повар"],
    "Ofitsiant": ["ofitsiant", "официант"],
    "Tibbiyot xodimi": ["hamshira", "shifokor", "medsestra", "медсестр", "врач"],
    "Qishloq xo'jaligi": ["ferma", "dehqon", "qishloq", "issiqxona", "meva ter", "теплиц",
                          "сельск", "ферм", "сбор ягод"],
    "Zavod ishchisi": ["zavod", "fabrika", "ishlab chiqarish", "завод", "фабрик", "производств"],
    "Omborchi": ["ombor", "sklad", "склад"],
    "Tikuvchi": ["tikuvchi", "tikuv", "швея", "швей"],
    "Elektrik": ["elektrik", "электрик"],
    "Santexnik": ["santexnik", "сантехник"],
    "Dasturchi (IT)": ["dasturchi", "programmist", "программист", "айти"],
    "Parvarishchi": ["qariyalar", "parvarish", "sidelka", "сиделк", "уход за"],
    "Mehmonxona xodimi": ["mehmonxona", "otel", "отел", "гостиниц"],
    "Tozalash xodimi": ["farrosh", "tozalash", "уборк", "клининг", "уборщ"],
}

LANGUAGES: dict[str, list[str]] = {
    "ingliz": ["ingliz", "english", "англ"],
    "nemis": ["nemis", "german", "немец"],
    "rus": ["rus tili", "ruscha", "rus", "русск"],
    "koreys": ["koreys", "корейск"],
    "turk": ["turk tili", "turkcha", "турецк"],
    "polyak": ["polyak", "польск"],
    "yapon": ["yapon", "японск"],
}
LEVELS: dict[str, list[str]] = {
    "boshlang'ich": ["boshlang'ich", "ozgina", "biroz", "a1", "a2", "немного", "начальн", "чуть"],
    "o'rta": ["o'rta", "o'rtacha", "b1", "b2", "средн"],
    "yaxshi": ["yaxshi", "erkin", "c1", "c2", "свободн", "хорош", "отличн"],
}

SENSITIVE = re.compile(
    r"(\b[a-z]{2}\s?\d{7}\b)"          # pasport: AA1234567
    r"|(\b\d{14}\b)"                    # JShShIR
    r"|(\b(?:\d[ -]?){16}\b)"           # bank karta
    r"|(sms\s?kod|смс\s?код|parol|пароль|cvv)",
    re.IGNORECASE,
)
_LONG_DIGITS = re.compile(r"\d[\d -]{6,}\d")


def mask_sensitive(text: str) -> str:
    """Transcriptga yozishdan oldin uzun raqamlarni yashirish."""
    return _LONG_DIGITS.sub("***", SENSITIVE.sub("***", text or ""))


def _contains(haystacks: tuple[str, str], needle: str) -> bool:
    # So'z boshidan moslik: "ha" -> "ha", lekin "shahar" emas.
    # Qisqa so'zlar (<=3 harf) to'liq so'z sifatida: "ha" "haydovchi"ga mos kelmaydi.
    # Uzunroqlari o'zak sifatida: "narx" -> "narxi", "narxlar".
    pattern = r"(?<![\w'])" + re.escape(needle)
    if len(needle) <= 3:
        pattern += r"(?![\w'])"
    return any(re.search(pattern, h) for h in haystacks)


def _match_dict(haystacks: tuple[str, str], table: dict[str, list[str]]) -> list[str]:
    return [name for name, keys in table.items() if any(_contains(haystacks, k) for k in keys)]


@dataclass
class Analysis:
    text: str
    language: str | None
    intents: set[str] = field(default_factory=set)
    countries: list[str] = field(default_factory=list)
    professions: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    level: str | None = None
    years: int | None = None
    start_time: str | None = None
    sensitive: bool = False
    is_silence: bool = False

    def has(self, *names: str) -> bool:
        return any(n in self.intents for n in names)


def _start_time(h: tuple[str, str]) -> str | None:
    low, lat = h
    if any(_contains(h, k) for k in ["hozir", "darhol", "tezroq", "shu oy", "imkon qadar", "сразу",
                                     "сейчас", "как можно скорее", "срочно"]):
        return "darhol"
    m = re.search(r"(\d+)\s*(oy|месяц)", low) or re.search(r"(\d+)\s*(oy)", lat)
    if m:
        return f"{m.group(1)} oy ichida"
    for keys, value in [
        (["keyingi oy", "kelasi oy", "следующем месяце", "через месяц"], "keyingi oy"),
        (["bahor", "весн"], "bahorda"),
        (["yoz", "yozda", "yozga", "летом", "лето"], "yozda"),
        (["kuz", "kuzda", "осен"], "kuzda"),
        (["qishda", "qishga", "зимой", "зима"], "qishda"),
        (["kelasi yil", "keyingi yil", "следующем году"], "kelasi yil"),
        (["bilmayman", "hali aniq emas", "не знаю", "пока не знаю"], "aniq emas"),
    ]:
        if any(_contains(h, k) for k in keys):
            return value
    return None


def analyze(text: str) -> Analysis:
    low = normalize(text)
    lat = to_latin(low)
    h = (low, lat)
    a = Analysis(text=text or "", language=detect_language(text or ""))
    if not low or low in {"...", "-", "."}:
        a.is_silence = True
        return a

    for intent, keys in INTENT_KEYWORDS.items():
        if any(_contains(h, k) for k in keys):
            a.intents.add(intent)
    # "kerak emas" -> deny ham, lekin "affirm" emas
    if "not_interested" in a.intents:
        a.intents.discard("affirm")
    if "deny" in a.intents and "affirm" in a.intents:
        # "yo'q, ishlamaganman" / "bor" kabi aralash holatda inkorni ustun qo'yamiz
        if re.search(r"(?<![\w'])(yo'q|yoq|нет|не был|не работал|ishlamaganman)", lat + " " + low):
            a.intents.discard("affirm")
        else:
            a.intents.discard("deny")

    a.countries = _match_dict(h, COUNTRIES)
    a.professions = _match_dict(h, PROFESSIONS)
    a.languages = _match_dict(h, LANGUAGES)
    levels = _match_dict(h, LEVELS)
    a.level = levels[-1] if levels else None
    m = re.search(r"(\d{1,2})\s*(yil|год|лет)", low) or re.search(r"(\d{1,2})\s*yil", lat)
    if m:
        a.years = int(m.group(1))
    a.start_time = _start_time(h)
    a.sensitive = bool(SENSITIVE.search(low))
    return a
