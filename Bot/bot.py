# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "python-telegram-bot>=22.5",
#     "python-dotenv>=1.0",
# ]
# ///
"""Telegram echo bot: replies "Hello World {text}" to every text message.

Run with:  uv run Bot/bot.py
"""

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, ContextTypes, MessageHandler, filters

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
# httpx logs every polling request at INFO, including the token in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger("bot")


def parse_chat_ids(raw: str) -> set[int]:
    """Parse a comma-separated list of chat IDs, e.g. "123456789, -1001234"."""
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.add(int(part))
        except ValueError:
            sys.exit(f"ALLOWED_CHAT_IDS contains a non-numeric value: {part!r}")
    return ids


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or message.text is None:
        return

    # Drop silently: replying would tell a stranger the bot is alive.
    if message.chat_id not in context.bot_data["allowed_chat_ids"]:
        logger.warning("blocked chat_id=%s", message.chat_id)
        return

    logger.info("chat_id=%s text=%r", message.chat_id, message.text)
    await message.reply_text(f"Hello World {message.text}")


def main() -> None:
    # Load .env from this script's folder so the working directory doesn't matter.
    load_dotenv(Path(__file__).parent / ".env")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set. Copy Bot/.env.example to Bot/.env and fill it in.")

    allowed_chat_ids = parse_chat_ids(os.environ.get("ALLOWED_CHAT_IDS", ""))
    if not allowed_chat_ids:
        # Fail closed: an empty allowlist blocks everyone rather than allowing everyone.
        logger.warning(
            "ALLOWED_CHAT_IDS is empty, so every message is blocked. Send the bot a "
            "message, copy the chat_id from the 'blocked' log line into Bot/.env, and restart."
        )

    app = Application.builder().token(token).build()
    app.bot_data["allowed_chat_ids"] = allowed_chat_ids
    # filters.TEXT also matches commands such as /start, so those get echoed too.
    app.add_handler(MessageHandler(filters.TEXT, echo))

    logger.info("Bot started. Press Ctrl+C to stop.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
