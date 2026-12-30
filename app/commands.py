from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timedelta

from telethon import events

from . import db
from .config import get_tz, load_settings, next_midnight
from .dialogs import (
    format_channels_html,
    format_groups_html,
    get_groups,
    resolve_group_ref,
    save_target,
    sync_channels_from_dialogs,
)
from .report import generate_report, send_daily_report, send_parts

logger = logging.getLogger("dailynews")

COMMANDS = {
    "/start", "/help", "/channels", "/sync", "/off", "/on",
    "/group", "/send", "/report", "/status",
}

HELP_TEXT = """📖 <b>Buyruqlar</b> — ularni <b>Saqlangan xabarlar</b>ga yozasiz:

📡 <b>Kanallar</b>
<code>/channels</code> — kanallar ro'yxati va holati
<code>/off 2 5</code> — 2 va 5-kanallarni hisobotdan chiqarish
<code>/on 2</code> — kanalni qayta yoqish
<code>/sync</code> — kanallar ro'yxatini Telegramdan yangilash

🎯 <b>Guruh</b>
<code>/group</code> — guruhlar ro'yxati
<code>/group 2</code> yoki <code>/group @username</code> — hisobot guruhini tanlash

📰 <b>Hisobot</b>
<code>/report</code> — so'nggi 24 soat uchun sinov hisoboti (shu yerga keladi)
<code>/send</code> — kechagi kun hisobotini guruhga hozir yuborish
<code>/status</code> — holatni ko'rish

⏰ Avtomatik hisobot har kuni soat <b>00:00</b> da tanlangan guruhga yuboriladi."""


async def _reply(event, text: str) -> None:
    await event.reply(text, parse_mode="html", link_preview=False)


async def _channels_html(client) -> str:
    try:
        channels = await sync_channels_from_dialogs(client)
    except Exception as exc:
        logger.warning("Kanallar ro'yxatini yangilashda xato: %s", exc)
        channels = db.list_channels()
        return (
            format_channels_html(channels)
            + "\n\n⚠️ Ro'yxatni Telegramdan yangilab bo'lmadi, oxirgi saqlangan ro'yxat ko'rsatilgan."
        )
    return format_channels_html(channels)


async def _handle_toggle(event, args: list[str], enabled: bool) -> None:
    channels = db.list_channels()
    if not channels:
        await _reply(event, "📡 Kanallar topilmadi. Avval <code>/channels</code> ni yuboring.")
        return
    if not args:
        action = "o'chirish" if not enabled else "yoqish"
        sample = "2 5" if not enabled else "2"
        await _reply(event, f"Foydalanish: <code>/{'off' if not enabled else 'on'} {sample}</code> — kanal raqamlarini yozing.")
        return

    tokens = [
        tok.strip()
        for arg in args
        for tok in arg.replace(";", ",").split(",")
        if tok.strip()
    ]
    ids: list[int] = []
    names: list[str] = []
    bad: list[str] = []
    for tok in tokens:
        try:
            idx = int(tok)
        except ValueError:
            bad.append(tok)
            continue
        if 1 <= idx <= len(channels):
            ids.append(channels[idx - 1]["chat_id"])
            names.append(f"{idx}. {channels[idx - 1]['title']}")
        else:
            bad.append(tok)

    if not ids:
        await _reply(
            event,
            f"❌ To'g'ri kanal raqami kiriting (1 dan {len(channels)} gacha). "
            "Ro'yxat: <code>/channels</code>",
        )
        return

    db.set_channels_enabled(ids, enabled)
    mark = "✅ Yoqildi" if enabled else "❌ Hisobotdan chiqarildi"
    lines = [f"<b>{mark}:</b>"] + [f"• {html.escape(n)}" for n in names]
    if bad:
        lines.append("")
        lines.append("⚠️ Mavjud bo'lmagan raqamlar: " + html.escape(", ".join(bad)))
    lines.append("")
    lines.append("Ro'yxatni ko'rish: <code>/channels</code>")
    await _reply(event, "\n".join(lines))


async def _handle_group(client, event, args: list[str]) -> None:
    groups = await get_groups(client)
    current_raw = db.get_setting("target_chat_id")
    current_id = int(current_raw) if current_raw else None
    if not args:
        await _reply(event, format_groups_html(groups, current_id))
        return
    ref = " ".join(args).strip()
    try:
        entity, title = await resolve_group_ref(client, ref, groups=groups)
    except ValueError as exc:
        await _reply(event, f"❌ {html.escape(str(exc))}\n\nRo'yxat: <code>/group</code>")
        return
    chat_id = save_target(entity, title)
    await _reply(
        event,
        f"✅ Hisobot guruhi tanlandi: <b>{html.escape(title)}</b>\n"
        f"ID: <code>{chat_id}</code>",
    )


