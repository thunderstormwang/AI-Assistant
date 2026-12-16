# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "python-telegram-bot>=22.5",
#     "python-dotenv>=1.0",
# ]
# ///
"""Telegram bot that answers every text message with the Claude CLI.

Each chat keeps its own Claude session, so the conversation has memory.
Send /new to start a fresh conversation.

Run with:  uv run my_first_bot/bot.py
"""

import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
# httpx logs every polling request at INFO, including the token in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = logging.getLogger("bot")

BOT_DIR = Path(__file__).parent
SESSIONS_FILE = BOT_DIR / "sessions.json"

TELEGRAM_MESSAGE_LIMIT = 4096
# Telegram clears the "typing" status after about 5 seconds.
TYPING_INTERVAL_SECONDS = 4

# The only built-in tools Claude gets. Every tool added here is something a Telegram message
# can make this computer do, so add one only for a specific job.
ALLOWED_TOOLS = "Skill,WebSearch"

# Telegram shows the reply as plain text, so Markdown would appear as raw symbols.
# The tool list is spelled out because without it Claude assumes a normal Claude Code
# session and writes out calls to tools it does not have.
SYSTEM_PROMPT = (
    "Your reply is shown in a Telegram chat as plain text. "
    "Do not use Markdown formatting. Keep replies short unless asked for detail. "
    "You are not in a coding session. Your only tools are Skill and WebSearch. "
    "You cannot run commands, read or write files, or open a specific web page. "
    "When a request needs something you cannot do, say so plainly. "
    "Never write a tool call out as text."
)


class ClaudeError(Exception):
    """The Claude CLI did not produce a usable reply."""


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


def load_sessions() -> dict[str, str]:
    """Load the chat_id -> Claude session_id table. Keys are strings because JSON has no int keys."""
    if not SESSIONS_FILE.exists():
        return {}
    try:
        return json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.exception("could not read %s, starting with no sessions", SESSIONS_FILE)
        return {}


def save_sessions(sessions: dict[str, str]) -> None:
    SESSIONS_FILE.write_text(json.dumps(sessions, indent=2), encoding="utf-8")


def kill_process_tree(pid: int) -> None:
    # On Windows `claude` is an npm .cmd shim, so killing only the shim would leave node running.
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


async def run_claude(text: str, session_id: str | None, config: dict) -> tuple[str, str]:
    """Run one headless Claude turn. Returns (reply, session_id)."""
    args = [
        config["claude_path"],
        "-p",
        "--output-format", "json",
        # --tools limits what exists; --allowedTools pre-approves it, since nobody can
        # answer a permission prompt in headless mode.
        "--tools", ALLOWED_TOOLS,
        "--allowedTools", ALLOWED_TOOLS,
        # No MCP servers from the user's own config.
        "--strict-mcp-config",
        "--append-system-prompt", SYSTEM_PROMPT,
    ]
    if config["model"]:
        args += ["--model", config["model"]]
    if session_id:
        args += ["--resume", session_id]

    # The message goes through stdin, never the command line: it is outside input.
    process = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=config["workdir"],
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(text.encode("utf-8")),
            timeout=config["timeout"],
        )
    except asyncio.TimeoutError:
        kill_process_tree(process.pid)
        try:
            process.kill()
        except ProcessLookupError:
            pass
        raise ClaudeError(f"timed out after {config['timeout']} seconds")

    try:
        data = json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        detail = stderr.decode("utf-8", errors="replace").strip()[-500:]
        raise ClaudeError(f"exit code {process.returncode}: {detail or 'no output'}")

    if data.get("is_error") or not data.get("session_id"):
        raise ClaudeError(str(data.get("result") or data.get("subtype") or "unknown error"))

    return data.get("result") or "", data["session_id"]


async def ask_claude(text: str, session_id: str | None, config: dict) -> tuple[str, str]:
    try:
        return await run_claude(text, session_id, config)
    except ClaudeError as error:
        if session_id is None:
            raise
        # The saved session may be gone (deleted file, different working folder). Start over once.
        logger.warning("resume of session %s failed (%s), starting a new one", session_id, error)
        return await run_claude(text, None, config)


def split_message(text: str) -> list[str]:
    """Split a reply into pieces Telegram accepts, breaking at a newline when there is one."""
    chunks: list[str] = []
    while len(text) > TELEGRAM_MESSAGE_LIMIT:
        cut = text.rfind("\n", 0, TELEGRAM_MESSAGE_LIMIT)
        if cut <= 0:
            cut = TELEGRAM_MESSAGE_LIMIT
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text.strip():
        chunks.append(text)
    return chunks


