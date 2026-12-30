# Kunlik yangiliklar hisoboti (Telegram bot)

## Nima qiladi

- Siz obuna bo'lgan barcha **broadcast-kanallardan** har kuni soat **00:00** da (Asia/Tashkent) oldingi kun xabarlarini yig'adi.
- **AI (LLM)** yordamida faqat muhim yangilik / foydali ma'lumotlarni tanlaydi va o'zbek tilida qisqa xulosalar + manba havolalari bilan hisobot tuzadi.
- Tayyor hisobotni siz tanlagan **guruhga** yuboradi.
- Keraksiz kanallarni **Saqlangan xabarlar**ga yoziladigan buyruqlar bilan istalgan vaqtda o'chirib/yoqib turasiz.

## Muhim tushuncha

BotFather botlari boshqa kanallar tarixini o'qiy olmaydi. Shuning uchun bu yerda sizning
Telegram akkauntingiz (`API_ID` + `API_HASH` + telefon/kod) orqali ishlaydigan yechim ishlatiladi:

- kanallar **sizning akkauntingiz** nomidan o'qiladi;
- hisobot ham **sizning akkauntingizdan** guruhga yuboriladi (botni guruhga qo'shish shart emas);
- barcha boshqaruv buyruqlari **Saqlangan xabarlar** (Saved Messages) ga yoziladi.

## 1. O'rnatish

Loyiha papkasida terminal oching:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

`.env` faylida `API_ID` va `API_HASH` allaqachon kiritilgan. Qolgan sozlamalar:

| O'zgaruvchi | Izoh |
|---|---|
| `PHONE` | Telefon raqam (`+998...`). `setup` paytida o'zi yoziladi. |
| `TIMEZONE` | Hisobot vaqti uchun zona, standart `Asia/Tashkent`. |
| `LLM_API_KEY` | AI xizmati kaliti. **Bo'sh bo'lsa** oddiy kalit so'z filtri ishlatiladi. |
| `LLM_BASE_URL` | OpenAI-mos API manzili (standart `https://api.openai.com/v1`). |
| `LLM_MODEL` | Model nomi (standart `gpt-4o-mini`). |

### AI (LLM) sozlash — ixtiyoriy, lekin tavsiya etiladi

`LLM_API_KEY=...` ni `.env` ga yozib qo'ying. OpenAI-mos endpoint ishlaydigan har qanday xizmat mos keladi:

| Xizmat | `LLM_BASE_URL` | `LLM_MODEL` (namuna) |
|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` (yoki boshqa) |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| Google Gemini (AI Studio) | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.5-flash-lite` |
| Ollama (lokal) | `http://localhost:11434/v1` | `qwen2.5:7b` (kalit: `ollama`) |

Model nomlari vaqt o'tishi bilan o'zgaradi — provayder hujjatidan tekshiring.
Gemini uchun eski `gemini-2.0-flash` / `gemini-2.5-flash` yangi kalitlarga yopilgan bo'lishi mumkin;
ishlamasa `gemini-3.5-flash-lite` yoki `gemini-flash-lite-latest` dan foydalaning.
`LLM_BASE_URL` — bu **API manzili**, `https://aistudio.google.com/api-keys` kabi sahifa havolasi emas.
AI o'chiq bo'lsa ham bot ishlaydi: xabarlar kalit so'zlar asosida tanlanadi va hisobotda
"AI o'rniga oddiy filtr" deb ko'rsatiladi.

## 2. Birinchi sozlash (bir marta)

```powershell
.\.venv\Scripts\python bot.py setup
```

1. Telefon raqamni kiritasiz (agar `.env` da bo'lmasa).
2. Telegram ilovangizga kelgan kodni (2FA bo'lsa — parolni) kiritasiz.
3. Guruhlar ro'yxatidan hisobot yuboriladigan guruhni tanlaysiz (raqami yoki `@username`).
4. Kanallar ro'yxatidan hisobotga **kirmasligi kerak** bo'lganlarini raqami bilan belgilaysiz.

Sessiya `data/telethon.session` faylida saqlanadi — keyingi ishga tushirishlarda kod so'ralmaydi.

## 3. Ishga tushirish

```powershell
.\.venv\Scripts\python bot.py run
```

- Bot uzluksiz ishlaydi va har kuni **00:00** da oldingi kun (00:00–00:00) uchun hisobot yuboradi.
- Kompyuter o'chib qolgan bo'lsa: bot qayta ishga tushganda o'tkazib yuborilgan hisobotni darhol yuboradi.
- Boshqa terminal oynasida sinov hisoboti: `python bot.py report` (Saqlangan xabarlarga keladi).
- Kanallar ro'yxati: `python bot.py channels`.

### Doimiy ishlashi uchun (Windows Task Scheduler)

1. Task Scheduler → **Create Task**.
2. **Triggers**: *At log on* (yoki *At startup*).
3. **Actions → New**:
   - Program: `...\tg_bot_daily_news\.venv\Scripts\python.exe`
   - Arguments: `bot.py run`
   - Start in: `...\tg_bot_daily_news`
4. **Settings**: "If the task is already running, do not start a new instance" ni belgilang.

Kompyuter 00:00 da yoniq va internatga ulangan bo'lishi kerak.

## Buyruqlar (Saqlangan xabarlarga yoziladi)

| Buyruq | Vazifasi |
|---|---|
| `/channels` | Kanallar ro'yxati va holati (✅/❌) |
| `/off 2 5` | 2 va 5-kanallarni hisobotdan chiqarish |
| `/on 2` | Kanalni qayta yoqish |
| `/sync` | Kanallar ro'yxatini Telegramdan yangilash |
| `/group` | Guruhlar ro'yxati |
| `/group 2` yoki `/group @username` | Hisobot guruhi tanlash |
| `/report` | So'nggi 24 soat uchun sinov hisoboti (shu yerga keladi) |
| `/send` | Kechagi kun hisobotini guruhga hozir yuborish |
| `/status` | Guruh, kanallar, AI va keyingi hisobot vaqti |
| `/help` | Yordam |

Yangi kanalga obuna bo'lsangiz, u `/channels` yoki `/sync` dan keyin ro'yxatga qo'shiladi va
standart holatda **yoqilgan** bo'ladi. Kerak bo'lmasa `/off` bilan o'chirasiz.

## Serverda 24/7 ishlatish (kompyutersiz)

Ha, botni arzon Linux VPS'da (masalan, Ubuntu 22.04/24.04, 1 vCPU, 512 MB–1 GB RAM yetadi)
uzluksiz ishlatish mumkin. Kompyuteringiz o'chirilsa ham bot serverda ishlayveradi.

Muhim qoidalar:

- **`data/` papkasini kompyuterdan serverga ko'chirmang** — serverda `setup` ni qaytadan
  bajarib, o'z sessiyasini yaratasiz (kod telefoningizga keladi).
- Bitta akkauntda hisobot ikki marta yuborilmasligi uchun botni **yo kompyuterda, yo serverda**
  bittasini ishga tushiring.
- Serverdagi `.env` faylida `PHONE`, `API_ID`, `API_HASH`, `LLM_API_KEY` bo'lishi kerak;
  fayl huquqi `chmod 600 .env` bo'lsin.
- VPS provayderida Telegram API ochiq bo'lsin (ba'zi provayderlarda bloklangan bo'ladi —
  `setup` paytida ulanish xatosi chiqsa, boshqa provayder tanlang).

### A variant (tavsiya): Docker Compose

**1) Loyihani serverga yuborish** (lokal kompyuterda, PowerShell).
`.env`, `.venv` va `data` arxivga qo'shilmaydi — `.env` ni serverda o'zimiz to'ldiramiz:

```powershell
tar -czf bot.tar.gz --exclude=.venv --exclude=data --exclude=__pycache__ --exclude=.env .
scp bot.tar.gz user@SERVER_IP:~
```

**2) Serverda (SSH orqali):**

