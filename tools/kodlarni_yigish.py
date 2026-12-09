"""Barcha dastur fayllarini bitta papkaga tartib bilan yig'ish.

Natija: Desktop\\AI_Voice_Agent\\Dastur_kodlari\\
  00_OQING.txt            - tartib va har bir faylning vazifasi
  01_Sozlamalar\\...       - raqamlangan nusxalar (o'qish uchun)
  ...
  BARCHA_KOD_bitta_faylda.txt - hamma kod ketma-ket bitta faylda

DIQQAT: bu NUSXALAR. Ishlaydigan kod Proyekt\\ papkasida.
Kodni o'zgartirgandan keyin Kodlarni_yigish.bat ni qayta ishga tushiring.
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
TARGET = PROJECT.parent / "Dastur_kodlari"

# (bo'lim papkasi, bo'lim izohi, [(asl fayl, qisqa izoh), ...])
SECTIONS = [
    ("01_Sozlamalar", "Loyiha sozlamalari: portlar, amoCRM/3CX manzillari, qo'ng'iroq qoidalari.", [
        ("requirements.txt", "Kerakli Python kutubxonalari ro'yxati"),
        (".env.example", "Real amoCRM va 3CX'ga ulanish sozlamalari namunasi"),
        ("app/config.py", "Barcha sozlamalar bir joyda (portlar, tokenlar, field ID, retry, ish vaqti)"),
    ]),
    ("02_Umumiy_yordamchi", "Barcha servislar ishlatadigan ma'lumotlar bazasi yordamchisi.", [
        ("app/common/db.py", "SQLite bilan ishlash (keyinchalik PostgreSQL)"),
    ]),
    ("03_Bilimlar_bazasi", "AI faqat shu yerdagi tasdiqlangan ma'lumotni aytadi.", [
        ("data/knowledge_base.json", "Agentlik ma'lumoti, vakansiyalar, FAQ (shu yerda tahrirlanadi)"),
        ("app/agent/knowledge.py", "Bilimlar bazasini o'qish, muddati o'tgan vakansiyalarni chiqarib tashlash"),
    ]),
    ("04_AI_agent", "Suhbat 'miyasi': tushunish -> gaplar -> holatlar mashinasi.", [
        ("app/agent/nlu.py", "1-qadam: mijoz gapini tushunish (til, niyat, davlat, kasb, maxfiy ma'lumot)"),
        ("app/agent/texts.py", "2-qadam: AI aytadigan barcha gaplar (o'zbek va rus)"),
        ("app/agent/dialog.py", "3-qadam: suhbat mantig'i (INTRO -> DISCOVERY -> INFO -> INTEREST -> END, operatorga uzatish)"),
    ]),
    ("05_Mock_amoCRM", "Soxta amoCRM: lead yaratish, API v4 va webhook taqlidi.", [
        ("app/mock_crm/app.py", "amoCRM API (lead, kontakt, izoh, vazifa) va webhook yuborish"),
        ("app/mock_crm/crm.html", "amoCRM sahifasi (lead yaratish, lead kartasi)"),
    ]),
    ("06_Mock_3CX_telefoniya", "Soxta ATS: qo'ng'iroq, transfer, mijoz telefoni va operator paneli.", [
        ("app/mock_pbx/app.py", "Qo'ng'iroq hayot sikli: jiringlash, javob, band, transfer, eventlar"),
        ("app/mock_pbx/softphone.html", "Mijoz telefoni (robot ovozi, mikrofon)"),
        ("app/mock_pbx/operator.html", "Operator paneli (AI xulosasi, qabul/band)"),
    ]),
    ("07_Backend", "Asosiy tizim: hamma narsani bog'laydi.", [
        ("app/backend/storage.py", "1: Ma'lumotlar bazasi jadvallari (calls, transcript, qualification, audit...)"),
        ("app/backend/crm_client.py", "2: amoCRM connector (o'qish/yozish)"),
        ("app/backend/telephony_client.py", "3: Telefoniya connector (qo'ng'iroq qilish)"),
        ("app/backend/service.py", "4: Biznes mantiq: webhook -> tekshiruv -> navbat -> qo'ng'iroq -> AI -> CRM"),
        ("app/backend/app.py", "5: API endpointlar (/webhooks/amocrm, /telephony/events, /voice/..., /health)"),
    ]),
    ("08_Web_sahifalar", "Laboratoriya bosh sahifasi, dashboard va umumiy dizayn.", [
        ("app/web/home.html", "Laboratoriya bosh sahifasi"),
        ("app/web/dashboard.html", "Dashboard: KPI, qo'ng'iroqlar, transcript, audit"),
        ("app/web/static/lab.css", "Barcha sahifalar uchun umumiy dizayn"),
    ]),
    ("09_Ishga_tushirish", "Laboratoriyani yoqish.", [
        ("run_lab.py", "3 ta servisni (8000, 8001, 8002) bitta buyruq bilan ishga tushirish"),
        ("../Laboratoriya_START.bat", "Ikki marta bosib ishga tushirish fayli"),
    ]),
    ("10_Testlar", "Avtomatik tekshiruvlar.", [
        ("tests/conftest.py", "Test sozlamasi"),
        ("tests/test_dialog.py", "AI suhbat ssenariylari testlari (21 ta)"),
        ("tests/e2e_lab.py", "To'liq oqim testi: amoCRM -> 3CX -> AI -> amoCRM (9 ta ssenariy)"),
        ("../Testlarni_ishga_tushirish.bat", "Testlarni ishga tushirish fayli"),
    ]),
]

FLOW = """
TIZIM QANDAY ISHLAYDI (ketma-ketlik)
------------------------------------
 1. amoCRM'da yangi lead paydo bo'ladi                      -> 05_Mock_amoCRM
 2. amoCRM webhook'ni backend'ga yuboradi                   -> 07_Backend/04 service.py (parse_amocrm_webhook)
 3. Backend lead'ni qayta o'qiydi va tekshiradi             -> 07_Backend/04 service.py (check_eligibility)
    (telefon, dublikat, do-not-call, rozilik)
 4. Qo'ng'iroq navbatga qo'yiladi                           -> service.py (schedule_lead)
 5. Scheduler vaqti kelganda raqam teradi                   -> service.py (scheduler_tick, dial)
 6. 3CX mijozga qo'ng'iroq qiladi                           -> 06_Mock_3CX_telefoniya
 7. Mijoz javob beradi -> AI sessiya boshlanadi             -> service.py (start_voice)
 8. Har bir gap: tushunish -> holat -> javob                -> 04_AI_agent (nlu -> dialog -> texts)
    Javoblar faqat bilimlar bazasidan                       -> 03_Bilimlar_bazasi
 9. Kerak bo'lsa operatorga uzatish                         -> dialog.py (_handoff), operator.html
