from __future__ import annotations

import html
import re
from typing import Any

from telethon import utils
from telethon.tl import types
from telethon.tl.custom.dialog import Dialog

from . import db


def is_group_entity(entity: Any) -> bool:
    if isinstance(entity, types.Chat):
        return True
    if isinstance(entity, types.Channel):
        return bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False))
    return False


def is_broadcast_entity(entity: Any) -> bool:
    return isinstance(entity, types.Channel) and not is_group_entity(entity)


async def fetch_dialogs(client) -> list[Dialog]:
    return [dialog async for dialog in client.iter_dialogs()]


def split_dialogs(dialogs: list[Dialog]) -> tuple[list[Dialog], list[Dialog]]:
    groups = sorted(
        [d for d in dialogs if is_group_entity(d.entity)], key=lambda d: (d.name or "").casefold()
    )
    channels = sorted(
        [d for d in dialogs if is_broadcast_entity(d.entity)],
        key=lambda d: (d.name or "").casefold(),
    )
    return groups, channels


async def get_groups(client) -> list[Dialog]:
    groups, _ = split_dialogs(await fetch_dialogs(client))
    return groups


def _channel_rows(channels: list[Dialog]) -> list[dict[str, Any]]:
    rows = []
    for d in channels:
        rows.append(
            {
                "chat_id": d.id,
                "title": d.name or "(nomsiz kanal)",
                "username": getattr(d.entity, "username", None),
            }
        )
    return rows


async def sync_channels_from_dialogs(client) -> list[dict[str, Any]]:
    """Refresh the channel list from Telegram (keeps enabled flags, new = enabled)."""
    dialogs = await fetch_dialogs(client)
    _, channels = split_dialogs(dialogs)
    db.sync_channels(_channel_rows(channels))
    return db.list_channels()


async def resolve_entity(client, chat_id: int):
    try:
        entity = await client.get_entity(chat_id)
        if entity is not None:
            return entity
    except Exception:
        pass
    async for dialog in client.iter_dialogs():
        if dialog.id == chat_id:
            return dialog.entity
    raise RuntimeError(f"Telegram entity topilmadi: {chat_id}")


async def resolve_source_entity(client, chat_id: int):
    return await resolve_entity(client, chat_id)


def save_target(entity, title: str | None = None) -> int:
    chat_id = utils.get_peer_id(entity)
    if not title:
        title = utils.get_display_name(entity) or str(chat_id)
    db.set_setting("target_chat_id", str(chat_id))
    db.set_setting("target_title", title)
    return chat_id


async def resolve_target_entity(client):
    raw = db.get_setting("target_chat_id")
    if not raw:
        return None
    return await resolve_entity(client, int(raw))


async def resolve_group_ref(client, ref: str, groups: list[Dialog] | None = None):
    """Resolve user input to a group entity.

    Accepts: a number from the shown group list, an @username, a t.me link,
    or a numeric chat id."""
    ref = (ref or "").strip()
    if not ref:
        raise ValueError("Guruh raqami yoki @username kiriting.")
    if groups is None:
        groups = await get_groups(client)

    if ref.isdigit() and 1 <= int(ref) <= len(groups):
        dialog = groups[int(ref) - 1]
        entity = dialog.entity
        title = dialog.name or utils.get_display_name(entity)
        return entity, title

    if re.fullmatch(r"-?\d+", ref):
        try:
            entity = await client.get_entity(int(ref))
        except Exception as exc:
            raise ValueError(f"Bunday ID bilan guruh topilmadi: {ref}") from exc
    else:
        username = ref
        if "t.me/" in ref:
            username = ref.split("t.me/", 1)[1].split("?")[0].strip("/")
        if username.startswith("+") or username.startswith("joinchat"):
            raise ValueError(
                "Taklif havolasi orqali aniqlab bo'lmaydi. Avval guruhga qo'shiling, "
                "so'ng /group ro'yxatidan raqamini tanlang."
            )
        if not username.startswith("@"):
            username = "@" + username
        try:
            entity = await client.get_entity(username)
        except Exception as exc:
            raise ValueError(f"Guruh topilmadi: {ref}") from exc

    if not is_group_entity(entity):
        raise ValueError("Bu guruh emas (kanal yoki shaxsiy akkaunt). Guruhni tanlang.")
    title = utils.get_display_name(entity) or str(utils.get_peer_id(entity))
    return entity, title


def format_channels_html(channels: list[dict[str, Any]]) -> str:
    if not channels:
        return (
            "📡 <b>Kanallar topilmadi.</b>\n\n"
            "Siz hali biror broadcast kanalga obuna bo'lmagansiz yoki kanallar "
            "ro'yxatini yangilab bo'lmadi."
        )
    enabled = sum(1 for c in channels if c["enabled"])
    lines = [
        f"📡 <b>Kanallar</b> — jami {len(channels)} ta, ✅ {enabled} ta yoqilgan",
        "",
    ]
    for i, c in enumerate(channels, 1):
        mark = "✅" if c["enabled"] else "❌"
        uname = f" (@{html.escape(c['username'])})" if c.get("username") else ""
        lines.append(f"{i}. {mark} {html.escape(c['title'])}{uname}")
    lines += [
        "",
        "O'chirish: <code>/off 2 5</code>",
        "Qayta yoqish: <code>/on 2</code>",
        "Ro'yxatni yangilash: <code>/sync</code>",
    ]
    return "\n".join(lines)


def format_groups_html(groups: list[Dialog], current_chat_id: int | None) -> str:
    if not groups:
        return (
            "👥 Guruhlar topilmadi.\n\n"
            "Telegramda guruh yarating, unda kamida bitta xabar yozing va "
            "<code>/group</code> ni qayta yuboring."
        )
    lines = ["👥 <b>Guruhlaringiz:</b>", ""]
    for i, d in enumerate(groups, 1):
        mark = " ✅ (tanlangan)" if current_chat_id is not None and d.id == current_chat_id else ""
        uname = getattr(d.entity, "username", None)
        suffix = f" (@{html.escape(uname)})" if uname else ""
        lines.append(f"{i}. {html.escape(d.name or '—')}{suffix}{mark}")
    lines += [
        "",
        "Tanlash: <code>/group 2</code> yoki <code>/group @guruh_username</code>",
    ]
    return "\n".join(lines)