```bash
# Loyihani ochish
mkdir -p ~/tg_bot_daily_news && tar -xzf ~/bot.tar.gz -C ~/tg_bot_daily_news
cd ~/tg_bot_daily_news

# Docker o'rnatish
sudo apt update && sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER   # SSH dan chiqib, qayta kiring va davom eting

# .env ni to'ldirish (API_ID, API_HASH, PHONE, LLM_API_KEY)
cp .env.example .env
nano .env

# Image yig'ish va bir marta interaktiv sozlash (Telegram kodi, guruh, kanallar)
docker compose build
docker compose run --rm bot python bot.py setup

# Doimiy ishga tushirish
docker compose up -d
docker compose logs -f          # loglarni kuzatish (chiqish: Ctrl+C)
```

- `restart: unless-stopped` tufayli server qayta yuklansa ham bot o'zi ishga tushadi.
- Sessiya/baza/loglar `./data` papkasida saqlanadi (konteyner yangilansa ham yo'qolmaydi).
- Yangilash: fayllarni almashtirib `docker compose up -d --build`.

### B variant: Docker'siz (systemd)

Avval A variantning 1-qadamidagi kabi loyiha arxivini serverga yuborib, `~/tg_bot_daily_news`
ga chiqarib oling. Keyin serverda:

```bash
# 1. Python va loyiha fayllari
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
sudo useradd --system --create-home --home-dir /opt/tg_bot_daily_news --shell /usr/sbin/nologin dailynews
sudo cp -r ~/tg_bot_daily_news /opt/tg_bot_daily_news
sudo cp /opt/tg_bot_daily_news/.env.example /opt/tg_bot_daily_news/.env
sudo nano /opt/tg_bot_daily_news/.env   # API_ID, API_HASH, PHONE, LLM_API_KEY
sudo chown -R dailynews:dailynews /opt/tg_bot_daily_news
sudo chmod 600 /opt/tg_bot_daily_news/.env

# 2. Virtual muhit
sudo python3 -m venv /opt/tg_bot_daily_news/.venv
sudo /opt/tg_bot_daily_news/.venv/bin/pip install -r /opt/tg_bot_daily_news/requirements.txt

# 3. Bir marta sozlash (telefon, kod, guruh, kanallar)
cd /opt/tg_bot_daily_news
sudo -u dailynews .venv/bin/python bot.py setup

# 4. systemd xizmati
sudo cp deploy/dailynews.service /etc/systemd/system/dailynews.service
sudo systemctl daemon-reload
sudo systemctl enable --now dailynews
sudo journalctl -u dailynews -f   # loglar
```

Foydali buyruqlar: `sudo systemctl restart dailynews`, `sudo systemctl status dailynews`.

## Fayllar

| Yo'l | Izoh |
|---|---|
| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Serverda Docker orqali 24/7 ishlatish uchun |
| `deploy/dailynews.service` | Docker'siz serverda systemd xizmati |
| `bot.py` | Kirish nuqtasi: `setup`, `run`, `report`, `channels` |
| `app/` | Kod: sozlamalar, baza, dialoglar, LLM, hisobot, buyruqlar, setup |
| `.env` | Maxfiy sozlamalar (hech kimga bermang, git'ga qo'shmang) |
| `data/telethon.session` | Telegram sessiyasi (akkauntga to'liq kirish huquqi — maxfiy!) |
| `data/bot.db` | Tanlangan guruh/kanallar va hisobot sanasi (SQLite) |
| `data/bot.log` | Log fayli |

## Eslatmalar

- Bitta sessiya bilan botni ikki nusxada bir vaqtda ishga tushirmang.
- Hisobot uzun bo'lsa (4096 belgidan ortiq), Telegram bir nechta xabarga bo'lib yuboradi.
- AI xizmati ishlamay qolsa, bot oddiy filtrga o'tib baribir hisobot yuboradi.
- **Xavfsizlik:** `API_HASH` va session faylini hech kimga ko'rsatmang. Chatda yuborilgan
  `API_HASH` ni `my.telegram.org` → *API development tools* bo'limida yangilab (revoke) qo'yish tavsiya etiladi.
