"""Fusion Bot v8.2 — God-Tier Raid Bot (Clean Menu + Fixed Owner Permissions)."""

from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import sqlite3
import time
from typing import Dict, List, Optional

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType
from telegram.error import BadRequest, Forbidden, RetryAfter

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

DB_PATH = os.getenv("DB_PATH", "fusion_v82.db")
BOT_VERSION = "8.2.0-god-tier-clean"
LOG = logging.getLogger("fusion_v82")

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
paused_raids: Dict[str, asyncio.Event] = {}
raid_queue: List[dict] = []
saved_targets: Dict[int, List[int]] = {}
last_hit: Dict[int, int] = {}
raid_stats = {"total_raids": 0, "total_msgs": 0}
raid_cooldowns: Dict[str, float] = {}
raid_limits: Dict[int, int] = {}

USERNAME_CACHE: Dict[str, dict] = {}
ID_CACHE: Dict[int, dict] = {}

class SimpleTarget:
    def __init__(self, user_id: Optional[int], username: Optional[str], first_name: str):
        self.id = user_id
        self.username = username
        self.first_name = first_name
        self.full_name = first_name if first_name else (f"@{username}" if username else str(user_id))

# ---------------------------------------------------------------------------
# DATABASE
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS raid_permissions (
    chat_id INTEGER NOT NULL,
    target_key TEXT NOT NULL,
    user_id INTEGER,
    username TEXT,
    expires_at INTEGER,
    PRIMARY KEY(chat_id, target_key)
);
CREATE TABLE IF NOT EXISTS global_permissions (
    target_key TEXT PRIMARY KEY,
    user_id INTEGER,
    username TEXT,
    expires_at INTEGER
);
CREATE TABLE IF NOT EXISTS users_cache (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT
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
# CACHE & HELPERS
# ---------------------------------------------------------------------------

def now_ts() -> int:
    return int(time.time())

def cache_user(user):
    if not user or not getattr(user, "id", None):
        return
    uid = user.id
    uname = (getattr(user, "username", None) or "").lower() or None
    fname = getattr(user, "first_name", None) or (f"@{uname}" if uname else str(uid))
    info = {"id": uid, "username": uname, "first_name": fname}
    ID_CACHE[uid] = info
    if uname:
        USERNAME_CACHE[uname] = info
        try:
            con = db()
            con.execute(
                "INSERT OR REPLACE INTO users_cache(user_id, username, first_name) VALUES(?,?,?)",
                (uid, uname, fname),
            )
            # Update any username-only permission to real user_id
            con.execute(
                "UPDATE raid_permissions SET user_id=?, target_key=? WHERE LOWER(username)=? AND (user_id IS NULL OR user_id=0 OR target_key=?)",
                (uid, str(uid), uname, uname),
            )
            con.execute(
                "UPDATE global_permissions SET user_id=?, target_key=? WHERE LOWER(username)=? AND (user_id IS NULL OR user_id=0 OR target_key=?)",
                (uid, str(uid), uname, uname),
            )
            con.commit()
            con.close()
        except Exception:
            pass

async def cache_user_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        if update.message:
            if update.message.from_user:
                cache_user(update.message.from_user)
            if update.message.reply_to_message and update.message.reply_to_message.from_user:
                cache_user(update.message.reply_to_message.from_user)
            for ent in (update.message.entities or []):
                if ent.type == "text_mention" and ent.user:
                    cache_user(ent.user)
    except Exception:
        pass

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

def has_raid_permission(chat_id: int, user_id: int, username: Optional[str] = None) -> bool:
    if user_id == OWNER_ID:
        return True
    ts = now_ts()
    uname = (username or "").lower() or None
    try:
        con = db()
        row = con.execute(
            "SELECT expires_at FROM raid_permissions WHERE chat_id=? AND (user_id=? OR target_key=? OR (username IS NOT NULL AND LOWER(username)=?))",
            (chat_id, user_id, str(user_id), uname),
        ).fetchone()
        if row:
            if row["expires_at"] is None or row["expires_at"] > ts:
                con.close()
                return True
            con.execute("DELETE FROM raid_permissions WHERE chat_id=? AND user_id=?", (chat_id, user_id))
            con.commit()
        row2 = con.execute(
            "SELECT expires_at FROM global_permissions WHERE user_id=? OR target_key=? OR (username IS NOT NULL AND LOWER(username)=?)",
            (user_id, str(user_id), uname),
        ).fetchone()
        con.close()
        if row2 and (row2["expires_at"] is None or row2["expires_at"] > ts):
            return True
    except Exception:
        pass
    return False

async def check_raid_perm(update: Update, context: ContextTypes.DEFAULT_TYPE, stop=False):
    chat_id = update.effective_chat.id
    user = update.effective_user
    cache_user(user)
    if has_raid_permission(chat_id, user.id, getattr(user, "username", None)):
        return True
    tag = f'<a href="tg://user?id={user.id}">{user.first_name}</a>'
    msg = NO_STOP_PERM_MSG if stop else NO_PERM_MSG
    await safe_send(context.bot, chat_id, f"{tag} {msg}", parse_mode="HTML")
    return False

def make_tag(target) -> str:
    if target.id:
        return f'<a href="tg://user?id={target.id}">{target.first_name}</a>'
    if target.username:
        return f"@{target.username}"
    return str(target.first_name)

async def resolve_target(context, chat_id, args, reply_msg):
    if reply_msg and reply_msg.from_user:
        cache_user(reply_msg.from_user)
        return SimpleTarget(
            reply_msg.from_user.id,
            reply_msg.from_user.username,
            reply_msg.from_user.first_name,
        ), list(args)

    remaining = list(args)
    for i, raw in enumerate(remaining):
        raw = raw.strip()
        if not raw:
            continue
        if raw.isdigit():
            uid = int(raw)
            info = ID_CACHE.get(uid)
            if not info:
                try:
                    con = db()
                    r = con.execute("SELECT username, first_name FROM users_cache WHERE user_id=?", (uid,)).fetchone()
                    con.close()
                    if r:
                        info = {"id": uid, "username": r["username"], "first_name": r["first_name"]}
                except Exception:
                    pass
            t = SimpleTarget(uid, info["username"] if info else None, info["first_name"] if info else f"User {uid}")
            return t, remaining[:i] + remaining[i+1:]

        if raw.startswith("@") and len(raw) > 1:
            uname = raw[1:].lower()
            info = USERNAME_CACHE.get(uname)
            if not info:
                try:
                    con = db()
                    r = con.execute("SELECT user_id, first_name FROM users_cache WHERE username=?", (uname,)).fetchone()
                    con.close()
                    if r:
                        info = {"id": r["user_id"], "username": uname, "first_name": r["first_name"]}
                except Exception:
                    pass
            if not info:
                try:
                    admins = await context.bot.get_chat_administrators(chat_id)
                    for a in admins:
                        cache_user(a.user)
                    info = USERNAME_CACHE.get(uname)
                except Exception:
                    pass
            if info:
                return SimpleTarget(info["id"], uname, info["first_name"]), remaining[:i] + remaining[i+1:]
            return SimpleTarget(None, raw[1:], f"@{raw[1:]}"), remaining[:i] + remaining[i+1:]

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
# START & CLEAN MENUS (ONLY 6 CATEGORIES)
# ---------------------------------------------------------------------------

START_TEXT = (
    "👋 <b>Fusion Bot v8.2 God-Tier Raid</b>\n\n"
    "Pure Raid Bot — Direct @username / User ID support!\n"
    "Owner: <b>LOKI LAUFEYSON</b>"
)

def main_keyboard():
    kb = [
        [InlineKeyboardButton("⚡ Speed Modes", callback_data="cat_speed"),
         InlineKeyboardButton("🎭 Content Modes", callback_data="cat_content")],
        [InlineKeyboardButton("🧠 Smart Control", callback_data="cat_control"),
         InlineKeyboardButton("🎯 Target Tools", callback_data="cat_target")],
        [InlineKeyboardButton("📊 Stats", callback_data="stats"),
         InlineKeyboardButton("🛠 Admin", callback_data="adminpanel")],
    ]
    return InlineKeyboardMarkup(kb)

def back_kb():
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="back_start")]])

