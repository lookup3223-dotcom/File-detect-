import os
import json
import asyncio
import mimetypes
import sqlite3

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ============================================================
# CONFIG — APNE NEW CREDENTIALS YAHAN DAALO
# ============================================================

API_ID = 10079905
API_HASH = "e4a5fa251e2e055f26e5c2add8401530"

# Telegram user session string
SESSION_STRING = "1AZWarzQBu7FvOBPvCHhzS-_WPn6NVpiKa8Wh3LCNe6wXH9enLAjLetLvfnx-lrx72kEUzJuSxQPg1y-OaPbiqb9cgPuP9rBPS6A5pH8LU7hl8_QVW2bJZD6SW7VWAXGVt6oYfklYpBSdXhBTncZ07UNYplUYnIfSlFF0aGUFwy5hBW8iIS1XFN6EegFXMO5JpgLcensGi3ihTPp3RiX93qMlKOHe84Yo-r48GNbd-KvtQor33SuDo7HwwQQk9Y2v7cVM6gOAGc-mjnxC0txtoEW30auxzabJNbvk8DVD2yzzGwcUfqe6qOEK1P5xP71HJOSROUUlZjfPwbQF65hPfsI_vzYyKJc="

# BotFather se NEW bot token
BOT_TOKEN = "8983137931:AAGmt3ovbGl9WCG4U4BySQ5LHiaTSNscPAU"

BOT_USERNAME = "FILE_DETECTOR_BOT"

CONFIG_FILE = "config.json"
DB_FILE = "forwarded.db"

# Delay between messages/chats
MESSAGE_DELAY = 0.15
CHAT_DELAY = 1


# ============================================================
# CONFIG
# ============================================================

def load_config():
    if not os.path.exists(CONFIG_FILE):
        data = {
            "owner_id": 0,
            "admins": []
        }

        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

        return data

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    except Exception:
        return {
            "owner_id": 0,
            "admins": []
        }


def save_config():
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


config = load_config()


def is_owner(user_id):
    return user_id == config.get("owner_id", 0)


def is_admin(user_id):
    return (
        is_owner(user_id)
        or user_id in config.get("admins", [])
    )


def get_receivers():
    receivers = set(config.get("admins", []))

    owner = config.get("owner_id", 0)

    if owner:
        receivers.add(owner)

    return list(receivers)


# ============================================================
# DATABASE
# ============================================================

db = sqlite3.connect(
    DB_FILE,
    check_same_thread=False
)

db.execute("""
CREATE TABLE IF NOT EXISTS forwarded (
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    PRIMARY KEY(chat_id, message_id)
)
""")

db.commit()

db_lock = asyncio.Lock()


async def already_forwarded(chat_id, message_id):

    async with db_lock:

        cursor = db.execute(
            """
            SELECT 1
            FROM forwarded
            WHERE chat_id = ?
            AND message_id = ?
            """,
            (chat_id, message_id)
        )

        return cursor.fetchone() is not None


async def mark_forwarded(chat_id, message_id):

    async with db_lock:

        db.execute(
            """
            INSERT OR IGNORE INTO forwarded
            (chat_id, message_id)
            VALUES (?, ?)
            """,
            (chat_id, message_id)
        )

        db.commit()


# ============================================================
# TELEGRAM CLIENTS
# ============================================================

user_client = TelegramClient(
    StringSession(SESSION_STRING),
    API_ID,
    API_HASH
)

bot_app = (
    Application
    .builder()
    .token(BOT_TOKEN)
    .build()
)


# ============================================================
# FILE DETECTION
# ============================================================

def is_document(message):

    if not message:
        return False

    # Telegram message has a downloadable file
    if not message.file:
        return False

    # Photos and videos are excluded
    if message.photo or message.video:
        return False

    # Stickers and GIFs are excluded
    if message.sticker or message.gif:
        return False

    # Everything else with a file is accepted
    return True


