from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx

from .config import Settings
from .models import ReportMessage

logger = logging.getLogger("dailynews")

CHUNK_MAX_CHARS = 5500
CHUNK_MAX_ITEMS = 40
MAX_ITEM_SUMMARY_CHARS = 500

SYSTEM_PROMPT = """Siz Telegram kanallari uchun tajribali yangiliklar muharririsiz. \
Vazifangiz: berilgan xabarlardan foydalanuvchi uchun HAQIQATAN muhim yangilik yoki foydali ma'lumot \
bo'lganlarini tanlab, ularning qisqa xulosasini yozish.

Qoidalar:
- Faqat muhim yangilik, rasmiy e'lon, foydali maslahat yoki ma'lumot, muhim o'zgarish, voqea-hodisalarni tanlang.
- Reklama, homiylik, obuna chaqiriqlari, salomlashish, hazil/mem, takroriy postlar, shaxsiy fikr-mulohazalar, \
so'rovnomalar, mazmunsiz postlarni TASHLAB KETING.
- Har bir tanlangan xabar uchun o'zbek tilida 1-2 gapdan iborat aniq va qisqa xulosa yozing \
(nima bo'ldi, kim, qachon/muddat, narx kabi muhim tafsilotlar bilan). Sarlavha, hashtag yoki emoji qo'shmang.
- Faqat ro'yxatdagi [n] raqamlaridan foydalaning, ro'yxatda yo'q raqamni o'ylab topmang.
- Javobni FAQAT quyidagi ko'rinishdagi JSON qilib qaytaring:
{"items":[{"n":3,"summary":"..."}]}
- Muhim xabar bo'lmasa: {"items":[]}"""


class LLMCallError(RuntimeError):
    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


def normalize_whitespace(text: str, max_chars: int | None = None) -> str:
    text = " ".join((text or "").split())
    if max_chars and len(text) > max_chars:
        cut = text[: max_chars - 1]
        if " " in cut[max(0, len(cut) - 60):]:
            cut = cut[: cut.rfind(" ")]
        text = cut.rstrip(" ,;:-") + "…"
    return text


