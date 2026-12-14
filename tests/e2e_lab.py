"""To'liq oqim testi (laboratoriya ishlab turgan bo'lishi kerak).

    .venv\\Scripts\\python tests\\e2e_lab.py

amoCRM lead -> webhook -> navbat -> 3CX qo'ng'iroq -> AI suhbat -> amoCRM natija
"""
from __future__ import annotations

import sys
import time

import httpx

sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolida emoji chiqishi uchun

B, CRM, PBX = "http://127.0.0.1:8000", "http://127.0.0.1:8001", "http://127.0.0.1:8002"
c = httpx.Client(timeout=20)
OK = True


def check(cond: bool, msg: str) -> None:
    global OK
    print(("  [OK]   " if cond else "  [XATO] ") + msg)
    OK = OK and cond


def wait(fn, timeout=15, step=0.5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


def lead(lead_id):
    return next((x for x in c.get(f"{CRM}/ui/api/leads").json() if x["id"] == lead_id), None)


def create(name, phone, lang="uz", consent=True):
    return c.post(f"{CRM}/ui/api/leads", json={"name": name, "phone": phone, "preferred_language": lang,
                                                "consent": consent}).json()["id"]


def ringing_call(phone):
    def f():
        for call in c.get(f"{PBX}/ui/api/state").json()["calls"]:
            if call["to"] == phone and call["state"] == "ringing":
                return call
    return wait(f)


def pbx_call(cid):
    return next(x for x in c.get(f"{PBX}/ui/api/state").json()["calls"] if x["id"] == cid)


def talk(cid, *lines):
    for line in lines:
        state = c.post(f"{PBX}/ui/api/calls/{cid}/say", json={"text": line}).json()
        print(f"     mijoz: {line!r:45} -> AI: {state['messages'][-1]['text'][:90]}")
    return state


print("\n0) Tozalash va holat")
c.post(f"{B}/api/reset")
h = c.get(f"{B}/health").json()
check(h["amocrm"] and h["telephony"], f"health: {h}")

print("\n1) Asosiy ssenariy: o'zbekcha, hot lead, konsultatsiya")
lid = create("Aziz Karimov", "+998901112233")
call = ringing_call("+998901112233")
check(call is not None, "softphone jiringladi (webhook -> navbat -> 3CX)")
st = c.post(f"{PBX}/ui/api/calls/{call['id']}/answer").json()
check("virtual yordamchi" in st["messages"][-1]["text"], "AI o'zini virtual yordamchi deb tanishtirdi")
st = talk(call["id"], "Ha, qulay", "Germaniya", "Ombor ishchisi", "Ha, 2 yil", "Yo'q", "Nemis tili ozgina",
          "Hozir, tezroq", "Ha, yozib qo'ying")
check(st["state"] == "ended", "AI suhbatni yakunladi")
L = wait(lambda: (lambda x: x if x and x["fields"].get("AI qualification") and x["tasks"] else None)(lead(lid)))
check(L is not None, "amoCRM yangilandi")
if L:
    f = L["fields"]
    check(f.get("AI call status") == "completed", f"AI call status = {f.get('AI call status')}")
    check(f.get("Target country") == "Germaniya", f"Target country = {f.get('Target country')}")
    check(f.get("AI qualification") == "hot", f"AI qualification = {f.get('AI qualification')}")
    check(f.get("Next action") == "operator_call", f"Next action = {f.get('Next action')}")
    check(L["status_id"] == 104, f"bosqich = {L['status']}")
    check("AI-hot" in L["tags"], f"teglar = {L['tags']}")
    check(any("AI qo'ng'iroq xulosasi" in n["text"] for n in L["notes"]), "xulosa izohi yozildi")
    check(any("Konsultatsiya" in t["text"] for t in L["tasks"]), "operator uchun vazifa ochildi")

print("\n2) Webhook dublikati: takror webhook qo'ng'iroq yaratmasligi")
form = {"leads[add][0][id]": str(lid), "leads[add][0][status_id]": "101", "leads[add][0][pipeline_id]": "7001"}
c.post(f"{B}/webhooks/amocrm?secret=lab-webhook-secret", data=form)
time.sleep(1.5)
calls = [x for x in c.get(f"{B}/api/calls").json() if x["lead_id"] == lid]
check(len(calls) == 1, f"lead uchun qo'ng'iroqlar soni = {len(calls)}")
r = c.post(f"{B}/webhooks/amocrm?secret=NOTOGRI", data=form)
check(r.status_code == 401, "noto'g'ri secret bilan webhook rad etildi")

print("\n3) Ruscha suhbat + operatorga uzatish (operator qabul qiladi)")
lid2 = create("Ivan Petrov", "+998935554433", lang="ru")
call = ringing_call("+998935554433")
c.post(f"{PBX}/ui/api/calls/{call['id']}/answer")
st = talk(call["id"], "Да, удобно", "Польша", "Соедините с оператором")
check(st["state"] == "transfer_pending", "qo'ng'iroq operatorga uzatilmoqda")
check("Davlat: Polsha" in (st["transfer"] or {}).get("summary", ""), "operator AI xulosasini ko'radi")
st = c.post(f"{PBX}/ui/api/operator/{call['id']}/accept").json()
check(st["state"] == "with_operator", "operator qabul qildi")
c.post(f"{PBX}/ui/api/operator/{call['id']}/hangup")
L = wait(lambda: (lambda x: x if x and x["fields"].get("AI call status") == "handoff" and x["tasks"] else None)(lead(lid2)))
check(L is not None and L["status_id"] == 103, "amoCRM: handoff, 'Operator bilan ishlash' bosqichi")

print("\n4) Operator band -> callback vazifasi")
lid3 = create("Dilnoza", "+998977778899")
call = ringing_call("+998977778899")
c.post(f"{PBX}/ui/api/calls/{call['id']}/answer")
talk(call["id"], "Ha", "Narxi qancha turadi?", "Ha")
st = c.post(f"{PBX}/ui/api/operator/{call['id']}/decline").json()
check(st["state"] == "ended" and "band" in st["messages"][-2]["text"], "AI mijozga operator bandligini aytdi")
L = wait(lambda: (lambda x: x if x and x["fields"].get("Next action") == "call_back" else None)(lead(lid3)))
check(L is not None, "amoCRM: next_action = call_back")

print("\n5) Do-not-call")
lid4 = create("Bekzod", "+998994445566")
call = ringing_call("+998994445566")
c.post(f"{PBX}/ui/api/calls/{call['id']}/answer")
talk(call["id"], "Menga boshqa qo'ng'iroq qilmang")
L = wait(lambda: (lambda x: x if x and "do-not-call" in x["tags"] else None)(lead(lid4)))
check(L is not None and L["status_id"] == 143, "amoCRM: do-not-call tegi va yopilgan bosqich")
lid5 = create("Bekzod (takror)", "+998994445566")
L = wait(lambda: (lambda x: x if x and x["notes"] else None)(lead(lid5)))
check(L is not None and "do-not-call" in L["notes"][0]["text"], "shu raqamga yangi lead -> qo'ng'iroq qilinmadi")

print("\n6) Band raqam (0000) -> retry rejalashtirildi")
lid6 = create("Band", "+998901230000")
L = wait(lambda: (lambda x: x if x and any("band" in n["text"] for n in x["notes"]) else None)(lead(lid6)), timeout=20)
check(L is not None, "izoh: 'mijoz band (1/3). Keyingi urinish ...'")

print("\n7) Noto'g'ri raqam (9999) -> retry yo'q, tekshirish vazifasi")
lid7 = create("Xato raqam", "+998901239999")
L = wait(lambda: (lambda x: x if x and x["tasks"] else None)(lead(lid7)), timeout=20)
check(L is not None and L["fields"].get("AI call status") == "failed", "AI call status = failed + vazifa")

print("\n8) Rozilik yo'q -> qo'ng'iroq qilinmaydi")
lid8 = create("Rozilik yo'q", "+998901110000", consent=False)
L = wait(lambda: (lambda x: x if x and x["notes"] else None)(lead(lid8)))
check(L is not None and "rozilik" in L["notes"][0]["text"], "izoh: rozilik qayd etilmagan")

print("\n9) KPI")
k = c.get(f"{B}/api/kpi").json()
print("   ", {x: k[x] for x in ["attempts", "answered", "contact_rate", "conversations", "handoff_rate",
                               "crm_write_success", "latency_avg_ms", "do_not_call"]})
check(k["crm_write_success"] == 100.0, "barcha CRM yozuvlari muvaffaqiyatli")

print("\nNATIJA:", "HAMMASI O'TDI ✅" if OK else "XATOLAR BOR ❌")
sys.exit(0 if OK else 1)
