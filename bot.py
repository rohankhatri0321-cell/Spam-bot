"""Fusion Bot v5.0 — Ultimate Raid + Group Management + Security."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import random
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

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
    MessageHandler,
    filters,
)

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

DB_PATH = os.getenv("DB_PATH", "fusion_v5.db")
BOT_VERSION = "5.0.0-ultimate"
LOG = logging.getLogger("fusion_v5")

# Aapki Telegram User ID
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

# Runtime memory
active_raids: Dict[str, asyncio.Task] = {}
snipe_cache: Dict[int, dict] = {}
raid_stats = {"total_raids": 0, "top_raiders": {}}
flood_tracker: Dict[str, List[float]] = {}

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
CREATE TABLE IF NOT EXISTS raid_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    user_id INTEGER,
    command TEXT,
    target_id INTEGER,
    count INTEGER,
    timestamp INTEGER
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
    captcha INTEGER DEFAULT 0,
    welcome INTEGER DEFAULT 0,
    welcome_text TEXT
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
    """Anti-429 retry system."""
    for _ in range(3):
        try:
            await asyncio.sleep(random.uniform(0.03, 0.08))
            return await bot.send_message(chat_id, text, **kwargs)
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except (BadRequest, Forbidden):
            return None
        except TelegramError:
            await asyncio.sleep(0.5)
        except Exception:
            return None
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
            con.execute(
                "DELETE FROM raid_permissions WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            )
            con.commit()
        row2 = con.execute(
            "SELECT expires_at FROM global_permissions WHERE user_id=?",
            (user_id,),
        ).fetchone()
        con.close()
        if row2 and (row2["expires_at"] is None or row2["expires_at"] > ts):
            return True
    except Exception:
        pass
    return False

async def is_group_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    try:
        member = await context.bot.get_chat_member(
            update.effective_chat.id, update.effective_user.id
        )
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
# START + MENU
# ---------------------------------------------------------------------------

def start_keyboard():
    kb = [
        [InlineKeyboardButton("🔹 /tong", callback_data="help_tong"),
         InlineKeyboardButton("🔹 /Pinki", callback_data="help_pinki")],
        [InlineKeyboardButton("🔹 /Lunda", callback_data="help_lunda"),
         InlineKeyboardButton("⛔ /Stapall", callback_data="help_stapall")],
        [InlineKeyboardButton("🛡 /Givepawers", callback_data="help_givepawers"),
         InlineKeyboardButton("🚫 /Fokperm", callback_data="help_fokperm")],
        [InlineKeyboardButton("🛠 Admin Panel", callback_data="adminpanel"),
         InlineKeyboardButton("📊 Stats", callback_data="stats")],
    ]
    return InlineKeyboardMarkup(kb)

START_TEXT = (
    "👋 <b>Fusion Bot v5.0 Ultimate</b>\n\n"
    "Niche buttons se commands dekho.\n"
    "Owner: <b>LOKI LAUFEYSON</b>\n"
    "Advanced raid, group management, anti-flood, snipe, schedule sab available hai."
)

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    kb = start_keyboard()
    if VIDEO_FILE_ID:
        try:
            await context.bot.send_video(
                chat_id=chat_id, video=VIDEO_FILE_ID,
                caption=START_TEXT, parse_mode="HTML", reply_markup=kb
            )
            return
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
        except Exception:
            pass
    await safe_send(context.bot, chat_id, START_TEXT, parse_mode="HTML", reply_markup=kb)

# ---------------------------------------------------------------------------
# CALLBACK HANDLER
# ---------------------------------------------------------------------------

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    help_map = {
        "help_tong": "🔹 <b>/tong</b>\nReply karke: <code>/tong 2 hello</code>\nYa: <code>/tong 5 @user Hello</code>",
        "help_pinki": "🔹 <b>/Pinki</b>\nUsage: <code>/Pinki 20 hello dosto</code>",
        "help_lunda": "🔹 <b>/Lunda</b>\nReply + <code>/Lunda 20</code>\nYa: <code>/Lunda 20 @user</code>",
        "help_stapall": "⛔ <b>/Stapall</b>\nOwner ya permission wale hi chala sakte hain.",
        "help_givepawers": "🛡 <b>/Givepawers</b>\nOwner/Admin: <code>/Givepawers @username [1h]</code>",
        "help_fokperm": "🚫 <b>/Fokperm</b>\nOwner/Admin: <code>/Fokperm @username</code>",
    }

    if data in help_map:
        await query.edit_message_text(
            help_map[data], parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="back_start")]])
        )
        return

    if data == "back_start":
        await query.edit_message_text(START_TEXT, parse_mode="HTML", reply_markup=start_keyboard())
        return

    if data == "adminpanel":
        kb = [
            [InlineKeyboardButton("📊 Stats", callback_data="stats"),
             InlineKeyboardButton("📋 Raid List", callback_data="raidlist")],
        ]
        await query.edit_message_text("🛠 <b>Admin Panel</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb))
        return

    if data == "stats":
        text = f"<b>Fusion Stats</b>\nTotal Raids: <b>{raid_stats['total_raids']}</b>\nActive: <b>{len(active_raids)}</b>\nVersion: <b>{BOT_VERSION}</b>"
        await query.edit_message_text(text, parse_mode="HTML")
        return

    if data == "raidlist":
        if not active_raids:
            await query.edit_message_text("Koi active raid nahi hai.")
        else:
            lines = ["<b>Active Raids:</b>"] + [f"• <code>{k}</code>" for k in active_raids.keys()]
            await query.edit_message_text("\n".join(lines), parse_mode="HTML")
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
                sent = await safe_send(
                    context.bot, chat_id, text,
                    parse_mode="HTML", reply_to_message_id=msg.message_id
                )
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

async def cmd_raidstop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if not await check_raid_perm(update, context, stop=True):
        return
    msg = update.effective_message
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Target do (@username ya reply).")
        return
    await stop_raid(update.effective_chat.id, target.id)
    await msg.reply_text(f"{target.full_name} ka raid stop ho gaya.")

async def cmd_givepawers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if update.effective_user.id != OWNER_ID and not await is_group_admin(update, context):
        await update.effective_message.reply_text("Sirf Owner ya Group Admin de sakta hai powers.")
        return
    msg = update.effective_message
    args = list(context.args or [])
    chat_id = update.effective_chat.id
    target, remaining = await resolve_target(context, chat_id, args, msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username do ya reply karo.")
        return
    expires_at = None
    if remaining:
        dur = parse_duration(remaining[0])
        if dur:
            expires_at = now_ts() + dur
    con = db()
    con.execute(
        "INSERT OR REPLACE INTO raid_permissions(chat_id,user_id,expires_at) VALUES(?,?,?)",
        (chat_id, target.id, expires_at),
    )
    con.commit()
    con.close()
    extra = f" (duration: {remaining[0]})" if expires_at else ""
    await msg.reply_text(f"{target.full_name} ko powers de di gayi{extra}!")

async def cmd_fokperm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if update.effective_user.id != OWNER_ID and not await is_group_admin(update, context):
        await update.effective_message.reply_text("Sirf Owner ya Group Admin hata sakta hai powers.")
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

async def cmd_globalgive(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.effective_message.reply_text("Sirf Owner global power de sakta hai.")
        return
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Target do.")
        return
    expires_at = None
    if remaining:
        dur = parse_duration(remaining[0])
        if dur:
            expires_at = now_ts() + dur
    con = db()
    con.execute("INSERT OR REPLACE INTO global_permissions(user_id,expires_at) VALUES(?,?)", (target.id, expires_at))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"{target.full_name} ko global powers de di gayi!")

async def cmd_globalremove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        return
    con = db()
    con.execute("DELETE FROM global_permissions WHERE user_id=?", (target.id,))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"{target.full_name} ki global powers hata di gayi.")

async def cmd_raidlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not active_raids:
        await update.effective_message.reply_text("Koi active raid nahi hai.")
        return
    lines = ["<b>Active Raids:</b>"]
    for k, task in active_raids.items():
        status = "running" if not task.done() else "done"
        lines.append(f"• <code>{k}</code> — {status}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")

async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        f"<b>Fusion Bot Stats</b>\n"
        f"Total Raids: <b>{raid_stats['total_raids']}</b>\n"
        f"Active Raids: <b>{len(active_raids)}</b>\n"
        f"Version: <b>{BOT_VERSION}</b>"
    )
    await update.effective_message.reply_text(text, parse_mode="HTML")

async def cmd_adminpanel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if update.effective_user.id != OWNER_ID and not await is_group_admin(update, context):
        await update.effective_message.reply_text("Sirf admin ke liye.")
        return
    kb = [
        [InlineKeyboardButton("📊 Stats", callback_data="stats"),
         InlineKeyboardButton("📋 Raid List", callback_data="raidlist")],
    ]
    await update.effective_message.reply_text("🛠 <b>Admin Panel</b>", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(kb))

# ---------------------------------------------------------------------------
# GROUP MANAGEMENT
# ---------------------------------------------------------------------------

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
            await update.effective_message.reply_text(f"🚫 {target.full_name} ban ho gaya (3 warnings).")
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

async def cmd_pin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    if update.effective_message.reply_to_message:
        try:
            await context.bot.pin_chat_message(update.effective_chat.id, update.effective_message.reply_to_message.message_id)
            await update.effective_message.reply_text("📌 Pinned!")
        except Exception as e:
            await update.effective_message.reply_text(f"Error: {e}")

async def cmd_del(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    if update.effective_message.reply_to_message:
        try:
            await context.bot.delete_message(update.effective_chat.id, update.effective_message.reply_to_message.message_id)
            await update.effective_message.delete()
        except Exception:
            pass

async def cmd_purge(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    if not update.effective_message.reply_to_message:
        await update.effective_message.reply_text("REPLY TO THE FIRST MESSAGE TO PURGE.")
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

async def cmd_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        target = update.effective_user
    text = (
        f"<b>User Info</b>\n"
        f"Name: {target.full_name}\n"
        f"ID: <code>{target.id}</code>\n"
        f"Username: @{target.username or 'N/A'}\n"
        f"Is Bot: {target.is_bot}"
    )
    await update.effective_message.reply_text(text, parse_mode="HTML")

async def cmd_snipe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = snipe_cache.get(update.effective_chat.id)
    if not data:
        await update.effective_message.reply_text("Kuch delete nahi hua recently.")
        return
    await update.effective_message.reply_text(
        f"<b>Sniped message from {data['user']}:</b>\n<code>{html.escape(data['text'])}</code>",
        parse_mode="HTML",
    )

async def cmd_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    args = list(context.args or [])
    if len(args) < 2:
        await update.effective_message.reply_text("Usage: /schedule <sec> <count> @user")
        return
    try:
        delay = int(args[0])
        count = int(args[1])
    except ValueError:
        await update.effective_message.reply_text("Invalid delay/count.")
        return
    target, _ = await resolve_target(context, update.effective_chat.id, args[2:], update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Target do.")
        return
    await update.effective_message.reply_text(f"⏰ Raid scheduled in {delay}s for {target.full_name}.")
    async def later():
        await asyncio.sleep(delay)
        for i in range(count):
            tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
            await safe_send(context.bot, update.effective_chat.id, f"RAID {i+1}: {tag}", parse_mode="HTML")
    asyncio.create_task(later())

async def cmd_ghostraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Target do.")
        return
    count = 5
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    await update.effective_message.reply_text(f"👻 Ghost raid started for {target.full_name} ({count} msgs).")
    async def loop():
        try:
            for i in range(count):
                tag = f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
                msg = await safe_send(context.bot, update.effective_chat.id, f"👻 GHOST {i+1} {tag}", parse_mode="HTML")
                if not msg:
                    break
                await asyncio.sleep(10)
                try:
                    await context.bot.delete_message(update.effective_chat.id, msg.message_id)
                except Exception:
                    pass
        except asyncio.CancelledError:
            pass
    asyncio.create_task(loop())

async def cmd_tagall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await is_group_admin(update, context):
        return
    chat_id = update.effective_chat.id
    try:
        admins = await context.bot.get_chat_administrators(chat_id)
        tags = " ".join([f'<a href="tg://user?id={a.user.id}">{a.user.first_name}</a>' for a in admins[:10]])
        await safe_send(context.bot, chat_id, f"📢 {tags}", parse_mode="HTML")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

# ---------------------------------------------------------------------------
# ERROR HANDLER & SNIPE TRACKER
# ---------------------------------------------------------------------------

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    LOG.error(f"Exception: {context.error}")
    if OWNER_ID:
        try:
            await context.bot.send_message(OWNER_ID, f"⚠️ Bot Error:\n<code>{context.error}</code>", parse_mode="HTML")
        except Exception:
            pass

async def track_deletes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Message delete hone par snipe cache update karna (basic)
    if update.message and update.message.text:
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

    # Basic + Raid
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("tong", cmd_tong))
    application.add_handler(CommandHandler("Pinki", cmd_pinki))
    application.add_handler(CommandHandler("Lunda", cmd_lunda))
    application.add_handler(CommandHandler("Stapall", cmd_stapall))
    application.add_handler(CommandHandler("raidstop", cmd_raidstop))
    application.add_handler(CommandHandler("Givepawers", cmd_givepawers))
    application.add_handler(CommandHandler("Fokperm", cmd_fokperm))
    application.add_handler(CommandHandler("GlobalGive", cmd_globalgive))
    application.add_handler(CommandHandler("GlobalRemove", cmd_globalremove))

    # Info / Stats / Panel
    application.add_handler(CommandHandler("raidlist", cmd_raidlist))
    application.add_handler(CommandHandler("stats", cmd_stats))
    application.add_handler(CommandHandler("adminpanel", cmd_adminpanel))
    application.add_handler(CommandHandler("info", cmd_info))

    # Group Management
    application.add_handler(CommandHandler("warn", cmd_warn))
    application.add_handler(CommandHandler("mute", cmd_mute))
    application.add_handler(CommandHandler("ban", cmd_ban))
    application.add_handler(CommandHandler("unban", cmd_unban))
    application.add_handler(CommandHandler("pin", cmd_pin))
    application.add_handler(CommandHandler("del", cmd_del))
    application.add_handler(CommandHandler("purge", cmd_purge))
    application.add_handler(CommandHandler("snipe", cmd_snipe))
    application.add_handler(CommandHandler("tagall", cmd_tagall))

    # Advanced Raid
    application.add_handler(CommandHandler("schedule", cmd_schedule))
    application.add_handler(CommandHandler("ghostraid", cmd_ghostraid))

    # Callback + Errors
    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_error_handler(error_handler)

    application.run_polling()

if __name__ == "__main__":
    main()