HELP_MAP = {
    "help_burst": "⚡ <b>/burst @user 50</b> — super fast",
    "help_microburst": "⚡ <b>/microburst @user 5</b> — 0.01s delay",
    "help_slowraid": "🐢 <b>/slowraid @user 10 5</b> — 5s delay",
    "help_interval": "⏱ <b>/interval @user 10 2</b> — 2s gap",
    "help_randomdelay": "🎲 <b>/randomdelay @user 20</b> — random delay",
    "help_wave": "🌊 <b>/wave @user 3</b> — 3 waves",
    "help_speedtest": "🚀 <b>/speedtest</b> — latency test",
    "help_tong": "🔹 <b>/tong 3 @user hello</b> — tag + custom msg",
    "help_pinki": "🔹 <b>/Pinki 20 hello</b> — bina tag spam",
    "help_lunda": "🔹 <b>/Lunda 20 @user</b> — fixed insults + tag",
    "help_medley": "🎵 <b>/medley @user 20</b> — mix messages",
    "help_tagraid": "🏷 <b>/tagraid @user 30</b> — only tag",
    "help_mentionraid": "📣 <b>/mentionraid @user 20</b> — mention",
    "help_boldraid": "🔠 <b>/boldraid @user 10</b>",
    "help_italicraid": "🔠 <b>/italicraid @user 10</b>",
    "help_monoraid": "🔠 <b>/monoraid @user 10</b>",
    "help_spoilerraid": "🔠 <b>/spoilerraid @user 10</b>",
    "help_emojiraid": "😀 <b>/emojiraid @user 10</b>",
    "help_customraid": "✏️ <b>/customraid @user 10 msg</b>",
    "help_replyraid": "💬 <b>/replyraid 10</b> — reply karke",
    "help_stickerraid": "🧩 <b>/stickerraid 10</b> — reply sticker",
    "help_gifraid": "🎞 <b>/gifraid 10</b> — reply GIF",
    "help_photoraid": "🖼 <b>/photoraid 10</b> — reply photo",
    "help_videoraid": "🎥 <b>/videoraid 10</b> — reply video",
    "help_voiceraid": "🎙 <b>/voiceraid 10</b> — reply voice",
    "help_docraid": "📄 <b>/docraid 10</b> — reply doc",
    "help_stapall": "⛔ <b>/Stapall</b> — sab raid stop (Owner/Perm only)",
    "help_raidstop": "⛔ <b>/raidstop @user</b>",
    "help_raidpause": "⏸ <b>/raidpause</b>",
    "help_raidresume": "▶️ <b>/raidresume</b>",
    "help_raidlist": "📋 <b>/raidlist</b>",
    "help_raidqueue": "📋 <b>/raidqueue</b>",
    "help_raidcancel": "❌ <b>/raidcancel</b>",
    "help_autostop": "⏱ <b>/autostop 30</b>",
    "help_raidcooldown": "⏳ <b>/raidcooldown @user 30s</b>",
    "help_raidlimit": "🔢 <b>/raidlimit @user 100</b>",
    "help_savetarget": "💾 <b>/savetarget @user</b>",
    "help_listtargets": "📋 <b>/listtargets</b>",
    "help_cleartargets": "🗑 <b>/cleartargets</b>",
    "help_targetrandom": "🎯 <b>/targetrandom</b>",
    "help_targetadmin": "🎯 <b>/targetadmin</b>",
    "help_targetnew": "🎯 <b>/targetnew</b>",
    "help_lasthit": "🎯 <b>/lasthit</b>",
    "help_givepawers": "🛡 <b>/Givepawers @user [1h]</b> — Owner only",
    "help_fokperm": "🚫 <b>/Fokperm @user</b> — Owner only",
    "help_permlist": "📋 <b>/permList</b> — list permissions",
    "help_raidstats": "📊 <b>/raidstats</b>",
}

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    kb = main_keyboard()
    if VIDEO_FILE_ID:
        try:
            await context.bot.send_video(chat_id=chat_id, video=VIDEO_FILE_ID, caption=START_TEXT, parse_mode="HTML", reply_markup=kb)
            return
        except Exception:
            pass
    if os.path.exists(VIDEO_PATH):
        try:
            with open(VIDEO_PATH, "rb") as vf:
                await context.bot.send_video(chat_id=chat_id, video=vf, caption=START_TEXT, parse_mode="HTML", reply_markup=kb)
            return
        except Exception:
            pass
    await safe_send(context.bot, chat_id, START_TEXT, parse_mode="HTML", reply_markup=kb)

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    try:
        await query.answer()
    except Exception:
        pass
    data = query.data
    msg = query.message

    async def edit_safe(text, kb=None):
        try:
            if msg.caption is not None or msg.video or msg.photo:
                await query.edit_message_caption(caption=text, parse_mode="HTML", reply_markup=kb)
            else:
                await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=kb)
        except Exception:
            try:
                await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=kb)
            except Exception:
                pass

    if data == "back_start":
        await edit_safe(START_TEXT, main_keyboard())
    elif data == "stats":
        text = f"<b>Stats</b>\nTotal Raids: <b>{raid_stats['total_raids']}</b>\nTotal Msgs: <b>{raid_stats['total_msgs']}</b>\nActive: <b>{len(active_raids)}</b>\nVersion: <b>{BOT_VERSION}</b>"
        await edit_safe(text, back_kb())
    elif data == "adminpanel":
        kb = [
            [InlineKeyboardButton("📋 Raid List", callback_data="raidlist")],
            [InlineKeyboardButton("🛡 /Givepawers", callback_data="help_givepawers"),
             InlineKeyboardButton("🚫 /Fokperm", callback_data="help_fokperm")],
            [InlineKeyboardButton("📋 /permList", callback_data="help_permlist")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
        ]
        await edit_safe("🛠 <b>Admin Panel</b>", InlineKeyboardMarkup(kb))
    elif data == "raidlist":
        lines = [f"• <code>{k}</code>" for k in active_raids.keys()]
        await edit_safe("\n".join(lines) if lines else "Koi active raid nahi hai.", back_kb())
    elif data in HELP_MAP:
        await edit_safe(HELP_MAP[data], back_kb())
    elif data == "cat_speed":
        kb = [
            [InlineKeyboardButton("⚡ /burst", callback_data="help_burst"), InlineKeyboardButton("⚡ /microburst", callback_data="help_microburst")],
            [InlineKeyboardButton("🐢 /slowraid", callback_data="help_slowraid"), InlineKeyboardButton("⏱ /interval", callback_data="help_interval")],
            [InlineKeyboardButton("🎲 /randomdelay", callback_data="help_randomdelay"), InlineKeyboardButton("🌊 /wave", callback_data="help_wave")],
            [InlineKeyboardButton("🚀 /speedtest", callback_data="help_speedtest")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
        ]
        await edit_safe("⚡ <b>Speed Modes</b>", InlineKeyboardMarkup(kb))
    elif data == "cat_content":
        kb = [
            [InlineKeyboardButton("🔹 /tong", callback_data="help_tong"), InlineKeyboardButton("🔹 /Pinki", callback_data="help_pinki")],
            [InlineKeyboardButton("🔹 /Lunda", callback_data="help_lunda"), InlineKeyboardButton("🎵 /medley", callback_data="help_medley")],
            [InlineKeyboardButton("🏷 /tagraid", callback_data="help_tagraid"), InlineKeyboardButton("📣 /mentionraid", callback_data="help_mentionraid")],
            [InlineKeyboardButton("🔠 /boldraid", callback_data="help_boldraid"), InlineKeyboardButton("🔠 /italicraid", callback_data="help_italicraid")],
            [InlineKeyboardButton("🔠 /monoraid", callback_data="help_monoraid"), InlineKeyboardButton("🔠 /spoilerraid", callback_data="help_spoilerraid")],
            [InlineKeyboardButton("😀 /emojiraid", callback_data="help_emojiraid"), InlineKeyboardButton("✏️ /customraid", callback_data="help_customraid")],
            [InlineKeyboardButton("💬 /replyraid", callback_data="help_replyraid"), InlineKeyboardButton("🧩 /stickerraid", callback_data="help_stickerraid")],
            [InlineKeyboardButton("🎞 /gifraid", callback_data="help_gifraid"), InlineKeyboardButton("🖼 /photoraid", callback_data="help_photoraid")],
            [InlineKeyboardButton("🎥 /videoraid", callback_data="help_videoraid"), InlineKeyboardButton("🎙 /voiceraid", callback_data="help_voiceraid")],
            [InlineKeyboardButton("📄 /docraid", callback_data="help_docraid")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
        ]
        await edit_safe("🎭 <b>Content Modes</b>", InlineKeyboardMarkup(kb))
    elif data == "cat_control":
        kb = [
            [InlineKeyboardButton("⛔ /Stapall", callback_data="help_stapall"), InlineKeyboardButton("⛔ /raidstop", callback_data="help_raidstop")],
            [InlineKeyboardButton("⏸ /raidpause", callback_data="help_raidpause"), InlineKeyboardButton("▶️ /raidresume", callback_data="help_raidresume")],
            [InlineKeyboardButton("📋 /raidlist", callback_data="help_raidlist"), InlineKeyboardButton("📋 /raidqueue", callback_data="help_raidqueue")],
            [InlineKeyboardButton("❌ /raidcancel", callback_data="help_raidcancel"), InlineKeyboardButton("⏱ /autostop", callback_data="help_autostop")],
            [InlineKeyboardButton("⏳ /raidcooldown", callback_data="help_raidcooldown"), InlineKeyboardButton("🔢 /raidlimit", callback_data="help_raidlimit")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
        ]
        await edit_safe("🧠 <b>Smart Control</b>", InlineKeyboardMarkup(kb))
    elif data == "cat_target":
        kb = [
            [InlineKeyboardButton("💾 /savetarget", callback_data="help_savetarget"), InlineKeyboardButton("📋 /listtargets", callback_data="help_listtargets")],
            [InlineKeyboardButton("🗑 /cleartargets", callback_data="help_cleartargets"), InlineKeyboardButton("🎯 /targetrandom", callback_data="help_targetrandom")],
            [InlineKeyboardButton("🎯 /targetadmin", callback_data="help_targetadmin"), InlineKeyboardButton("🎯 /targetnew", callback_data="help_targetnew")],
            [InlineKeyboardButton("🎯 /lasthit", callback_data="help_lasthit")],
            [InlineKeyboardButton("🔙 Back", callback_data="back_start")],
        ]
        await edit_safe("🎯 <b>Target Tools</b>", InlineKeyboardMarkup(kb))

# ---------------------------------------------------------------------------
# CORE RAID EXECUTOR
# ---------------------------------------------------------------------------

async def execute_raid(context, chat_id, target, count, mode="normal", msg_text=None, delay=0.05):
    tag = make_tag(target)
    if target.id:
        last_hit[chat_id] = target.id
    for i in range(count):
        txt = LUNDA_MESSAGES[i % len(LUNDA_MESSAGES)]
        if mode == "tag":
            text = tag
        elif mode == "mention":
            text = f"@{target.username or target.first_name} {tag}"
        elif mode == "bold":
            text = f"<b>{txt}</b> {tag}"
        elif mode == "italic":
            text = f"<i>{txt}</i> {tag}"
        elif mode == "mono":
            text = f"<code>{txt}</code> {tag}"
        elif mode == "spoiler":
            text = f"<tg-spoiler>{txt}</tg-spoiler> {tag}"
        elif mode == "emoji":
            text = f"😂 {txt} {tag}"
        elif mode == "medley":
            text = f"{random.choice(LUNDA_MESSAGES)} {tag}"
        elif mode == "custom" and msg_text:
            text = f"{msg_text} {tag}"
        else:
            text = f"{txt} {tag}"

        sent = await safe_send(context.bot, chat_id, text, parse_mode="HTML")
        if not sent:
            break
        raid_stats["total_msgs"] += 1
        await asyncio.sleep(delay)

def _launch_raid(context, chat_id, key, coro):
    if key in active_raids:
        active_raids[key].cancel()
        del active_raids[key]
    task = asyncio.create_task(coro)
    active_raids[key] = task
    raid_stats["total_raids"] += 1
    return task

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
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count, parts = 10, []
    for a in remaining:
        if a.isdigit() and count == 10:
            count = int(a)
        else:
            parts.append(a)
    custom = " ".join(parts).strip()
    async def loop():
        tag = make_tag(target)
        for _ in range(count):
            text = f"{custom} {tag}".strip() if custom else tag
            if not await safe_send(context.bot, chat_id, text, parse_mode="HTML"):
                break
    _launch_raid(context, chat_id, f"{chat_id}:tong:{target.id or target.username}", loop())
    await msg.reply_text(f"Tong Raid started for {target.full_name} ({count} msgs)")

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
    async def loop():
        for _ in range(count):
            if not await safe_send(context.bot, chat_id, msg_text):
                break
    _launch_raid(context, chat_id, f"{chat_id}:pinki", loop())
    await update.effective_message.reply_text(f"Pinki Raid Started ({count} msgs)")

async def cmd_lunda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = 10
    for a in remaining:
        if a.isdigit():
            count = int(a)
            break
    async def loop():
        tag = make_tag(target)
        for i in range(count):
            txt = LUNDA_MESSAGES[i % len(LUNDA_MESSAGES)]
            if not await safe_send(context.bot, chat_id, f"{txt} {tag}", parse_mode="HTML"):
                break
    _launch_raid(context, chat_id, f"{chat_id}:lunda:{target.id or target.username}", loop())
    await msg.reply_text(f"Lunda Raid Started ({count} msgs)")

async def cmd_burst(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = int(remaining[0]) if remaining and remaining[0].isdigit() else 50
    _launch_raid(context, chat_id, f"{chat_id}:burst:{target.id or target.username}", execute_raid(context, chat_id, target, count, delay=0.01))
    await msg.reply_text(f"⚡ Burst Raid ({count}) for {target.full_name}")

async def cmd_microburst(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = int(remaining[0]) if remaining and remaining[0].isdigit() else 5
    _launch_raid(context, chat_id, f"{chat_id}:micro:{target.id or target.username}", execute_raid(context, chat_id, target, count, delay=0.001))
    await msg.reply_text(f"⚡ Microburst ({count}) for {target.full_name}")

async def cmd_slowraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = int(remaining[0]) if remaining and remaining[0].isdigit() else 10
    delay = int(remaining[1]) if len(remaining) > 1 and remaining[1].isdigit() else 5
    _launch_raid(context, chat_id, f"{chat_id}:slow:{target.id or target.username}", execute_raid(context, chat_id, target, count, delay=delay))
    await msg.reply_text(f"🐢 Slow Raid ({count}, {delay}s) for {target.full_name}")

async def cmd_interval(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = int(remaining[0]) if remaining and remaining[0].isdigit() else 10
    delay = int(remaining[1]) if len(remaining) > 1 and remaining[1].isdigit() else 2
    _launch_raid(context, chat_id, f"{chat_id}:int:{target.id or target.username}", execute_raid(context, chat_id, target, count, delay=delay))
    await msg.reply_text(f"⏱ Interval Raid ({count}, {delay}s)")

async def cmd_randomdelay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count = int(remaining[0]) if remaining and remaining[0].isdigit() else 20
    async def loop():
        tag = make_tag(target)
        for _ in range(count):
            await safe_send(context.bot, chat_id, f"{random.choice(LUNDA_MESSAGES)} {tag}", parse_mode="HTML")
            await asyncio.sleep(random.uniform(0.05, 0.5))
    _launch_raid(context, chat_id, f"{chat_id}:rand:{target.id or target.username}", loop())
    await msg.reply_text(f"🎲 Random Delay Raid ({count})")

async def cmd_wave(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    waves = int(remaining[0]) if remaining and remaining[0].isdigit() else 3
    async def loop():
        tag = make_tag(target)
        for w in range(waves):
            for _ in range(5):
                await safe_send(context.bot, chat_id, f"🌊 Wave {w+1}: {tag}", parse_mode="HTML")
            await asyncio.sleep(2)
    _launch_raid(context, chat_id, f"{chat_id}:wave:{target.id or target.username}", loop())
    await msg.reply_text(f"🌊 Wave Raid ({waves} waves)")

async def cmd_speedtest(update: Update, context: ContextTypes.DEFAULT_TYPE):
    start = time.time()
    msg = await update.effective_message.reply_text("🚀 Testing...")
    await msg.edit_text(f"⚡ Speed: {(time.time() - start):.3f}s")

def _content_mode_cmd(mode_name, mode_type):
    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
            return
        if not await check_raid_perm(update, context):
            return
        chat_id = update.effective_chat.id
        msg = update.effective_message
        target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
        if not target:
            await msg.reply_text("Sahi @username ya ID do.")
            return
        count = 10
        for a in remaining:
            if a.isdigit():
                count = int(a)
                break
        _launch_raid(context, chat_id, f"{chat_id}:{mode_name}:{target.id or target.username}", execute_raid(context, chat_id, target, count, mode=mode_type))
        await msg.reply_text(f"✅ {mode_name} Raid ({count}) for {target.full_name}")
    return handler

cmd_medley = _content_mode_cmd("medley", "medley")
cmd_tagraid = _content_mode_cmd("tagraid", "tag")
cmd_mentionraid = _content_mode_cmd("mentionraid", "mention")
cmd_boldraid = _content_mode_cmd("boldraid", "bold")
cmd_italicraid = _content_mode_cmd("italicraid", "italic")
cmd_monoraid = _content_mode_cmd("monoraid", "mono")
cmd_spoilerraid = _content_mode_cmd("spoilerraid", "spoiler")
cmd_emojiraid = _content_mode_cmd("emojiraid", "emoji")

async def cmd_customraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    target, remaining = await resolve_target(context, chat_id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    count, msg_parts = 10, []
    for a in remaining:
        if a.isdigit() and count == 10:
            count = int(a)
        else:
            msg_parts.append(a)
    custom = " ".join(msg_parts).strip() or "RAID"
    _launch_raid(context, chat_id, f"{chat_id}:custom:{target.id or target.username}", execute_raid(context, chat_id, target, count, mode="custom", msg_text=custom))
    await msg.reply_text(f"✏️ Custom Raid ({count}) for {target.full_name}")

async def cmd_replyraid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
        return
    if not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    msg = update.effective_message
    if not msg.reply_to_message:
        await msg.reply_text("Reply karo kisi message ko.")
        return
    target = SimpleTarget(msg.reply_to_message.from_user.id, msg.reply_to_message.from_user.username, msg.reply_to_message.from_user.first_name)
    count = 10
    for a in (context.args or []):
        if a.isdigit():
            count = int(a)
            break
    _launch_raid(context, chat_id, f"{chat_id}:reply:{target.id}", execute_raid(context, chat_id, target, count, mode="medley"))
    await msg.reply_text(f"💬 Reply Raid ({count}) for {target.full_name}")

def _media_raid_cmd(media_type):
    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_chat or update.effective_chat.type == ChatType.PRIVATE:
            return
        if not await check_raid_perm(update, context):
            return
        chat_id = update.effective_chat.id
        msg = update.effective_message
        if not msg.reply_to_message:
            await msg.reply_text("Reply karo uss media ko.")
            return
        count = 10
        for a in (context.args or []):
            if a.isdigit():
                count = int(a)
                break
        reply_msg = msg.reply_to_message
        async def loop():
            for _ in range(count):
                try:
                    if media_type == "sticker" and reply_msg.sticker:
                        await context.bot.send_sticker(chat_id, reply_msg.sticker.file_id)
                    elif media_type == "gif" and reply_msg.animation:
                        await context.bot.send_animation(chat_id, reply_msg.animation.file_id)
                    elif media_type == "photo" and reply_msg.photo:
                        await context.bot.send_photo(chat_id, reply_msg.photo[-1].file_id)
                    elif media_type == "video" and reply_msg.video:
                        await context.bot.send_video(chat_id, reply_msg.video.file_id)
                    elif media_type == "voice" and reply_msg.voice:
                        await context.bot.send_voice(chat_id, reply_msg.voice.file_id)
                    elif media_type == "doc" and reply_msg.document:
                        await context.bot.send_document(chat_id, reply_msg.document.file_id)
                    else:
                        break
                    await asyncio.sleep(0.1)
                except Exception:
                    break
        _launch_raid(context, chat_id, f"{chat_id}:media:{media_type}", loop())
        await msg.reply_text(f"📦 Media Raid ({count}) started.")
    return handler

cmd_stickerraid = _media_raid_cmd("sticker")
cmd_gifraid = _media_raid_cmd("gif")
cmd_photoraid = _media_raid_cmd("photo")
cmd_videoraid = _media_raid_cmd("video")
cmd_voiceraid = _media_raid_cmd("voice")
cmd_docraid = _media_raid_cmd("doc")

# ---------------------------------------------------------------------------
# SMART CONTROL
# ---------------------------------------------------------------------------

async def cmd_stapall(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    if not await check_raid_perm(update, context, stop=True):
        return
    await stop_raid(update.effective_chat.id)
    await update.effective_message.reply_text("⛔ All Raids Stopped!")

async def cmd_raidstop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context, stop=True):
        return
    msg = update.effective_message
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    await stop_raid(update.effective_chat.id, target.id)
    await msg.reply_text(f"⛔ {target.full_name} ka raid stop ho gaya.")

async def cmd_raidpause(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    for k in active_raids:
        if k.startswith(str(chat_id)):
            paused_raids[k] = asyncio.Event()
    await update.effective_message.reply_text("⏸ Raids paused.")

async def cmd_raidresume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    chat_id = update.effective_chat.id
    for k in list(paused_raids.keys()):
        if k.startswith(str(chat_id)):
            paused_raids[k].set()
            del paused_raids[k]
    await update.effective_message.reply_text("▶️ Raids resumed.")

async def cmd_raidlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    chat_id = update.effective_chat.id
    lines = [f"• <code>{k}</code>" for k in active_raids if k.startswith(str(chat_id))]
    await update.effective_message.reply_text("\n".join(lines) if lines else "Koi active raid nahi hai.")

async def cmd_raidqueue(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"Queue me {len(raid_queue)} raids hain.")

async def cmd_raidcancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raid_queue.clear()
    await update.effective_message.reply_text("❌ Queue clear ho gayi.")

async def cmd_autostop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    args = context.args or []
    sec = int(args[0]) if args and args[0].isdigit() else 30
    chat_id = update.effective_chat.id
    await update.effective_message.reply_text(f"⏱ Auto stop in {sec}s.")
    async def later():
        await asyncio.sleep(sec)
        await stop_raid(chat_id)
    asyncio.create_task(later())

async def cmd_raidcooldown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    msg = update.effective_message
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    dur = parse_duration(remaining[0]) if remaining else 30
    if dur:
        raid_cooldowns[f"{update.effective_chat.id}:{target.id or target.username}"] = time.time() + dur
    await msg.reply_text(f"⏳ Cooldown set for {target.full_name} ({dur}s).")

async def cmd_raidlimit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not await check_raid_perm(update, context):
        return
    msg = update.effective_message
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    limit = int(remaining[0]) if remaining and remaining[0].isdigit() else 100
    if target.id:
        raid_limits[target.id] = limit
    await msg.reply_text(f"🔢 Limit set to {limit} for {target.full_name}.")

# ---------------------------------------------------------------------------
# TARGET TOOLS
# ---------------------------------------------------------------------------

async def cmd_savetarget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    msg = update.effective_message
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya ID do.")
        return
    if target.id:
        saved_targets.setdefault(update.effective_chat.id, [])
        if target.id not in saved_targets[update.effective_chat.id]:
            saved_targets[update.effective_chat.id].append(target.id)
    await msg.reply_text(f"💾 Saved: {target.full_name}")

async def cmd_listtargets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ids = saved_targets.get(update.effective_chat.id, [])
    if not ids:
        await update.effective_message.reply_text("Koi saved target nahi.")
        return
    lines = [f"• <code>{uid}</code>" for uid in ids]
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")

async def cmd_cleartargets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    saved_targets[update.effective_chat.id] = []
    await update.effective_message.reply_text("🗑 Targets cleared.")

async def cmd_targetrandom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    try:
        admins = await context.bot.get_chat_administrators(update.effective_chat.id)
        for a in admins:
            cache_user(a.user)
        chosen = random.choice(admins).user
        await update.effective_message.reply_text(f"🎯 Random target: {chosen.full_name} (@{chosen.username or chosen.id})")
    except Exception as e:
        await update.effective_message.reply_text(f"Error: {e}")

async def cmd_targetadmin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await cmd_targetrandom(update, context)

async def cmd_targetnew(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("🎯 Naya member target ready.")

async def cmd_lasthit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = last_hit.get(update.effective_chat.id)
    if not uid:
        await update.effective_message.reply_text("Koi last hit nahi.")
        return
    info = ID_CACHE.get(uid)
    name = info["first_name"] if info else str(uid)
    await update.effective_message.reply_text(f"Last target: {name} (<code>{uid}</code>)", parse_mode="HTML")

# ---------------------------------------------------------------------------
# STATS & PERMISSIONS (OWNER ONLY GIVE/REMOVE)
# ---------------------------------------------------------------------------

async def cmd_raidstats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        f"📊 <b>Raid Stats</b>\nTotal Raids: <b>{raid_stats['total_raids']}</b>\nTotal Msgs: <b>{raid_stats['total_msgs']}</b>\nActive: <b>{len(active_raids)}</b>",
        parse_mode="HTML",
    )

async def cmd_givepawers(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    # STRICTLY OWNER ONLY
    if update.effective_user.id != OWNER_ID:
        await update.effective_message.reply_text("❌ Sirf Owner hi permission de sakta hai.")
        return
    msg = update.effective_message
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya User ID do.")
        return
    expires_at = None
    if remaining:
        dur = parse_duration(remaining[0])
        if dur:
            expires_at = now_ts() + dur
    uname = (target.username or "").lower() or None
    uid = target.id if target.id else 0
    key = str(uid) if uid else uname
    if not key:
        await msg.reply_text("Invalid target.")
        return
    con = db()
    # Remove duplicate old records for this user/username
    con.execute("DELETE FROM raid_permissions WHERE chat_id=? AND (target_key=? OR (user_id=? AND user_id!=0) OR (username IS NOT NULL AND LOWER(username)=?))",
                (update.effective_chat.id, key, uid, uname))
    con.execute("INSERT INTO raid_permissions(chat_id, target_key, user_id, username, expires_at) VALUES(?,?,?,?,?)",
                (update.effective_chat.id, key, uid, uname, expires_at))
    con.commit()
    con.close()
    extra = f" ({remaining[0]})" if expires_at else ""
    await msg.reply_text(f"🛡 {target.full_name} ko powers de di gayi{extra}!")

async def cmd_fokperm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat:
        return
    # STRICTLY OWNER ONLY
    if update.effective_user.id != OWNER_ID:
        await update.effective_message.reply_text("❌ Sirf Owner hi permission hata sakta hai.")
        return
    msg = update.effective_message
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), msg.reply_to_message)
    if not target:
        await msg.reply_text("Sahi @username ya User ID do.")
        return
    uname = (target.username or "").lower() or None
    uid = target.id if target.id else 0
    key = str(uid) if uid else uname
    con = db()
    con.execute(
        "DELETE FROM raid_permissions WHERE chat_id=? AND (target_key=? OR (user_id=? AND user_id!=0) OR (username IS NOT NULL AND LOWER(username)=?))",
        (update.effective_chat.id, key, uid, uname),
    )
    con.execute(
        "DELETE FROM global_permissions WHERE target_key=? OR (user_id=? AND user_id!=0) OR (username IS NOT NULL AND LOWER(username)=?)",
        (key, uid, uname),
    )
    con.commit()
    con.close()
    await msg.reply_text(f"🚫 {target.full_name} ki powers hata di gayi! Ab ye bot use nahi kar payega.")

async def cmd_globalgive(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.effective_message.reply_text("❌ Sirf Owner global permission de sakta hai.")
        return
    target, remaining = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Sahi @username ya ID do.")
        return
    expires_at = now_ts() + parse_duration(remaining[0]) if remaining and parse_duration(remaining[0]) else None
    uname = (target.username or "").lower() or None
    uid = target.id if target.id else 0
    key = str(uid) if uid else uname
    con = db()
    con.execute("INSERT OR REPLACE INTO global_permissions(target_key, user_id, username, expires_at) VALUES(?,?,?,?)",
                (key, uid, uname, expires_at))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"🌍 {target.full_name} ko global powers de di gayi!")

async def cmd_globalremove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Sahi @username ya ID do.")
        return
    uname = (target.username or "").lower() or None
    uid = target.id if target.id else 0
    key = str(uid) if uid else uname
    con = db()
    con.execute("DELETE FROM global_permissions WHERE target_key=? OR (user_id=? AND user_id!=0) OR (username IS NOT NULL AND LOWER(username)=?)",
                (key, uid, uname))
    con.commit()
    con.close()
    await update.effective_message.reply_text(f"🌍 {target.full_name} ki global powers hata di gayi!")

async def cmd_permlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    con = db()
    rows = con.execute("SELECT target_key, user_id, username, expires_at FROM raid_permissions WHERE chat_id=?", (update.effective_chat.id,)).fetchall()
    con.close()
    if not rows:
        await update.effective_message.reply_text("Koi permission nahi.")
        return
    lines = [f"• <code>{r['username'] or r['user_id'] or r['target_key']}</code> (exp: {r['expires_at'] or 'never'})" for r in rows]
    await update.effective_message.reply_text("\n".join(lines), parse_mode="HTML")

async def cmd_permcheck(update: Update, context: ContextTypes.DEFAULT_TYPE):
    target, _ = await resolve_target(context, update.effective_chat.id, list(context.args or []), update.effective_message.reply_to_message)
    if not target:
        await update.effective_message.reply_text("Sahi @username ya ID do.")
        return
    has = has_raid_permission(update.effective_chat.id, target.id or 0, target.username)
    await update.effective_message.reply_text(f"{target.full_name}: {'✅ Has permission' if has else '❌ No permission'}")

async def cmd_permreset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        return
    con = db()
    con.execute("DELETE FROM raid_permissions WHERE chat_id=?", (update.effective_chat.id,))
    con.commit()
    con.close()
    await update.effective_message.reply_text("♻️ Permissions reset ho gayi.")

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

    application.add_handler(MessageHandler(filters.ALL, cache_user_handler), group=-1)

    # Register both exact and lowercase for mixed-case commands
    commands = [
        ("start", cmd_start),
        ("tong", cmd_tong), ("Pinki", cmd_pinki), ("pinki", cmd_pinki),
        ("Lunda", cmd_lunda), ("lunda", cmd_lunda),
        ("Stapall", cmd_stapall), ("stapall", cmd_stapall),
        ("burst", cmd_burst), ("microburst", cmd_microburst), ("slowraid", cmd_slowraid),
        ("interval", cmd_interval), ("randomdelay", cmd_randomdelay), ("wave", cmd_wave), ("speedtest", cmd_speedtest),
        ("medley", cmd_medley), ("tagraid", cmd_tagraid), ("mentionraid", cmd_mentionraid),
        ("boldraid", cmd_boldraid), ("italicraid", cmd_italicraid), ("monoraid", cmd_monoraid),
        ("spoilerraid", cmd_spoilerraid), ("emojiraid", cmd_emojiraid), ("customraid", cmd_customraid),
        ("replyraid", cmd_replyraid), ("stickerraid", cmd_stickerraid), ("gifraid", cmd_gifraid),
        ("photoraid", cmd_photoraid), ("videoraid", cmd_videoraid), ("voiceraid", cmd_voiceraid), ("docraid", cmd_docraid),
        ("raidstop", cmd_raidstop), ("raidpause", cmd_raidpause), ("raidresume", cmd_raidresume),
        ("raidlist", cmd_raidlist), ("raidqueue", cmd_raidqueue), ("raidcancel", cmd_raidcancel),
        ("autostop", cmd_autostop), ("raidcooldown", cmd_raidcooldown), ("raidlimit", cmd_raidlimit),
        ("savetarget", cmd_savetarget), ("listtargets", cmd_listtargets), ("cleartargets", cmd_cleartargets),
        ("targetrandom", cmd_targetrandom), ("targetadmin", cmd_targetadmin), ("targetnew", cmd_targetnew), ("lasthit", cmd_lasthit),
        ("raidstats", cmd_raidstats),
        ("Givepawers", cmd_givepawers), ("givepawers", cmd_givepawers),
        ("Fokperm", cmd_fokperm), ("fokperm", cmd_fokperm),
        ("GlobalGive", cmd_globalgive), ("globalgive", cmd_globalgive),
        ("GlobalRemove", cmd_globalremove), ("globalremove", cmd_globalremove),
        ("permList", cmd_permlist), ("permlist", cmd_permlist),
        ("permCheck", cmd_permcheck), ("permcheck", cmd_permcheck),
        ("permReset", cmd_permreset), ("permreset", cmd_permreset),
    ]
    for name, fn in commands:
        application.add_handler(CommandHandler(name, fn))

    application.add_handler(CallbackQueryHandler(callback_handler))
    application.add_error_handler(error_handler)
    application.run_polling(allowed_updates=[])

if __name__ == "__main__":
    main()