def file_info(message):

    if not message.file:
        return "unknown", "unknown"

    filename = (
        message.file.name
        or "unknown"
    )

    mime = (
        message.file.mime_type
        or mimetypes.guess_type(filename)[0]
        or "unknown"
    )

    return filename, mime


# ============================================================
# FORWARD TO BOT
# ============================================================

async def forward_to_bot(message):

    while True:

        try:

            await user_client.forward_messages(
                BOT_USERNAME,
                message
            )

            return True

        except FloodWaitError as e:

            print(
                f"[FLOODWAIT] "
                f"Telegram asked us to wait "
                f"{e.seconds} seconds"
            )

            await asyncio.sleep(
                e.seconds + 2
            )

        except Exception as e:

            print(
                f"[FORWARD ERROR] "
                f"{type(e).__name__}: {e}"
            )

            return False


# ============================================================
# PROCESS ONE MESSAGE
# ============================================================

async def process_message(
    message,
    source_name
):

    if not is_document(message):
        return False

    chat_id = message.chat_id
    message_id = message.id

    # Prevent duplicate forwarding
    if await already_forwarded(
        chat_id,
        message_id
    ):
        return False

    filename, mime = file_info(message)

    print(
        f"[FOUND] "
        f"{source_name} | "
        f"Message: {message_id} | "
        f"File: {filename} | "
        f"MIME: {mime}"
    )

    success = await forward_to_bot(
        message
    )

    if success:

        await mark_forwarded(
            chat_id,
            message_id
        )

        print(
            f"[FORWARDED] {filename}"
        )

        return True

    return False


# ============================================================
# DISCOVER ALL GROUPS / CHANNELS
# ============================================================

async def get_all_chats():

    chats = []

    print(
        "\n[DISCOVERY] "
        "Finding all groups and channels..."
    )

    async for dialog in user_client.iter_dialogs():

        entity = dialog.entity

        # Groups / supergroups
        if dialog.is_group:

            chats.append(entity)

        # Broadcast channels
        elif dialog.is_channel:

            chats.append(entity)

    return chats


# ============================================================
# SCAN ONE COMPLETE CHAT
# ============================================================

async def scan_chat(entity):

    title = getattr(
        entity,
        "title",
        str(entity.id)
    )

    print("\n")
    print("=" * 60)
    print(f"SCANNING: {title}")
    print(f"CHAT ID : {entity.id}")
    print("=" * 60)

    total = 0
    found = 0
    forwarded = 0

    try:

        # reverse=True = oldest → newest
        # limit=None = entire accessible history
        async for message in user_client.iter_messages(
            entity,
            limit=None,
            reverse=True
        ):

            total += 1

            if is_document(message):

                found += 1

                result = await process_message(
                    message,
                    title
                )

                if result:
                    forwarded += 1

            if total % 100 == 0:

                print(
                    f"[PROGRESS] "
                    f"{title} | "
                    f"Messages: {total} | "
                    f"Files: {found} | "
                    f"Forwarded: {forwarded}"
                )

            await asyncio.sleep(
                MESSAGE_DELAY
            )

        print(
            f"\n[COMPLETE] {title}\n"
            f"Messages scanned : {total}\n"
            f"Documents found  : {found}\n"
            f"Newly forwarded   : {forwarded}"
        )

    except FloodWaitError as e:

        print(
            f"[FLOODWAIT] "
            f"{title} -> "
            f"waiting {e.seconds}s"
        )

        await asyncio.sleep(
            e.seconds + 2
        )

        # Retry the chat
        await scan_chat(entity)

    except Exception as e:

        print(
            f"[CHAT ERROR] "
            f"{title} | "
            f"{type(e).__name__}: {e}"
        )


# ============================================================
# FULL ACCOUNT SCAN
# ============================================================

