from __future__ import annotations

from datetime import datetime, timedelta

from . import db
from .config import get_tz, next_midnight
from .dialogs import (
    fetch_dialogs,
    resolve_group_ref,
    save_target,
    split_dialogs,
)


def _parse_indices(raw: str) -> set[int]:
    result: set[int] = set()
    for tok in raw.replace(",", " ").split():
        if tok.isdigit():
            result.add(int(tok))
    return result


def _channel_rows(channels) -> list[dict]:
    return [
        {
            "chat_id": d.id,
            "title": d.name or "(nomsiz kanal)",
            "username": getattr(d.entity, "username", None),
        }
        for d in channels
    ]


async def run_setup(client) -> None:
    db.init_db()
    me = await client.get_me()
    uname = f" (@{me.username})" if getattr(me, "username", None) else ""
    print(f"\n👤 Akkaunt: {me.first_name or ''}{uname}")
    print("Telegram ma'lumotlari yuklanmoqda...")
    dialogs = await fetch_dialogs(client)
    groups, channels = split_dialogs(dialogs)
    tz = get_tz()
    tz_label = getattr(tz, "key", "UTC")

    # ---------------- 1. Target group ----------------
    print("\n=== 1-QADAM: Hisobot yuboriladigan guruh ===")
    if groups:
        for i, d in enumerate(groups, 1):
            uname = getattr(d.entity, "username", None)
            suffix = f" (@{uname})" if uname else ""
            print(f"{i}. {d.name}{suffix}")
    else:
        print(
            "Guruhlar topilmadi. Telegramda guruh yarating, unda kamida bitta xabar yozing "
            "va keyin davom eting."
        )

    entity = None
    title = None
    while entity is None:
        raw = input("Guruh raqami yoki @username / ID (bekor qilish: Ctrl+C): ").strip()
        if not raw:
            print("Iltimos, raqam yoki @username kiriting.")
            continue
        try:
            entity, title = await resolve_group_ref(client, raw, groups=groups)
        except Exception as exc:
            print(f"❌ {exc}")
    chat_id = save_target(entity, title)
    print(f"✅ Tanlangan guruh: {title} (ID: {chat_id})")

    # ---------------- 2. Channels ----------------
    print("\n=== 2-QADAM: Kanallar ===")
    if channels:
        for i, d in enumerate(channels, 1):
            print(f"{i}. {d.name}")
    else:
        print("Siz hech qanday kanalga obuna emassiz (yoki kanallar topilmadi).")

    db.sync_channels(_channel_rows(channels))
    stored = db.list_channels()
    if stored:
        raw = input(
            "\nHisobotdan CHIQARMOQCHI bo'lgan kanallar raqamlari "
            "(bo'sh joy bilan; Enter = hammasi qoladi): "
        ).strip()
        excluded = _parse_indices(raw)
        bad = sorted(i for i in excluded if i < 1 or i > len(stored))
        if bad:
            print("⚠️ Mavjud bo'lmagan raqamlar e'tiborsiz qoldirildi:", ", ".join(map(str, bad)))
        ids = [stored[i - 1]["chat_id"] for i in excluded if 1 <= i <= len(stored)]
        if ids:
            db.set_channels_enabled(ids, False)

    # Birinchi avtomatik hisobot bugundan boshlanadi (kechagi kun uchun darhol yubormaslik uchun)
    if db.get_setting("last_report_date") is None:
        db.set_setting(
            "last_report_date", (datetime.now(tz).date() - timedelta(days=1)).isoformat()
        )

    enabled = [c for c in db.list_channels() if c["enabled"]]
    next_dt = next_midnight(tz)
    print(f"\n✅ Sozlandi: {len(enabled)} ta kanal yoqilgan, guruh: {title}")
    print(f"🕛 Birinchi avtomatik hisobot: {next_dt:%d.%m.%Y %H:%M} ({tz_label})")
    print("\nEndi ishga tushiring:  python bot.py run")
    print("Buyruqlar haqida: bot ishlayotganda 'Saqlangan xabarlar'ga /help yozing.")
