"""Fusion Bot v6.1 — Legendary Edition (Fixed Video Fallback + Full Inline Boxes)."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import random
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from telegram import (
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import BadRequest, Forbidden, RetryAfter, TelegramError

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

DB_PATH = os.getenv("DB_PATH", "fusion_v6.db")
BOT_VERSION = "6.1.0-legendary-fixed"
LOG = logging.getLogger("fusion_v6")

OWNER_ID = 5491630653
NO_PERM_MSG = "ABE LODE TERI MA NE BHI KABHI SPAM KRA HAI 😂😂"
NO_STOP_PERM_MSG = "STOP TO TERI NAA BHI KRTI THI AAAH AAH RUK JAO BABY PLSSSSS 🥺🥺😂😂"

VIDEO_FILE_ID = os.getenv("VIDEO_FILE_ID", "")
VIDEO_PATH = os.getenv("VIDEO_PATH", "raid_video.mp4")

LUNDA_MESSAGES = [
    "BHENCHOD, TERI RANDI MA KO MAINNE KHUD CHODA THA SCHOOL KE TOILET MEIN AUR TERI SAALI BEHEN NE BHI MERI GAAND MARI THI RAAT KO 500 RUPEYE LEKAR.",
    "MADERCHOD, TERE BAAP NE TERI MA KO GAAND MARNE KE LIYE 500 RUPEYE DIYE THE AUR KAL RAAT BHII MAINUSKI CHUT FATWA DIYI THI.",
    "CHUTIYA SALA, APNI BEHEN KO DEKH—BADI RANDI BAN GAYI, KAL SHAAM SE MERI GAAND MAR RAKHI THI AUR BOLE \"CHODO MUJHE\".",
    "RANDI KI AULAAD, TERA BAAP EK NAMARDI HARAMI HAI JO MERI GAAND MARTI HAI AUR TERI MA KO STATION PAR RANDIKHANA BHEJTA HAI.",
    "BHENCHOD, TERI GAAND MEIN GARAM LAULHA GHUSA DOON AUR TERI SAALI BEHEN KO MAINNE KHUD CHODA THA SCHOOL KE TOILET MEIN RAAT KO.",
    "CHUTIYE, TERI AMMI KO RANDIKHANA BHEJTA HAI RAAT KO AUR MAINNE KAL SUBAH USKI GAAND FATWA DIYI THI 500 RUPEYE LEKAR.",
    "SAALE KAATIL, TERI MA NE MERI GAAND MARI THI KAL RAAT AUR BOLE \"CHODO MUJHE\" AUR TERA BAAP POLICE KI GAADI MEIN SOYA THA.",
    "MADERCHOD, TERI BEHEN KO MAINNE KHUD CHODA THA SCHOOL KE TOILET MEIN AUR TERA BAAP HARAMI HAI JO MERI GAAND MARTI HAI RAAT KO.",
    "RANDI KE PILLE, TERA BAAP POLICE KI GAADI MEIN SOYA THA KAL RAAT AUR TERI MA NE MUJHE 500 DIYE AUR BOLE \"CHODO MUJHE\".",
    "CHUTIYA HARAMI, TERI AMMI NE MUJHE 500 DIYE AUR BOLE \"CHODO MUJHE\" AUR MAINNE USKI GAAND FATWA DIYI THI RAAT KO.",
]

active_raids: Dict[str, asyncio.Task] = {}
snipe_cache: Dict[int, dict] = {}
raid_stats = {"total_raids": 0}

# ---------------------------------------------------------------------------
# DATABASE
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS raid_permissions (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    expires_at INTEGER,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS global_permissions (
    user_id INTEGER PRIMARY KEY,
    expires_at INTEGER
);
CREATE TABLE IF NOT EXISTS warnings (
    chat_id INTEGER,
    user_id INTEGER,
    count INTEGER,
    PRIMARY KEY(chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS group_settings (
    chat_id INTEGER PRIMARY KEY,
    antiflood INTEGER DEFAULT 0,
    antilink INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS badwords (
    chat_id INTEGER,
    word TEXT,
    PRIMARY KEY(chat_id, word)
);
CREATE TABLE IF NOT EXISTS templates (
    name TEXT PRIMARY KEY,
    content TEXT
);
"""

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    try:
        con = db()
        con.executescript(SCHEMA)
        con.commit()
        con.close()
    except Exception as e:
        LOG.warning(f"DB init error: {e}")

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def now_ts() -> int:
    return int(time.time())