async def full_scan():

    print("\n")
    print("#" * 60)
    print("#       FULL ACCOUNT DOCUMENT SCAN")
    print("#" * 60)

    chats = await get_all_chats()

    print(
        f"\n[DISCOVERY] "
        f"{len(chats)} groups/channels found."
    )

    for index, entity in enumerate(
        chats,
        start=1
    ):

        title = getattr(
            entity,
            "title",
            str(entity.id)
        )

        print(
            f"\n"
            f"[CHAT {index}/{len(chats)}] "
            f"{title}"
        )

        await scan_chat(entity)

        await asyncio.sleep(
            CHAT_DELAY
        )

    print("\n")
    print("#" * 60)
    print("#            FULL SCAN DONE")
    print("#" * 60)


# ============================================================
# LIVE MONITOR
# ============================================================

@user_client.on(events.NewMessage)
async def live_handler(event):

    try:

        if not (
            event.is_group
            or event.is_channel
        ):
            return

        message = event.message

        if not is_document(message):
            return

        chat = await event.get_chat()

        title = getattr(
            chat,
            "title",
            str(event.chat_id)
        )

        filename, mime = file_info(message)

        print(
            f"\n[LIVE FILE DETECTED] "
            f"{title} | "
            f"Message: {message.id} | "
            f"File: {filename} | "
            f"MIME: {mime}"
        )

        await process_message(
            message,
            title
        )

    except Exception as e:

        print(
            f"[LIVE ERROR] "
            f"{type(e).__name__}: {e}"
        )


# ============================================================
# /START
# ============================================================

async def start_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    user_id = update.effective_user.id
    chat_id = update.effective_chat.id

    await update.message.reply_text(
        "FILE DETECTOR ACTIVE\n\n"
        f"Your User ID: {user_id}\n"
        f"Your Chat ID: {chat_id}\n\n"
        f"Owner: {config.get('owner_id', 0)}\n"
        f"Admins: {config.get('admins', [])}"
    )


# ============================================================
# /SETOWNER
# ============================================================

async def setowner_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    caller = update.effective_user.id

    current_owner = config.get(
        "owner_id",
        0
    )

    # First owner can be set when owner = 0
    if (
        current_owner != 0
        and caller != current_owner
    ):

        await update.message.reply_text(
            "Only owner can change owner."
        )

        return

    if len(context.args) != 1:

        await update.message.reply_text(
            "Usage:\n/setowner <user_id>"
        )

        return

    try:

        new_owner = int(
            context.args[0]
        )

        config["owner_id"] = new_owner

        save_config()

        await update.message.reply_text(
            f"Owner set successfully:\n"
            f"{new_owner}"
        )

    except ValueError:

        await update.message.reply_text(
            "Invalid user ID."
        )


# ============================================================
# /ADDADMIN
# ============================================================

async def addadmin_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    caller = update.effective_user.id

    if not is_owner(caller):

        await update.message.reply_text(
            "Only owner can add admins."
        )

        return

    if len(context.args) != 1:

        await update.message.reply_text(
            "Usage:\n/addadmin <user_id>"
        )

        return

    try:

        admin_id = int(
            context.args[0]
        )

        if admin_id not in config["admins"]:

            config["admins"].append(
                admin_id
            )

            save_config()

        await update.message.reply_text(
            f"Admin added:\n{admin_id}"
        )

    except ValueError:

        await update.message.reply_text(
            "Invalid user ID."
        )


# ============================================================
# /DELADMIN
# ============================================================

async def deladmin_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    caller = update.effective_user.id

    if not is_owner(caller):

        await update.message.reply_text(
            "Only owner can remove admins."
        )

        return

    if len(context.args) != 1:

        await update.message.reply_text(
            "Usage:\n/deladmin <user_id>"
        )

        return

    try:

        admin_id = int(
            context.args[0]
        )

        if admin_id in config["admins"]:

            config["admins"].remove(
                admin_id
            )

            save_config()

        await update.message.reply_text(
            f"Admin removed:\n{admin_id}"
        )

    except ValueError:

        await update.message.reply_text(
            "Invalid user ID."
        )


# ============================================================
# /LISTADMINS
# ============================================================