async def _handle_send(client, my_id: int, event, report_lock: asyncio.Lock) -> None:
    if not db.get_setting("target_chat_id"):
        await _reply(event, "🎯 Avval hisobot yuboriladigan guruhni tanlang: <code>/group</code>")
        return
    if report_lock.locked():
        await _reply(event, "⏳ Hozir boshqa hisobot tayyorlanmoqda. Biroz kuting.")
        return
    tz = get_tz()
    report_date = datetime.now(tz).date() - timedelta(days=1)
    await _reply(event, f"⏳ {report_date:%d.%m.%Y} uchun hisobot tayyorlanmoqda...")
    async with report_lock:
        res = await send_daily_report(client, report_date)
    target_title = db.get_setting("target_title") or "guruh"
    await client.send_message(
        my_id,
        f"✅ Hisobot yuborildi → {target_title}\n"
        f"📰 {res.items_count} ta muhim xabar, {len(res.parts)} qism.",
    )


async def _handle_preview(client, my_id: int, event, report_lock: asyncio.Lock) -> None:
    if report_lock.locked():
        await _reply(event, "⏳ Hozir boshqa hisobot tayyorlanmoqda. Biroz kuting.")
        return
    await _reply(event, "⏳ So'nggi 24 soat uchun sinov hisoboti tayyorlanmoqda...")
    tz = get_tz()
    end = datetime.now(tz)
    start = end - timedelta(hours=24)
    async with report_lock:
        res = await generate_report(client, start, end, preview=True)
        await send_parts(client, my_id, res.parts)
    await client.send_message(
        my_id,
        f"🧪 Sinov hisoboti: {res.items_count} ta muhim xabar, {len(res.parts)} qism.",
    )


def _status_text() -> str:
    channels = db.list_channels()
    enabled = sum(1 for c in channels if c["enabled"])
    target_title = db.get_setting("target_title")
    target_id = db.get_setting("target_chat_id")
    settings = load_settings()
    tz = get_tz(settings.timezone)
    tz_label = getattr(tz, "key", "UTC")
    last = db.get_setting("last_report_date")
    next_dt = next_midnight(tz)
    if settings.llm_enabled:
        ai = f"✅ yoqilgan — <code>{html.escape(settings.llm_model)}</code>"
    else:
        ai = "⛔ o'chiq (oddiy kalit so'z filtri ishlatiladi)"

    if target_id:
        target = f"<b>{html.escape(target_title or 'Guruh')}</b> (<code>{html.escape(str(target_id))}</code>)"
    else:
        target = "tanlanmagan — <code>/group</code>"

    return "\n".join(
        [
            "📊 <b>Holat</b>",
            "",
            f"🎯 Guruh: {target}",
            f"📡 Kanallar: {enabled} ta yoqilgan / {len(channels)} ta jami",
            f"🤖 AI: {ai}",
            f"🕛 Keyingi hisobot: {next_dt:%d.%m.%Y %H:%M} ({tz_label})",
            f"📅 Oxirgi hisobot kuni: {html.escape(last or 'hali yo\u2018q')}",
        ]
    )


async def dispatch(
    client,
    my_id: int,
    event,
    cmd: str,
    args: list[str],
    report_lock: asyncio.Lock,
) -> None:
    if cmd in ("/start", "/help"):
        await _reply(event, HELP_TEXT)
    elif cmd in ("/channels", "/sync"):
        listing = await _channels_html(client)
        if cmd == "/sync":
            await _reply(event, "🔄 Ro'yxat Telegramdan yangilandi.\n\n" + listing)
        else:
            await _reply(event, listing)
    elif cmd == "/off":
        await _handle_toggle(event, args, enabled=False)
    elif cmd == "/on":
        await _handle_toggle(event, args, enabled=True)
    elif cmd == "/group":
        await _handle_group(client, event, args)
    elif cmd == "/send":
        await _handle_send(client, my_id, event, report_lock)
    elif cmd == "/report":
        await _handle_preview(client, my_id, event, report_lock)
    elif cmd == "/status":
        await _reply(event, _status_text())


def register_commands(client, my_id: int, report_lock: asyncio.Lock) -> None:
    @client.on(
        events.NewMessage(
            outgoing=True,
            func=lambda e: e.chat_id == my_id and bool(e.raw_text),
        )
    )
    async def _on_saved_message(event) -> None:
        text = (event.raw_text or "").strip()
        if not text.startswith("/"):
            return
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        if cmd not in COMMANDS:
            return
        try:
            await dispatch(client, my_id, event, cmd, parts[1:], report_lock)
        except Exception:
            logger.exception("Buyruqni bajarishda xato: %s", cmd)
            try:
                await _reply(event, "❌ Xatolik yuz berdi. Tafsilotlar: data/bot.log")
            except Exception:
                pass