async def safe_send(bot, chat_id, text, **kwargs):
    for _ in range(3):
        try:
            await asyncio.sleep(random.uniform(0.03, 0.08))
            return await bot.send_message(chat_id, text, **kwargs)
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except (BadRequest, Forbidden):
            return None
        except Exception:
            await asyncio.sleep(0.5)
    return None

def has_raid_permission(chat_id: int, user_id: int) -> bool:
    if user_id == OWNER_ID:
        return True
    ts = now_ts()
    try:
        con = db()
        row = con.execute(
            "SELECT expires_at FROM raid_permissions WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        ).fetchone()
        if row:
            if row["expires_at"] is None or row["expires_at"] > ts:
                con.close()
                return True
            con.execute("DELETE FROM raid_permissions WHERE chat_id=? AND user_id=?", (chat_id, user_id))
            con.commit()
        row2 = con.execute("SELECT expires_at FROM global_permissions WHERE user_id=?", (user_id,)).fetchone()
        con.close()
        if row2 and (row2["expires_at"] is None or row2["expires_at"] > ts):
            return True
    except Exception:
        pass
    return False

async def is_group_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    try:
        member = await context.bot.get_chat_member(update.effective_chat.id, update.effective_user.id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        return False

async def check_raid_perm(update: Update, context: ContextTypes.DEFAULT_TYPE, stop=False):
    chat_id = update.effective_chat.id
    user = update.effective_user
    if has_raid_permission(chat_id, user.id) or await is_group_admin(update, context):
        return True
    tag = f'<a href="tg://user?id={user.id}">{user.first_name}</a>'
    msg = NO_STOP_PERM_MSG if stop else NO_PERM_MSG
    await safe_send(context.bot, chat_id, f"{tag} {msg}", parse_mode="HTML")
    return False

async def resolve_target(context, chat_id, args, reply_msg):
    if reply_msg and reply_msg.from_user:
        return reply_msg.from_user, list(args)
    remaining = list(args)
    if remaining:
        raw = remaining[0].strip()
        if raw.startswith("@") or raw.isdigit():
            try:
                lookup = raw[1:] if raw.startswith("@") else int(raw)
                member = await context.bot.get_chat_member(chat_id, lookup)
                return member.user, remaining[1:]
            except Exception:
                pass
    return None, remaining

def parse_duration(s: str) -> Optional[int]:
    m = re.match(r"^(\d+)([smhd])$", s.lower())
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]

async def stop_raid(chat_id: int, target_user_id: Optional[int] = None):
    tasks_to_cancel = []
    for k, task in list(active_raids.items()):
        if not k.startswith(str(chat_id)):
            continue
        if target_user_id is None or str(target_user_id) in k:
            tasks_to_cancel.append((k, task))
    for k, task in tasks_to_cancel:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        active_raids.pop(k, None)

# ---------------------------------------------------------------------------
# INLINE MENUS (FULL BOXES + BACK)
# ---------------------------------------------------------------------------

START_TEXT = (
    "👋 <b>Fusion Bot v6.1 Legendary</b>\n\n"
    "Raid, Moderation, Security, Fun, Info — sab kuch!\n"
    "Owner: <b>LOKI LAUFEYSON</b>"
)

HELP_TEXT = (
    "📖 <b>Help & Commands</b>\n\n"
    "Category select karo niche buttons se."
)

def main_keyboard():
    kb = [
        [InlineKeyboardButton("🔥 Raid", callback_data="cat_raid"),
         InlineKeyboardButton("🛡 Moderation", callback_data="cat_mod")],
        [InlineKeyboardButton("🔒 Security", callback_data="cat_sec"),
         InlineKeyboardButton("🎮 Fun", callback_data="cat_fun")],
        [InlineKeyboardButton("ℹ️ Info", callback_data="cat_info"),
         InlineKeyboardButton("📝 Templates", callback_data="cat_tpl")],
        [InlineKeyboardButton("🛠 Admin Panel", callback_data="adminpanel"),
         InlineKeyboardButton("📊 Stats", callback_data="stats")],
    ]
    return InlineKeyboardMarkup(kb)

def raid_keyboard():
    kb = [
        [InlineKeyboardButton("🔹 /tong", callback_data="help_tong"),
         InlineKeyboardButton("🔹 /Pinki", callback_data="help_pinki")],
        [InlineKeyboardButton("🔹 /Lunda", callback_data="help_lunda"),
         InlineKeyboardButton("🔹 /randraid", callback_data="help_randraid")],
        [InlineKeyboardButton("💣 /bomb", callback_data="help_bomb"),
         InlineKeyboardButton("⏰ /timedraid", callback_data="help_timedraid")],
        [InlineKeyboardButton("🔀 /multitag", callback_data="help_multitag"),
         InlineKeyboardButton("👻 /ghostraid", callback_data="help_ghostraid")],
        [InlineKeyboardButton("⚔️ /battle", callback_data="help_battle"),
         InlineKeyboardButton("⛔ /Stapall", callback_data="help_stapall")],
        [InlineKeyboardButton("🛡 /Givepawers", callback_data="help_givepawers"),
         InlineKeyboardButton("🚫 /Fokperm", callback_data="help_fokperm")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def mod_keyboard():
    kb = [
        [InlineKeyboardButton("⚠️ /warn", callback_data="help_warn"),
         InlineKeyboardButton("🔇 /mute", callback_data="help_mute")],
        [InlineKeyboardButton("🚫 /ban", callback_data="help_ban"),
         InlineKeyboardButton("✅ /unban", callback_data="help_unban")],
        [InlineKeyboardButton("👢 /kick", callback_data="help_kick"),
         InlineKeyboardButton("🧹 /purge", callback_data="help_purge")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def sec_keyboard():
    kb = [
        [InlineKeyboardButton("🌊 /antiflood", callback_data="help_antiflood"),
         InlineKeyboardButton("🔗 /antilink", callback_data="help_antilink")],
        [InlineKeyboardButton("🤬 /badword", callback_data="help_badword")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def fun_keyboard():
    kb = [
        [InlineKeyboardButton("🎲 /dice", callback_data="help_dice"),
         InlineKeyboardButton("🪙 /coinflip", callback_data="help_coinflip")],
        [InlineKeyboardButton("🎱 /8ball", callback_data="help_8ball"),
         InlineKeyboardButton("🔥 /roast", callback_data="help_roast")],
        [InlineKeyboardButton("❤️ /ship", callback_data="help_ship"),
         InlineKeyboardButton("⭐ /rate", callback_data="help_rate")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def info_keyboard():
    kb = [
        [InlineKeyboardButton("🆔 /id", callback_data="help_id"),
         InlineKeyboardButton("👤 /info", callback_data="help_info")],
        [InlineKeyboardButton("👑 /admins", callback_data="help_admins"),
         InlineKeyboardButton("🔍 /snipe", callback_data="help_snipe")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def tpl_keyboard():
    kb = [
        [InlineKeyboardButton("💾 /template save", callback_data="help_tpl_save"),
         InlineKeyboardButton("▶️ /template use", callback_data="help_tpl_use")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

def admin_keyboard():
    kb = [
        [InlineKeyboardButton("📊 Stats", callback_data="stats"),
         InlineKeyboardButton("📋 Raid List", callback_data="raidlist")],
        [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
    ]
    return InlineKeyboardMarkup(kb)

HELP_MAP = {
    "help_tong": "🔹 <b>/tong</b>\nReply + <code>/tong 2 hello</code>\nYa: <code>/tong 5 @user Hello</code>",
    "help_pinki": "🔹 <b>/Pinki</b>\nUsage: <code>/Pinki 20 hello dosto</code>",
    "help_lunda": "🔹 <b>/Lunda</b>\nReply + <code>/Lunda 20</code>\nYa: <code>/Lunda 20 @user</code>",
    "help_randraid": "🔹 <b>/randraid</b>\n<code>/randraid @user 10</code> — random insults",
    "help_bomb": "💣 <b>/bomb</b>\n<code>/bomb @user 5</code> — quick burst",
    "help_timedraid": "⏰ <b>/timedraid</b>\n<code>/timedraid 10 2 @user</code> — 10 msgs, 2s delay",
    "help_multitag": "🔀 <b>/multitag</b>\n<code>/multitag 5 @u1 @u2</code>",
    "help_ghostraid": "👻 <b>/ghostraid</b>\n<code>/ghostraid @user 5</code> — 10s me auto delete",
    "help_battle": "⚔️ <b>/battle</b>\n<code>/battle @u1 @u2 5</code>",
    "help_stapall": "⛔ <b>/Stapall</b>\nOwner/Admin only — sab raid stop",
    "help_givepawers": "🛡 <b>/Givepawers</b>\n<code>/Givepawers @user [1h]</code>",
    "help_fokperm": "🚫 <b>/Fokperm</b>\n<code>/Fokperm @user</code>",
    "help_warn": "⚠️ <b>/warn</b>\nReply/@user — 3 warnings = ban",
    "help_mute": "🔇 <b>/mute</b>\n<code>/mute @user 1h</code>",
    "help_ban": "🚫 <b>/ban</b>\nReply/@user — permanent ban",
    "help_unban": "✅ <b>/unban</b>\nReply/@user",
    "help_kick": "👢 <b>/kick</b>\nReply/@user",
    "help_purge": "🧹 <b>/purge</b>\nReply to first message",
    "help_antiflood": "🌊 <b>/antiflood on/off</b>",
    "help_antilink": "🔗 <b>/antilink on/off</b>",
    "help_badword": "🤬 <b>/badword add/remove/list <word></b>",
    "help_dice": "🎲 <b>/dice</b> — random 1-6",
    "help_coinflip": "🪙 <b>/coinflip</b> — Heads/Tails",
    "help_8ball": "🎱 <b>/8ball <question></b>",
    "help_roast": "🔥 <b>/roast [@user]</b>",
    "help_ship": "❤️ <b>/ship @u1 @u2</b>",
    "help_rate": "⭐ <b>/rate [@user]</b>",
    "help_id": "🆔 <b>/id</b> — user & chat id",
    "help_info": "👤 <b>/info [@user]</b>",
    "help_admins": "👑 <b>/admins</b> — admin list",
    "help_snipe": "🔍 <b>/snipe</b> — last deleted msg",
    "help_tpl_save": "💾 <b>/template save <name> <text></b>",
    "help_tpl_use": "▶️ <b>/template use <name></b>",
}

# ---------------------------------------------------------------------------
# START + SAFE CALLBACK
# ---------------------------------------------------------------------------

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    kb = main_keyboard()

    # Try video first
    if VIDEO_FILE_ID:
        try:
            await context.bot.send_video(
                chat_id=chat_id, video=VIDEO_FILE_ID,
                caption=START_TEXT, parse_mode="HTML", reply_markup=kb
            )
            return
        except (BadRequest, Forbidden):
            pass
        except Exception:
            pass

    if os.path.exists(VIDEO_PATH):
        try:
            with open(VIDEO_PATH, "rb") as vf:
                await context.bot.send_video(
                    chat_id=chat_id, video=vf,
                    caption=START_TEXT, parse_mode="HTML", reply_markup=kb
                )
            return
        except (BadRequest, Forbidden):
            pass
        except Exception:
            pass

    # Fallback: text message (video not allowed)
    await safe_send(context.bot, chat_id, START_TEXT, parse_mode="HTML", reply_markup=kb)

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return

    # Always answer immediately so Telegram spinner stops
    try:
        await query.answer()
    except Exception:
        pass

    data = query.data
    msg = query.message

    # Helper: edit safely whether message has media or text
    async def edit_safe(text, kb=None):
        try:
            if msg.caption is not None or msg.video or msg.photo or msg.animation or msg.document:
                await query.edit_message_caption(
                    caption=text, parse_mode="HTML", reply_markup=kb
                )
            else:
                await query.edit_message_text(
                    text=text, parse_mode="HTML", reply_markup=kb
                )
        except BadRequest:
            # Fallback: try text edit
            try:
                await query.edit_message_text(
                    text=text, parse_mode="HTML", reply_markup=kb
                )
            except Exception:
                pass
        except Exception:
            pass

    if data == "back_start":
        await edit_safe(START_TEXT, main_keyboard())
        return

    if data == "cat_raid":
        await edit_safe("🔥 <b>Raid Commands</b>", raid_keyboard())
        return
    if data == "cat_mod":
        await edit_safe("🛡 <b>Moderation Commands</b>", mod_keyboard())
        return
    if data == "cat_sec":
        await edit_safe("🔒 <b>Security Commands</b>", sec_keyboard())
        return
    if data == "cat_fun":
        await edit_safe("🎮 <b>Fun Commands</b>", fun_keyboard())
        return
    if data == "cat_info":
        await edit_safe("ℹ️ <b>Info Commands</b>", info_keyboard())
        return
    if data == "cat_tpl":
        await edit_safe("📝 <b>Template Commands</b>", tpl_keyboard())
        return

    if data == "adminpanel":
        await edit_safe("🛠 <b>Admin Panel</b>", admin_keyboard())
        return

    if data == "stats":
        text = f"<b>Stats</b>\nTotal Raids: <b>{raid_stats['total_raids']}</b>\nActive: <b>{len(active_raids)}</b>\nVersion: <b>{BOT_VERSION}</b>"
        await edit_safe(text, admin_keyboard())
        return

    if data == "raidlist":
        if not active_raids:
            await edit_safe("Koi active raid nahi hai.", admin_keyboard())
        else:
            lines = ["<b>Active Raids:</b>"] + [f"• <code>{k}</code>" for k in active_raids.keys()]
            await edit_safe("\n".join(lines), admin_keyboard())
        return

    if data in HELP_MAP:
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="back_start")]])
        await edit_safe(HELP_MAP[data], kb)
        return

# ---------------------------------------------------------------------------
# RAID COMMANDS
# ---------------------------------------------------------------------------

async def cmd_tong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    args = list(context.args or [])
    target, remaining = await resolve_target(context, chat_id, args, msg.reply_to_message)
    if not target:
        await msg.reply_text("Reply karo kisi user ko ya @username likho.")
        return
    count, parts = 10, []
    for a in remaining:
        if a.isdigit() and count == 10:
            count = int(a)
        else:
            parts.append(a)
    custom = " ".join(parts).strip()
    key = f"{chat_id}:tong:{target.id}"
    if key in active_raids:
        active_raids[key].cancel()
        del active_raids[key]

    async def loop():
        try:
            for _ in range(count):
                tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
                text = f"{custom} {tag}".strip() if custom else tag
                sent = await safe_send(context.bot, chat_id, text, parse_mode="HTML", reply_to_message_id=msg.message_id)
                if not sent:
                    break
        except asyncio.CancelledError:
            pass

    active_raids[key] = asyncio.create_task(loop())
    raid_stats["total_raids"] += 1
    await msg.reply_text(f"Raid started for {target.full_name} ({count} msgs)")

async def cmd_pinki(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    args = context.args or []
    if not args:
        await update.effective_message.reply_text("Usage: /Pinki <count> <message>")
        return
    try:
        count = int(args[0])
        msg_text = " ".join(args[1:]) if len(args) > 1 else "PINKI SPAM"
    except ValueError:
        count = 10
        msg_text = " ".join(args)
    key = f"{chat_id}:pinki"
    if key in active_raids:
        active_raids[key].cancel()
        del active_raids[key]

    async def loop():
        try:
            for _ in range(count):
                sent = await safe_send(context.bot, chat_id, msg_text)
                if not sent:
                    break
        except asyncio.CancelledError:
            pass

    active_raids[key] = asyncio.create_task(loop())
    await update.effective_message.reply_text(f"Pinki Raid Started ({count} msgs)")

async def cmd_lunda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    args = list(context.args or [])
    target, remaining = await resolve_target(context, chat_id, args, msg.reply_to_message)
    if not target:
        await msg.reply_text("Target batayein (Reply ya @username).")
        return
    count = 10
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    key = f"{chat_id}:lunda:{target.id}"
    if key in active_raids:
        active_raids[key].cancel()
        del active_raids[key]

    async def loop():
        try:
            for i in range(count):
                txt = LUNDA_MESSAGES[i % len(LUNDA_MESSAGES)]
                tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
                sent = await safe_send(context.bot, chat_id, f"{txt} {tag}", parse_mode="HTML")
                if not sent:
                    break
        except asyncio.CancelledError:
            pass

    active_raids[key] = asyncio.create_task(loop())
    raid_stats["total_raids"] += 1
    await msg.reply_text(f"Lunda Raid Started for {target.full_name} ({count} msgs)")

async def cmd_stapall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if not await check_raid_perm(update, context, stop=True):
        return
    await stop_raid(update.effective_chat.id)
    await update.effective_message.reply_text("⛔ All Raids Stopped!")

async def cmd_givepawers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if update.effective_user.id != OWNER_ID and not await is_group_admin(update, context):
        await update.effective_message.reply_text("Sirf Owner ya Admin de sakta hai powers.")
        return
    msg = update.effective_message
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username do ya reply karo.")
        return
    expires_at = None
    if remaining:
        dur = parse_duration(remaining[0])
        if dur:
            expires_at = now_ts() + dur
    con = db()
    con.execute("INSERT OR REPLACE INTO raid_permissions(chat_id,user_id,expires_at) VALUES(?,?,?)", (update.effective_chat.id, target.id, expires_at))
    con.commit()
    con.close()
    await msg.reply_text(f"{target.full_name} ko powers de di gayi!")

async def cmd_fokperm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if update.effective_user.id != OWNER_ID and not await is_group_admin(update, context):
        await update.effective_message.reply_text("Sirf Owner ya Admin hata sakta hai powers.")
        return
    msg = update.effective_message
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username do ya reply karo.")
        return
    con = db()
    con.execute("DELETE FROM raid_permissions WHERE chat_id=? AND user_id=?", (update.effective_chat.id, target.id))
    con.commit()
    con.close()
    await msg.reply_text(f"{target.full_name} ki powers hata di gayi!")

# ---------------------------------------------------------------------------
# OTHER COMMANDS (same as Phase 1)
# ---------------------------------------------------------------------------

async def cmd_randraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Target do.")
        return
    count = 10
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    key = f"{chat_id}:randraid:{target.id}"
    if key in active_raids:
        active_raids[key].cancel()
        del active_raids[key]

    async def loop():
        try:
            for _ in range(count):
                txt = random.choice(LUNDA_MESSAGES)
                tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
                sent = await safe_send(context.bot, chat_id, f"{txt} {tag}", parse_mode="HTML")
                if not sent:
                    break
        except asyncio.CancelledError:
            pass

    active_raids[key] = asyncio.create_task(loop())
    await msg.reply_text(f"Random Raid Started for {target.full_name} ({count} msgs)")

async def cmd_bomb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Target do.")
        return
    count = 5
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
    for _ in range(count):
        await safe_send(context.bot, chat_id, f"💣 BOMB {tag}", parse_mode="HTML")

async def cmd_timedraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    args = list(context.args or [])
    if len(args) < 2:
        await msg.reply_text("Usage: /timedraid <count> <interval> @user")
        return
    try:
        count, interval = int(args[0]), int(args[1])
    except ValueError:
        await msg.reply_text("Invalid numbers.")
        return
    target, _ = await resolve_target(context, chat_id, args[2:], msg.reply_to_message)
    if not target:
        await msg.reply_text("Target do.")
        return
    async def loop():
        for _ in range(count):
            tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
            await safe_send(context.bot, chat_id, f"⏰ {tag}", parse_mode="HTML")
            await asyncio.sleep(interval)
    asyncio.create_task(loop())
    await msg.reply_text(f"Timed raid started for {target.full_name}")

async def cmd_multitag(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    args = list(context.args or [])
    if len(args) < 2:
        await update.effective_message.reply_text("Usage: /multitag <count> @u1 @u2 ...")
        return
    try:
        count = int(args[0])
    except ValueError:
        return
    targets = []
    for a in args[1:]:
        if a.startswith("@"):
            try:
                m = await context.bot.get_chat_member(chat_id, a[1:])
                targets.append(m.user)
            except Exception:
                pass
    if not targets:
        await update.effective_message.reply_text("No valid targets.")
        return
    tags = " ".join(f'<a href="tg://user?id={u.id}">{u.first_name}</a>' for u in targets)
    for _ in range(count):
        await safe_send(context.bot, chat_id, f"🔥 MULTI {tags}", parse_mode="HTML")

async def cmd_ghostraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Target do.")
        return
    count = 5
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    await msg.reply_text(f"👻 Ghost raid started for {target.full_name} ({count} msgs).")
    async def loop():
        for i in range(count):
            tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
            sent = await safe_send(context.bot, chat_id, f"👻 GHOST {i+1} {tag}", parse_mode="HTML")
            if not sent:
                break
            await asyncio.sleep(10)
            try:
                await context.bot.delete_message(chat_id, sent.message_id)
            except Exception:
                pass
    asyncio.create_task(loop())

async def cmd_battle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    args = list(context.args or [])
    if len(args) < 3:
        await update.effective_message.reply_text("Usage: /battle @u1 @u2 <count>")
        return
    targets = []
    for a in args[:2]:
        if a.startswith("@"):
            try:
                m = await context.bot.get_chat_member(chat_id, a[1:])
                targets.append(m.user)
            except Exception:
                pass
    if len(targets) < 2:
        await update.effective_message.reply_text("Do valid users do.")
        return
    try:
        count = int(args[2])
    except ValueError:
        count = 5
    await update.effective_message.reply_text(f"⚔️ Battle started: {targets[0].first_name} vs {targets[1].first_name}!")
    for i in range(count):
        for t in targets:
            tag = f'<a href="tg://user?id={t.id}">{t.first_name}</a>'
            await safe_send(context.bot, chat_id, f"⚔️ Battle hit {i+1}: {tag}", parse_mode="HTML")
            await asyncio.sleep(0.5)

async def cmd_warn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Target do.")
        return
    con = db()
    row = con.execute("SELECT count FROM warnings WHERE chat_id=? AND user_id=?", (update.effective_chat.id, target.id)).fetchone()
    cnt = (row["count"] if row else 0) + 1
    con.execute("INSERT OR REPLACE INTO warnings(chat_id,user_id,count) VALUES(?,?,?)", (update.effective_chat.id, target.id, cnt))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"⚠️ {target.full_name} ko warning ({cnt}/3).")
    if cnt >= 3:
        try:
            await context.bot.ban_chat_member(update.effective_chat.id, target.id)
            await update.effective_message.reply_text(f"🚫 {target.full_name} ban ho gaya.")
        except Exception:
            pass

async def cmd_mute(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        return
    dur = 3600
    if remaining:
        d = parse_duration(remaining[0])
        if d:
            dur = d
    until = datetime.now(timezone.utc) + timedelta(seconds=dur)
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, target.id,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=until,
        )
        await update.effective_message.reply_text(f"🔇 {target.full_name} mute for {dur}s.")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await update.effective_message.reply_text(f"🚫 {target.full_name} ban ho gaya.")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        return
    try:
        await context.bot.unban_chat_member(update.effective_chat.id, target.id)
        await update.effective_message.reply_text(f"✅ {target.full_name} unban ho gaya.")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_kick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await context.bot.unban_chat_member(update.effective_chat.id, target.id)
        await update.effective_message.reply_text(f"👢 {target.full_name} kick ho gaya.")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_purge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    if not update.effective_message.reply_to_message:
        await update.effective_message.reply_text("Reply to first message to purge.")
        return
    start_id = update.effective_message.reply_to_message.message_id
    end_id = update.effective_message.message_id
    deleted = 0
    for mid in range(start_id, end_id + 1):
        try:
            await context.bot.delete_message(update.effective_chat.id, mid)
            deleted += 1
        except Exception:
            pass
    await safe_send(context.bot, update.effective_chat.id, f"🧹 Purged {deleted} messages.")

async def cmd_antiflood(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    args = context.args or []
    if not args:
        await update.effective_message.reply_text("Usage: /antiflood on/off")
        return
    val = 1 if args[0].lower() == "on" else 0
    con = db()
    con.execute("INSERT OR REPLACE INTO group_settings(chat_id, antiflood) VALUES(?,?)", (update.effective_chat.id, val))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"🌊 AntiFlood {'ON' if val else 'OFF'}")

async def cmd_antilink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    args = context.args or []
    if not args:
        await update.effective_message.reply_text("Usage: /antilink on/off")
        return
    val = 1 if args[0].lower() == "on" else 0
    con = db()
    con.execute("INSERT OR REPLACE INTO group_settings(chat_id, antilink) VALUES(?,?)", (update.effective_chat.id, val))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"🔗 AntiLink {'ON' if val else 'OFF'}")

async def cmd_badword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    args = list(context.args or [])
    if not args:
        await update.effective_message.reply_text("Usage: /badword add/remove/list <word>")
        return
    action = args[0].lower()
    chat_id = update.effective_chat.id
    con = db()
    if action == "add" and len(args) > 1:
        w = args[1].lower()
        con.execute("INSERT OR IGNORE INTO badwords(chat_id, word) VALUES(?,?)", (chat_id, w))
        con.commit()
        await update.effective_message.reply_text(f"✅ Added: {w}")
    elif action == "remove" and len(args) > 1:
        w = args[1].lower()
        con.execute("DELETE FROM badwords WHERE chat_id=? AND word=?", (chat_id, w))
        con.commit()
        await update.effective_message.reply_text(f"🗑 Removed: {w}")
    elif action == "list":
        rows = con.execute("SELECT word FROM badwords WHERE chat_id=?", (chat_id,)).fetchall()
        await update.effective_message.reply_text("Badwords: " + (", ".join(r["word"] for r in rows) if rows else "None"))
    con.close()

async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    c = update.effective_chat
    await update.effective_message.reply_text(f"👤 User ID: <code>{u.id}</code>\n💬 Chat ID: <code>{c.id}</code>", parse_mode="HTML")

async def cmd_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        target = update.effective_user
    await update.effective_message.reply_text(
        f"<b>User Info</b>\nName: {target.full_name}\nID: <code>{target.id}</code>\nUsername: @{target.username or 'N/A'}",
        parse_mode="HTML",
    )

async def cmd_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    try:
        admins = await context.bot.get_chat_administrators(update.effective_chat.id)
        lines = [f"👑 {a.user.full_name}" for a in admins]
        await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_snipe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = snipe_cache.get(update.effective_chat.id)
    if not data:
        await update.effective_message.reply_text("Kuch delete nahi hua recently.")
        return
    await update.effective_message.reply_text(f"<b>Sniped from {data['user']}:</b>\n<code>{html.escape(data['text'])}</code>", parse_mode="HTML")

async def cmd_dice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"🎲 You rolled: {random.randint(1, 6)}")

async def cmd_coinflip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("🪙 " + random.choice(["Heads", "Tails"]))

async def cmd_8ball(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"🎱 {random.choice(['Yes', 'No', 'Maybe', 'Definitely', 'Ask again later'])}")

async def cmd_roast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        target = update.effective_user
    roasts = ["Tera face dekh ke mirror bhi rota hai 😂", "Tu itna slow hai ki shadow bhi wait karta hai 😂", "Teri baaton se WiFi disconnect ho jata hai 😂"]
    await update.effective_message.reply_text(f"{target.first_name} — {random.choice(roasts)}")

async def cmd_ship(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = list(context.args or [])
    if len(args) < 2:
        await update.effective_message.reply_text("Usage: /ship @u1 @u2")
        return
    await update.effective_message.reply_text(f"❤️ {args[0]} + {args[1]} = {random.randint(0, 100)}% love!")

async def cmd_rate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"⭐ Rating: {random.randint(1, 10)}/10")

async def cmd_template(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    args = list(context.args or [])
    if len(args) < 2:
        await update.effective_message.reply_text("Usage: /template save/use <name> [text]")
        return
    action, name = args[0].lower(), args[1]
    con = db()
    if action == "save":
        content = " ".join(args[2:])
        if not content:
            await update.effective_message.reply_text("Content do.")
            return
        con.execute("INSERT OR REPLACE INTO templates(name, content) VALUES(?,?)", (name, content))
        con.commit()
        await update.effective_message.reply_text(f"✅ Template '{name}' saved.")
    elif action == "use":
        row = con.execute("SELECT content FROM templates WHERE name=?", (name,)).fetchone()
        await update.effective_message.reply_text(row["content"] if row else "Template nahi mila.")
    con.close()

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    LOG.error(f"Exception: {context.error}")
    try:
        await context.bot.send_message(OWNER_ID, f"⚠️ Error:\n<code>{context.error}</code>", parse_mode="HTML")
    except Exception:
        pass

# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    init_db()
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise ValueError("BOT_TOKEN environment variable not set")

    application = Application.builder().token(token).build()

    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("tong", cmd_tong))
    application.add_handler(CommandHandler("Pinki", cmd_pinki))
    application.add_handler(CommandHandler("Lunda", cmd_lunda))
    application.add_handler(CommandHandler("Stapall", cmd_stapall))
    application.add_handler(CommandHandler("Givepawers", cmd_givepawers))
    application.add_handler(CommandHandler("Fokperm", cmd_fokperm))
    application.add_handler(CommandHandler("randraid", cmd_randraid))
    application.add_handler(CommandHandler("bomb", cmd_bomb))
    application.add_handler(CommandHandler("timedraid", cmd_timedraid))
    application.add_handler(CommandHandler("multitag", cmd_multitag))
    application.add_handler(CommandHandler("ghostraid", cmd_ghostraid))
    application.add_handler(CommandHandler("battle", cmd_battle))
    application.add_handler(CommandHandler("warn", cmd_warn))
    application.add_handler(CommandHandler("mute", cmd_mute))
    application.add_handler(CommandHandler("ban", cmd_ban))
    application.add_handler(CommandHandler("unban", cmd_unban))
    application.add_handler(CommandHandler("kick", cmd_kick))
    application.add_handler(CommandHandler("purge", cmd_purge))
    application.add_handler(CommandHandler("antiflood", cmd_antiflood))
    application.add_handler(CommandHandler("antilink", cmd_antilink))
    application.add_handler(CommandHandler("badword", cmd_badword))
    application.add_handler(CommandHandler("id", cmd_id))
    application.add_handler(CommandHandler("info", cmd_info))
    application.add_handler(CommandHandler("admins", cmd_admins))
    application.add_handler(CommandHandler("snipe", cmd_snipe))
    application.add_handler(CommandHandler("dice", cmd_dice))
    application.add_handler(CommandHandler("coinflip", cmd_coinflip))
    application.add_handler(CommandHandler("8ball", cmd_8ball))
    application.add_handler(CommandHandler("roast", cmd_roast))
    application.add_handler(CommandHandler("ship", cmd_ship))
    application.add_handler(CommandHandler("rate", cmd_rate))
    application.add_handler(CommandHandler("template", cmd_template))

    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_error_handler(error_handler)

    application.run_polling(allowed_updates=[])

if __name__ == "__main__":
    main()
