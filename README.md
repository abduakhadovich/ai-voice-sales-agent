# AI Voice Sales Agent

[![CI](https://github.com/abduakhadovich/ai-voice-sales-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/abduakhadovich/ai-voice-sales-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Lidlarga avtomatik qo'ng'iroq qiladigan, **o'zbek tilida** suhbatlashadigan, natijani
**amoCRM**'ga yozadigan va kerak bo'lsa suhbatni **operatorga** uzatadigan ovozli AI agent.

> Hozirgi bosqich: **laboratoriya**. amoCRM va 3CX (IP-telefoniya) mock servislar bilan
> almashtirilgan, shuning uchun hammasi bitta kompyuterda, tashqi hisoblarsiz ishlaydi.

## Imkoniyatlar

- **Suhbat holatlari mashinasi**: `INTRO → DISCOVERY → INFO → INTEREST → END`, istalgan
  joyda `CALLBACK`, `HANDOFF` (operatorga uzatish) va `DNC` (qayta qo'ng'iroq qilmaslik)
- **NLU**: mijoz javobidan ma'lumot ajratish (davlat, kasb, tajriba, til darajasi va h.k.),
  maxfiy ma'lumotlarni (karta, pasport) loglarda yashirish
- **Bilimlar bazasi** (`data/knowledge_base.json`): agent faqat tasdiqlangan ma'lumotni aytadi
- **amoCRM integratsiyasi**: webhook orqali yangi lid → qo'ng'iroq rejasi → natija CRM'ga
- **Telefoniya**: qo'ng'iroq oynasi (soat 9–20), qayta urinishlar, parallel qo'ng'iroqlar limiti
- **Dashboard**: KPI, qo'ng'iroqlar tarixi va audit jurnali

## Arxitektura

```
amoCRM ──webhook──▶ Backend (FastAPI) ──▶ Telefoniya (3CX/Asterisk)
   ▲                   │  AI agent: nlu → dialog → texts
   └──── natija ───────┘  SQLite: qo'ng'iroqlar, audit
```

| Papka | Vazifasi |
|---|---|
| `app/agent` | Suhbat mantiqi: `nlu.py`, `dialog.py`, `knowledge.py`, `texts.py` |
| `app/backend` | FastAPI API, CRM va telefoniya mijozlari, xizmat qatlami |
| `app/mock_crm` | Laboratoriya uchun soxta amoCRM |
| `app/mock_pbx` | Laboratoriya uchun soxta 3CX: softphone va operator paneli |
| `app/web` | Bosh sahifa va dashboard |
| `tests` | Unit va end-to-end testlar |

## Ishga tushirish

Talab: **Python 3.11+**

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run_lab.py --open
```

| Servis | Manzil |
|---|---|
| Backend + AI agent | http://127.0.0.1:8000 |
| Mock amoCRM | http://127.0.0.1:8001 |
| Mock 3CX | http://127.0.0.1:8002 |

Testlar:

```powershell
.venv\Scripts\python -m pytest -q
```

Lint va xavfsizlik tekshiruvlari (CI'dagi bilan bir xil):

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\ruff check .
.venv\Scripts\bandit -r app -ll
.venv\Scripts\pip-audit -r requirements.txt
```

### Docker orqali

Laboratoriya (mock amoCRM va 3CX bilan, `.env` shart emas):

```powershell
docker compose up --build lab
```

Production backend: `.env` da `APP_ENV=production` va barcha sirlar bo'lishi shart, aks holda konteyner ishga
tushmaydi. Port host'da faqat `127.0.0.1:8000` ga ochiladi; tashqariga HTTPS reverse proxy (nginx, Caddy) orqali chiqaring.

```powershell
docker compose --profile prod up --build -d backend
```

Image root bo'lmagan foydalanuvchi bilan ishlaydi, ma'lumotlar `/app/var` volume'ida saqlanadi.

## Sozlamalar

Laboratoriyada `.env` shart emas. Real amoCRM va ATS'ga ulanish uchun `.env.example` faylini
`.env` nomi bilan nusxalang va qiymatlarni kiriting. `.env` Git'ga yuklanmaydi.

## Xavfsizlik

- **Production rejimi** (`APP_ENV=production`): `AMO_TOKEN`, `WEBHOOK_SECRET`, `PBX_API_KEY` va
  `DASHBOARD_PASSWORD` berilmasa, qisqa (16 belgidan kam) yoki lab qiymati bo'lsa, servis ishga tushmaydi
- **Dashboard va `/api/*`**: HTTP Basic login (`DASHBOARD_USER` / `DASHBOARD_PASSWORD`).
  Lab'da parol berilmasa ochiq qoladi, chunki servislar faqat `127.0.0.1`'da ishlaydi
- **`/api/reset`** faqat lab rejimida ishlaydi
- Webhook siri va ATS kaliti `hmac.compare_digest` bilan solishtiriladi (timing attack'dan himoya).
  amoCRM webhook'larni imzolamaydi, shuning uchun `WEBHOOK_SECRET` uzun tasodifiy qiymat bo'lishi kerak.
  Webhook URL'idagi sir loglarga tushmasligi uchun reverse proxy access log'ida query string yashirilsin
- **CI** har push va PR'da: `ruff`, unit + xavfsizlik testlari, laboratoriya e2e testi, `bandit`, `pip-audit` va Docker image
  (sirlarsiz ishga tushmasligi va dashboard login so'rashi tekshiriladi).
  Dependabot kutubxonalarni haftalik yangilab turadi

## Yo'l xaritasi

- [x] Suhbat mantiqi, NLU va bilimlar bazasi
- [x] amoCRM va telefoniya mock'lari bilan to'liq laboratoriya
- [ ] O'zbekcha STT/TTS (nutqni tanish va sintez) ulash
- [ ] LLM bilan javob tuzish (holatlar va xavfsizlik qoidalari kodda qoladi)
- [ ] Real amoCRM va 3CX/Asterisk integratsiyasi
- [ ] Pilot va production

## Litsenziya

[MIT](LICENSE)

## Muallif

**Jasurbek Norpulatov**: [GitHub](https://github.com/abduakhadovich) · [Telegram](https://t.me/abduahadovich)