def truncate_words(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut[limit // 2:]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:-") + "…"


def clean_summary(value) -> str:
    if not isinstance(value, str):
        return ""
    s = " ".join(value.split())
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = s.lstrip("-–—•*· ").strip()
    s = re.sub(r"^#+\s*", "", s)
    if len(s) > MAX_ITEM_SUMMARY_CHARS:
        s = truncate_words(s, MAX_ITEM_SUMMARY_CHARS - 1)
    return s


# --------------------------------------------------------------------------
# LLM
# --------------------------------------------------------------------------
async def _call_llm(http: httpx.AsyncClient, settings: Settings, system: str, user: str) -> str:
    url = f"{settings.llm_base_url}/chat/completions"
    payload = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 1800,
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    last_exc: Exception | None = None
    for attempt in (1, 2):
        try:
            resp = await http.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                body = " ".join(resp.text[:200].split())
                retryable = resp.status_code in (408, 409, 429) or resp.status_code >= 500
                raise LLMCallError(
                    f"LLM HTTP {resp.status_code}: {body}", retryable=retryable
                )
            if "json" not in (resp.headers.get("content-type") or "").lower():
                raise LLMCallError(
                    "LLM manzili noto'g'ri: JSON o'rniga HTML javob keldi "
                    f"({settings.llm_base_url}). LLM_BASE_URL API manzili bo'lishi kerak, sayt havolasi emas.",
                    retryable=False,
                )
            try:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMCallError(f"LLM javobi kutilmagan formatda: {exc}") from exc
            if isinstance(content, list):
                content = "".join(
                    str(p.get("text", "")) for p in content if isinstance(p, dict)
                )
            return str(content or "")
        except (httpx.HTTPError, LLMCallError) as exc:
            last_exc = exc
            retryable = getattr(exc, "retryable", True)
            if attempt == 1 and retryable:
                await asyncio.sleep(1.5)
                continue
            break
    raise LLMCallError(f"LLM so'rovi muvaffaqiyatsiz: {last_exc}", retryable=False)


def parse_llm_items(content: str, valid_ids: set[int]) -> list[tuple[int, str]]:
    text = (content or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMCallError("LLM javobida JSON topilmadi")
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMCallError(f"LLM JSON xatosi: {exc.msg}") from exc
    raw_items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(raw_items, list):
        raise LLMCallError("LLM javobida 'items' ro'yxati yo'q")

    result: list[tuple[int, str]] = []
    seen_n: set[int] = set()
    seen_summary: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        n = item.get("n")
        if isinstance(n, str):
            cleaned = n.strip().lstrip("[").rstrip("]").strip()
            n = int(cleaned) if cleaned.isdigit() else None
        if isinstance(n, bool) or not isinstance(n, int) or n not in valid_ids or n in seen_n:
            continue
        summary = clean_summary(item.get("summary") or item.get("text") or "")
        if not summary:
            continue
        key = re.sub(r"\W+", " ", summary.casefold())[:80]
        if key in seen_summary:
            continue
        seen_n.add(n)
        seen_summary.add(key)
        result.append((n, summary))
    return result


def build_chunks(
    messages: list[ReportMessage],
    max_chars: int = CHUNK_MAX_CHARS,
    max_items: int = CHUNK_MAX_ITEMS,
) -> list[list[ReportMessage]]:
    chunks: list[list[ReportMessage]] = []
    current: list[ReportMessage] = []
    size = 0
    for m in messages:
        line_len = len(f"[{m.n}] ({m.local_time}) ") + len(m.text) + 1
        if current and (size + line_len > max_chars or len(current) >= max_items):
            chunks.append(current)
            current, size = [], 0
        current.append(m)
        size += line_len
    if current:
        chunks.append(current)
    return chunks


async def select_with_llm(
    http: httpx.AsyncClient, settings: Settings, channel_title: str, chunk: list[ReportMessage]
) -> list[tuple[int, str]]:
    valid_ids = {m.n for m in chunk}
    user = f"Kanal: {channel_title}\n\n" + "\n".join(
        f"[{m.n}] ({m.local_time}) {m.text}" for m in chunk
    )
    content = await _call_llm(http, settings, SYSTEM_PROMPT, user)
    pairs = parse_llm_items(content, valid_ids)
    pairs.sort(key=lambda pair: pair[0])
    return pairs


# --------------------------------------------------------------------------
# Heuristic fallback (no LLM / LLM failed)
# --------------------------------------------------------------------------
STRONG_KEYWORDS = (
    "qonun", "qaror", "farmon", "buyruq", "rasmiy", "muhim", "e'lon", "yangilik",
    "kurs", "narx", "grant", "imtihon", "muddat", "taqiq", "ruxsat", "litsenziya",
    "vakansiya", "ish o'rni", "ochildi", "yopildi", "yangilandi", "chiqdi",
    "taqdim etildi", "sodir bo'ldi", "voqea", "hodisa", "statistika", "hisobot",
    "o'sish", "pasayish", "majburiy", "boshlanadi", "yakunlanadi", "tanlov",
    "ro'yxatga olish", "murojaat", "ariza", "to'lov", "jarima", "chegirma",
    "важно", "официально", "закон", "решение", "указ", "постановление", "курс",
    "цена", "грант", "экзамен", "конкурс", "вакансия", "срок", "открылся",
    "закрылся", "обновление", "результаты", "новость", "объявление",
    "important", "announcement", "deadline", "update", "release",
)

AD_KEYWORDS = (
    "reklama", "promokod", "obuna bo'ling", "obuna bo‘ling", "homiy", "sovrin",
    "sovg'a", "розыгрыш", "реклама", "промокод", "подпишитесь", "скидк",
    "chegirma", "aksiya", "kupon", "tanlovda qatnashing",
)


def heuristic_select(messages: list[ReportMessage], limit: int = 6) -> list[tuple[int, str]]:
    """Keyword-based selection. Returns [(message_number, summary)] in chronological order."""
    scored: list[tuple[float, ReportMessage]] = []
    for m in messages:
        text = m.text
        if len(text) < 60:
            continue
        low = text.casefold()
        strong_hits = sum(1 for k in STRONG_KEYWORDS if k in low)
        is_ad = any(k in low for k in AD_KEYWORDS)
        if is_ad and strong_hits < 2:
            continue
        if strong_hits == 0:
            continue
        score = strong_hits + min(len(text) / 350.0, 1.5)
        scored.append((score, m))

    if scored:
        top = sorted(scored, key=lambda p: (-p[0], p[1].n))[:limit]
    else:
        # Hech narsa kalit so'zga tushmasa — eng uzun 3 ta xabarni olamiz
        long_msgs = [m for m in messages if len(m.text) >= 120]
        top = [(0.0, m) for m in sorted(long_msgs, key=lambda m: -len(m.text))[:3]]
        if not top:
            return []

    top.sort(key=lambda p: p[1].n)
    return [(m.n, truncate_words(m.text, 260)) for _, m in top]


async def summarize_channel(
    settings: Settings,
    http: httpx.AsyncClient | None,
    channel_title: str,
    messages: list[ReportMessage],
) -> tuple[list[tuple[int, str]], bool]:
    """Return ([(message_number, summary)], fallback_used) ordered by message number."""
    if not settings.llm_enabled or http is None:
        return heuristic_select(messages), True

    selected: list[tuple[int, str]] = []
    fallback_used = False
    for chunk in build_chunks(messages):
        try:
            selected.extend(await select_with_llm(http, settings, channel_title, chunk))
        except Exception as exc:
            logger.warning(
                "LLM xatosi [%s]: %s — oddiy filtrga o'tildi", channel_title, exc
            )
            fallback_used = True
            selected.extend(heuristic_select(chunk, limit=5))
    selected.sort(key=lambda pair: pair[0])
    return selected, fallback_used
