from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

import httpx

from . import db
from .config import get_tz, load_settings
from .dialogs import resolve_source_entity, resolve_target_entity
from .models import ReportMessage
from .summarize import normalize_whitespace, summarize_channel

logger = logging.getLogger("dailynews")

MAX_MESSAGES_PER_CHANNEL = 300
MAX_FETCH_LIMIT = 1000
MAX_MESSAGE_CHARS = 1200
MESSAGE_SPLIT_LIMIT = 3800
CHANNEL_CONCURRENCY = 3

URL_RE = re.compile(r"(?:https?://|t\.me/|telegram\.me/)\S+", re.IGNORECASE)


@dataclass
class ChannelOutcome:
    title: str
    items: list[tuple[str, str]] = field(default_factory=list)  # (summary, link)
    fallback: bool = False
    error: bool = False


@dataclass
class GeneratedReport:
    parts: list[str]
    channels_checked: int
    channels_with_items: int
    items_count: int
    fallback_used: bool
    failed_channels: list[str] = field(default_factory=list)


def make_message_link(channel_id: int, username: str | None, msg_id: int) -> str:
    uname = (username or "").strip().lstrip("@")
    if uname:
        return f"https://t.me/{uname}/{msg_id}"
    abs_id = abs(int(channel_id))
    internal = abs_id - 10**12 if abs_id > 10**12 else abs_id
    return f"https://t.me/c/{internal}/{msg_id}"


def pack_lines(lines: list[str], limit: int = MESSAGE_SPLIT_LIMIT) -> list[str]:
    """Pack lines into Telegram-sized HTML messages without breaking a line."""
    parts: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        if not current and not line.strip():
            continue
        added = len(line) + (1 if current else 0)
        if current and current_len + added > limit:
            while current and not current[-1].strip():
                current.pop()
            parts.append("\n".join(current))
            current, current_len = [], 0
            if not line.strip():
                continue
        current.append(line)
        current_len += (1 if len(current) > 1 else 0) + len(line)
    while current and not current[-1].strip():
        current.pop()
    if current:
        parts.append("\n".join(current))
    return parts or [""]


async def collect_channel_messages(
    client, channel: dict, start: datetime, end: datetime
) -> list[ReportMessage]:
    """Fetch channel messages in [start, end) directly from Telegram history."""
    entity = await resolve_source_entity(client, channel["chat_id"])
    username = getattr(entity, "username", None) or channel.get("username")
    tz = get_tz()
    start_ts, end_ts = start.timestamp(), end.timestamp()

    collected: list[tuple[datetime, str, str, str]] = []
    seen: set[str] = set()
    async for msg in client.iter_messages(entity, offset_date=end, limit=MAX_FETCH_LIMIT):
        ts = msg.date.timestamp()
        if ts < start_ts:
            break
        if ts >= end_ts:
            continue
        if msg.action is not None:
            continue
        text = normalize_whitespace(msg.text or "", max_chars=MAX_MESSAGE_CHARS)
        if not text:
            continue
        without_urls = URL_RE.sub("", text).strip(" -–—:|•·")
        if len(without_urls) < 12:
            continue
        key = re.sub(r"\W+", " ", without_urls.casefold())[:100].strip()
        if not key or key in seen:
            continue
        seen.add(key)
        collected.append(
            (
                msg.date,
                text,
                make_message_link(channel["chat_id"], username, msg.id),
                msg.date.astimezone(tz).strftime("%H:%M"),
            )
        )
        if len(collected) >= MAX_MESSAGES_PER_CHANNEL:
            break

    # iter_messages goes newest -> oldest; reverse to chronological order.
    collected.reverse()
    return [
        ReportMessage(n=i, date=msg_date, text=text, link=link, local_time=local_time)
        for i, (msg_date, text, link, local_time) in enumerate(collected, 1)
    ]


async def _process_channel(
    client,
    settings,
    channel: dict,
    start: datetime,
    end: datetime,
    http: httpx.AsyncClient | None,
    sem: asyncio.Semaphore,
) -> ChannelOutcome:
    title = channel["title"]
    async with sem:
        try:
            messages = await collect_channel_messages(client, channel, start, end)
        except Exception as exc:
            logger.warning("Kanal xabarlarini olishda xato [%s]: %s", title, exc)
            return ChannelOutcome(title=title, error=True)
        if not messages:
            return ChannelOutcome(title=title)

        selected, fallback = await summarize_channel(settings, http, title, messages)
        by_n = {m.n: m for m in messages}
        items: list[tuple[str, str]] = []
        for n, summary in selected:
            message = by_n.get(n)
            if message is not None:
                items.append((summary, message.link))
        return ChannelOutcome(title=title, items=items, fallback=fallback)


