from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler

from telethon import TelegramClient

from app import db
from app.commands import register_commands
from app.config import (
    DATA_DIR,
    SESSION_PATH,
    ConfigError,
    get_tz,
    load_settings,
    next_midnight,
    set_env_value,
)
from app.dialogs import sync_channels_from_dialogs
from app.report import generate_report, send_daily_report, send_parts
from app.setup_wizard import run_setup

logger = logging.getLogger("dailynews")


def setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"
    )
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    file_handler = RotatingFileHandler(
        DATA_DIR / "bot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root.addHandler(console)
    root.addHandler(file_handler)
    logging.getLogger("telethon").setLevel(logging.WARNING)


async def open_client(interactive: bool):
    """Connect, log in if needed, return (client, settings, me)."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"❌ {exc}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(str(SESSION_PATH), settings.api_id, settings.api_hash)
    await client.connect()

    if not await client.is_user_authorized():
        if not interactive:
            await client.disconnect()
            raise SystemExit(
                "❌ Telegram akkauntga kirilmagan.\n"
                "   Avval bir marta bajaring:  python bot.py setup"
            )
        phone = settings.phone
        if not phone:
            phone = input("Telefon raqam (+998...): ").strip()
            if not phone:
                await client.disconnect()
                raise SystemExit("Telefon raqam kiritilmadi.")
            set_env_value("PHONE", phone)
        print("📨 Telegram ilovangizga kelgan kodni kiritasiz (2FA bo'lsa, parol ham so'raladi).")
        try:
            await client.start(phone=lambda: phone)
        except Exception as exc:
            await client.disconnect()
            raise SystemExit(f"❌ Kirishda xato: {exc}")
        settings = load_settings()

    me = await client.get_me()
    if me is None:
        await client.disconnect()
        raise SystemExit("❌ Akkaunt aniqlanmadi. 'python bot.py setup' ni qaytadan ishga tushiring.")
    who = f"@{me.username}" if getattr(me, "username", None) else f"id:{me.id}"
    print(f"✅ Akkaunt: {me.first_name or ''} ({who})")
    return client, settings, me


async def scheduler_loop(client, report_lock: asyncio.Lock) -> None:
    """Every 15s check whether yesterday's report is still unsent.

    Works both for the normal midnight run and for catch-up after downtime.
    """
    loop = asyncio.get_running_loop()
    retry_at = 0.0
    while True:
        try:
            tz = get_tz()
            now = datetime.now(tz)
            due = now.date() - timedelta(days=1)
            last_raw = db.get_setting("last_report_date")
            last = date.fromisoformat(last_raw) if last_raw else None

            if last is None or last < due:
                if not db.get_setting("target_chat_id"):
                    if loop.time() >= retry_at:
                        logger.warning(
                            "Maqsad guruh tanlanmagan — avtomatik hisobot o'tkazib yuborildi."
                        )
                        retry_at = loop.time() + 300
                elif loop.time() >= retry_at:
                    async with report_lock:
                        last_raw = db.get_setting("last_report_date")
                        last = date.fromisoformat(last_raw) if last_raw else None
                        if last is None or last < due:
                            logger.info("Avtomatik hisobot boshlanadi: %s", due.isoformat())
                            result = await send_daily_report(client, due)
                            logger.info(
                                "Avtomatik hisobot tugadi: %s ta xabar, %s qism",
                                result.items_count,
                                len(result.parts),
                            )
                    retry_at = 0.0
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Avtomatik hisobotda xatolik; 5 daqiqadan so'ng qayta urinamiz"
            )
            retry_at = loop.time() + 300
        await asyncio.sleep(15)


async def run_bot(client, me) -> None:
    report_lock = asyncio.Lock()
    register_commands(client, me.id, report_lock)
    scheduler = asyncio.create_task(scheduler_loop(client, report_lock))
    tz = get_tz()
    logger.info(
        "Bot ishga tushdi. Keyingi avtomatik hisobot: %s",
        next_midnight(tz).strftime("%d.%m.%Y %H:%M"),
    )
    print(
        "🟢 Bot ishlayapti. Hisobot har kuni 00:00 da yuboriladi. "
        "Buyruqlar: Saqlangan xabarlarga /help. To'xtatish: Ctrl+C"
    )
    try:
        await client.run_until_disconnected()
    finally:
        scheduler.cancel()
        await asyncio.gather(scheduler, return_exceptions=True)


async def main_async(command: str) -> None:
    if command == "setup":
        client, settings, me = await open_client(interactive=True)
        try:
            db.init_db()
            await run_setup(client)
        finally:
            await client.disconnect()
        return

    client, settings, me = await open_client(interactive=False)
    try:
        db.init_db()
        if command == "channels":
            channels = await sync_channels_from_dialogs(client)
            if not channels:
                print("Kanallar topilmadi.")
                return
            for i, c in enumerate(channels, 1):
                mark = "✅" if c["enabled"] else "❌"
                uname = f" (@{c['username']})" if c.get("username") else ""
                print(f"{i}. {mark} {c['title']}{uname}")
        elif command == "report":
            tz = get_tz(settings.timezone)
            end = datetime.now(tz)
            start = end - timedelta(hours=24)
            res = await generate_report(client, start, end, preview=True)
            await send_parts(client, me.id, res.parts)
            print(
                f"🧪 Sinov hisoboti Saqlangan xabarlarga yuborildi: "
                f"{res.items_count} ta muhim xabar, {len(res.parts)} qism."
            )
        elif command == "run":
            if not db.get_setting("target_chat_id"):
                print("❌ Avval sozlashni bajaring:  python bot.py setup")
                return
            await run_bot(client, me)
    finally:
        await client.disconnect()


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(
        description="Telegram kanallaridan kunlik AI hisobot yuboruvchi bot"
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=["setup", "run", "report", "channels"],
        help="setup — birinchi sozlash; run — botni ishga tushirish; "
        "report — sinov hisoboti; channels — kanallar ro'yxati",
    )
    args = parser.parse_args()
    try:
        asyncio.run(main_async(args.command))
    except KeyboardInterrupt:
        print("\n👋 To'xtatildi.")


if __name__ == "__main__":
    main()