async def listadmins_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    caller = update.effective_user.id

    if not is_admin(caller):

        await update.message.reply_text(
            "Not allowed."
        )

        return

    await update.message.reply_text(
        f"Owner:\n"
        f"{config.get('owner_id', 0)}\n\n"
        f"Admins:\n"
        f"{config.get('admins', [])}"
    )


# ============================================================
# /STATUS
# ============================================================

async def status_cmd(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    caller = update.effective_user.id

    if not is_admin(caller):

        await update.message.reply_text(
            "Not allowed."
        )

        return

    await update.message.reply_text(
        "Scanner Status: RUNNING\n\n"
        f"Owner: "
        f"{config.get('owner_id', 0)}\n"
        f"Admins: "
        f"{len(config.get('admins', []))}\n"
        f"Receivers: "
        f"{get_receivers()}"
    )


# ============================================================
# BOT RECEIVES DOCUMENT FROM USERBOT
# ============================================================

async def document_from_userbot(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    message = update.message

    if not message:
        return

    if not message.document:
        return

    receivers = get_receivers()

    if not receivers:

        print(
            "[BOT] No owner/admin configured."
        )

        return

    filename = (
        message.document.file_name
        or "unknown"
    )

    print(
        f"[BOT] Received: {filename}"
    )

    for chat_id in receivers:

        try:

            await context.bot.forward_message(
                chat_id=chat_id,
                from_chat_id=message.chat_id,
                message_id=message.message_id
            )

            print(
                f"[BOT RELAY] "
                f"{filename} -> {chat_id}"
            )

        except FloodWaitError as e:

            print(
                f"[BOT FLOODWAIT] "
                f"Waiting {e.retry_after}s"
            )

            await asyncio.sleep(
                e.retry_after + 2
            )

        except Exception as e:

            print(
                f"[BOT RELAY ERROR] "
                f"{chat_id}: "
                f"{type(e).__name__}: {e}"
            )


# ============================================================
# MAIN
# ============================================================

async def main():

    # --------------------------------------------------------
    # BOT HANDLERS
    # --------------------------------------------------------

    bot_app.add_handler(
        CommandHandler(
            "start",
            start_cmd
        )
    )

    bot_app.add_handler(
        CommandHandler(
            "setowner",
            setowner_cmd
        )
    )

    bot_app.add_handler(
        CommandHandler(
            "addadmin",
            addadmin_cmd
        )
    )

    bot_app.add_handler(
        CommandHandler(
            "deladmin",
            deladmin_cmd
        )
    )

    bot_app.add_handler(
        CommandHandler(
            "listadmins",
            listadmins_cmd
        )
    )

    bot_app.add_handler(
        CommandHandler(
            "status",
            status_cmd
        )
    )

    bot_app.add_handler(
        MessageHandler(
            filters.Document.ALL,
            document_from_userbot
        )
    )

    # --------------------------------------------------------
    # START BOT
    # --------------------------------------------------------

    await bot_app.initialize()
    await bot_app.start()
    await bot_app.updater.start_polling()

    print(
        "[BOT] Bot started."
    )

    # --------------------------------------------------------
    # START USER ACCOUNT
    # --------------------------------------------------------

    await user_client.start()

    me = await user_client.get_me()

    print(
        "\n"
        "============================================\n"
        "USER ACCOUNT CONNECTED\n"
        f"Name : {me.first_name}\n"
        f"ID   : {me.id}\n"
        "============================================"
    )

    # --------------------------------------------------------
    # LIVE-ONLY MODE
    # --------------------------------------------------------
    # Historical messages are NOT scanned.
    # Only messages arriving after the program starts are handled.

    print(
        "\n"
        "============================================\n"
        "LIVE-ONLY DOCUMENT MONITOR ACTIVE\n"
        "Historical messages will NOT be scanned.\n"
        "Every new downloadable file will be forwarded\n"
        "to the bot and then to owner/admins.\n"
        "Stickers are ignored.\n"
        "============================================"
    )

    await user_client.run_until_disconnected()


# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        print(
            "\nStopped by user."
        )