async def generate_report(
    client, start: datetime, end: datetime, *, preview: bool = False
) -> GeneratedReport:
    """Collect messages in [start, end) from enabled channels and build HTML report parts."""
    settings = load_settings()
    channels = db.list_channels(enabled_only=True)

    async def run_all(http: httpx.AsyncClient | None) -> list[ChannelOutcome]:
        if not channels:
            return []
        timeout = httpx.Timeout(settings.llm_timeout, connect=20.0)
        sem = asyncio.Semaphore(CHANNEL_CONCURRENCY)
        raw = await asyncio.gather(
            *(
                _process_channel(client, settings, ch, start, end, http, sem)
                for ch in channels
            ),
            return_exceptions=True,
        )
        result: list[ChannelOutcome] = []
        for ch, item in zip(channels, raw):
            if isinstance(item, BaseException):
                logger.warning(
                    "Kanal hisobotida kutilmagan xato [%s]: %s", ch["title"], item
                )
                result.append(ChannelOutcome(title=ch["title"], error=True))
            else:
                result.append(item)
        return result

    outcomes: list[ChannelOutcome] = []
    if channels and settings.llm_enabled:
        timeout = httpx.Timeout(settings.llm_timeout, connect=20.0)
        async with httpx.AsyncClient(timeout=timeout) as http_client:
            outcomes = await run_all(http_client)
    else:
        outcomes = await run_all(None)

    fallback_used = any(o.fallback for o in outcomes)
    failed = [o.title for o in outcomes if o.error]
    with_items = [o for o in outcomes if o.items]
    items_count = sum(len(o.items) for o in with_items)

    tz_name = settings.timezone
    if preview:
        header = "🧪 <b>Sinov hisoboti — so'nggi 24 soat</b>"
        subtitle = (
            f"🕒 {start:%d.%m.%Y %H:%M} – {end:%d.%m.%Y %H:%M} "
            f"({html.escape(tz_name)})"
        )
    else:
        header = "🗞 <b>KUNLIK HISOBOT</b>"
        subtitle = f"📅 {start:%d.%m.%Y} · 00:00 – 00:00 ({html.escape(tz_name)})"

    lines: list[str] = [header, subtitle, ""]
    for outcome in with_items:
        lines.append(f"📢 <b>{html.escape(outcome.title)}</b>")
        for summary, link in outcome.items:
            lines.append(
                f"• {html.escape(summary)} — "
                f'<a href="{html.escape(link, quote=True)}">manba</a>'
            )
        lines.append("")

    if not channels:
        lines.append(
            "📡 Yoqilgan kanallar yo'q. <code>/channels</code> orqali kanallarni tekshiring."
        )
        lines.append("")
    elif not with_items:
        lines.append("🤷 Bu davrda muhim yangilik yoki foydali ma'lumot topilmadi.")
        lines.append("")

    if failed:
        lines.append(
            "⚠️ <i>Yuklab bo'lmadi: " + html.escape(", ".join(failed)) + "</i>"
        )
    if fallback_used:
        lines.append(
            "ℹ️ <i>Ba'zi kanallar AI o'rniga oddiy filtr bilan tanlandi "
            "(LLM sozlanmagan yoki ishlamadi).</i>"
        )

    parts = pack_lines(lines)
    return GeneratedReport(
        parts=parts,
        channels_checked=len(channels),
        channels_with_items=len(with_items),
        items_count=items_count,
        fallback_used=fallback_used,
        failed_channels=failed,
    )


async def send_parts(client, entity, parts: list[str]) -> None:
    for i, part in enumerate(parts):
        for attempt in (1, 2):
            try:
                await client.send_message(
                    entity, part, parse_mode="html", link_preview=False
                )
                break
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(3)
        if i < len(parts) - 1:
            await asyncio.sleep(0.4)


async def send_daily_report(client, report_date: date) -> GeneratedReport:
    """Build the report for `report_date` (local day) and send it to the target group."""
    target = await resolve_target_entity(client)
    if target is None:
        raise RuntimeError("Maqsad guruh tanlanmagan. Avval /group buyrug'i bilan guruhni tanlang.")
    tz = get_tz()
    start = datetime.combine(report_date, time(0, 0), tzinfo=tz)
    end = start + timedelta(days=1)

    generated = await generate_report(client, start, end)
    await send_parts(client, target, generated.parts)

    db.set_setting("last_report_date", report_date.isoformat())
    db.set_setting(
        "last_sent_at", datetime.now(tz).isoformat(timespec="seconds")
    )
    logger.info(
        "Hisobot yuborildi (%s): %s kanal tekshirildi, %s ta muhim xabar, %s qism",
        report_date.isoformat(),
        generated.channels_checked,
        generated.items_count,
        len(generated.parts),
    )
    return generated