async def keep_typing(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    while True:
        try:
            await context.bot.send_chat_action(chat_id, ChatAction.TYPING)
        except Exception:
            logger.debug("could not send typing status", exc_info=True)
        await asyncio.sleep(TYPING_INTERVAL_SECONDS)


def is_allowed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    message = update.effective_message
    if message is None:
        return False
    # Drop silently: replying would tell a stranger the bot is alive.
    if message.chat_id not in context.bot_data["allowed_chat_ids"]:
        logger.warning("blocked chat_id=%s", message.chat_id)
        return False
    return True


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or message.text is None or not is_allowed(update, context):
        return

    chat_id = message.chat_id
    key = str(chat_id)
    sessions: dict[str, str] = context.bot_data["sessions"]
    logger.info("chat_id=%s text=%r", chat_id, message.text)

    # One turn at a time per chat: two turns resuming the same session would fork it.
    async with context.bot_data["locks"][chat_id]:
        typing = asyncio.create_task(keep_typing(context, chat_id))
        try:
            reply, session_id = await ask_claude(
                message.text, sessions.get(key), context.bot_data["claude"]
            )
        except ClaudeError as error:
            logger.error("claude failed for chat_id=%s: %s", chat_id, error)
            await message.reply_text(f"Claude 執行失敗：{error}")
            return
        finally:
            typing.cancel()

        if sessions.get(key) != session_id:
            sessions[key] = session_id
            save_sessions(sessions)

    for chunk in split_message(reply) or ["（Claude 沒有回覆內容）"]:
        await message.reply_text(chunk)


async def new_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None or not is_allowed(update, context):
        return

    chat_id = message.chat_id
    sessions: dict[str, str] = context.bot_data["sessions"]
    # Wait for a turn in progress, otherwise it would write its session back after the reset.
    async with context.bot_data["locks"][chat_id]:
        if sessions.pop(str(chat_id), None) is not None:
            save_sessions(sessions)
    logger.info("chat_id=%s started a new conversation", chat_id)
    await message.reply_text("已開始新對話。")


async def register_commands(app: Application) -> None:
    await app.bot.set_my_commands([BotCommand("new", "開始新對話（清除對話記憶）")])


def main() -> None:
    # Load .env from this script's folder so the working directory doesn't matter.
    load_dotenv(BOT_DIR / ".env")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set. Copy my_first_bot/.env.example to my_first_bot/.env and fill it in.")

    allowed_chat_ids = parse_chat_ids(os.environ.get("ALLOWED_CHAT_IDS", ""))
    if not allowed_chat_ids:
        # Fail closed: an empty allowlist blocks everyone rather than allowing everyone.
        logger.warning(
            "ALLOWED_CHAT_IDS is empty, so every message is blocked. Send the bot a "
            "message, copy the chat_id from the 'blocked' log line into my_first_bot/.env, and restart."
        )

    claude_path = shutil.which("claude")
    if not claude_path:
        sys.exit("The `claude` command was not found on PATH. Install Claude Code and log in first.")

    # Claude stores sessions per working folder, so this folder must stay the same for --resume
    # to find them. A folder of its own also keeps this repo's files out of Claude's context.
    workdir = Path(os.environ.get("CLAUDE_WORKDIR", "").strip() or BOT_DIR / "workspace")
    workdir.mkdir(parents=True, exist_ok=True)

    try:
        timeout = int(os.environ.get("CLAUDE_TIMEOUT_SECONDS", "").strip() or 300)
    except ValueError:
        sys.exit("CLAUDE_TIMEOUT_SECONDS must be a whole number of seconds.")

    # concurrent_updates: a slow Claude turn in one chat must not hold up /new or other chats.
    app = (
        Application.builder()
        .token(token)
        .concurrent_updates(True)
        .post_init(register_commands)
        .build()
    )
    app.bot_data["allowed_chat_ids"] = allowed_chat_ids
    app.bot_data["sessions"] = load_sessions()
    app.bot_data["locks"] = defaultdict(asyncio.Lock)
    app.bot_data["claude"] = {
        "claude_path": claude_path,
        "model": os.environ.get("CLAUDE_MODEL", "").strip(),
        "timeout": timeout,
        "workdir": str(workdir),
    }

    app.add_handler(CommandHandler("new", new_conversation))
    # Other commands such as /start are ignored instead of being sent to Claude.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

    logger.info("Bot started. Claude runs in %s. Press Ctrl+C to stop.", workdir)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