10. Suhbat tugaydi -> xulosa, baholash                      -> service.py (finalize)
11. Natija amoCRM'ga yoziladi (xato bo'lsa qayta urinadi)   -> service.py (crm_write, flush_outbox)
12. Rahbar natijani dashboard'da ko'radi                    -> 08_Web_sahifalar/dashboard.html
"""


def main() -> None:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir()
    index = [
        "=" * 70,
        "  AI VOICE SALES AGENT - DASTUR KODLARI (tartib bilan)",
        "=" * 70,
        f"Yig'ilgan vaqt: {datetime.now():%d.%m.%Y %H:%M}",
        "",
        "DIQQAT: bu papkadagi fayllar NUSXA - o'qish va o'rganish uchun.",
        "Ishlaydigan kod: Desktop\\AI_Voice_Agent\\Proyekt\\",
        "Kodni Proyekt ichida o'zgartiring, keyin Kodlarni_yigish.bat ni qayta bosing.",
        "",
        "O'QISH TARTIBI: papkalarni 01 dan 10 gacha ketma-ket o'qing.",
        "Hamma kod bitta faylda: BARCHA_KOD_bitta_faylda.txt",
        FLOW,
        "PAPKALAR VA FAYLLAR",
        "-------------------",
    ]
    combined: list[str] = []
    total_files = total_lines = 0
    for folder, about, files in SECTIONS:
        sec_dir = TARGET / folder
        sec_dir.mkdir()
        index += ["", f"[{folder}]  {about}"]
        combined += ["", "#" * 78, f"#  {folder}: {about}", "#" * 78]
        for n, (rel, note) in enumerate(files, 1):
            src = (PROJECT / rel).resolve()
            if not src.exists():
                index.append(f"   (topilmadi: {rel})")
                continue
            # ".env.example" kabi yashirin fayllar Notepad'da ochilishi uchun .txt bo'ladi
            name = f"{n:02d}_{src.name[1:]}.txt" if src.name.startswith(".") else f"{n:02d}_{src.name}"
            shutil.copy2(src, sec_dir / name)
            text = src.read_text(encoding="utf-8")
            lines = text.count("\n") + 1
            total_files += 1
            total_lines += lines
            origin = "AI_Voice_Agent\\" + rel[3:] if rel.startswith("../") else "Proyekt\\" + rel.replace("/", "\\")
            index.append(f"   {name:<34} {note}")
            index.append(f"   {'':<34} asl joyi: {origin}  ({lines} qator)")
            combined += ["", "=" * 78, f"=  {folder}\\{name}", f"=  {note}",
                         f"=  asl joyi: {origin}", "=" * 78, text]
    index += ["", f"Jami: {total_files} ta fayl, {total_lines} qator kod."]
    (TARGET / "00_OQING.txt").write_text("\n".join(index) + "\n", encoding="utf-8")
    (TARGET / "BARCHA_KOD_bitta_faylda.txt").write_text(
        "\n".join(index) + "\n\n" + "\n".join(combined) + "\n", encoding="utf-8")
    print(f"Tayyor: {TARGET}  ({total_files} fayl, {total_lines} qator)")


if __name__ == "__main__":
    main()
