import logging
import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity, Update
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]
OWNER_CHAT_IDS = {int(x.strip()) for x in os.environ["OWNER_CHAT_ID"].split(",") if x.strip()}
KEYWORD = os.environ.get("KEYWORD", "boost").strip().lower()
TZ = os.environ.get("TZ", "Europe/Moscow")

WELCOME = "Привет! В какой валюте тебе было бы удобно оплатить доступ к каналу?"
RESP_RUB_EUR = "Отлично! Я передам твой запрос — с тобой свяжутся в ближайшее время 🤗"
RESP_OTHER = "Напишу тебе сама — обсудим удобный вариант 😊"

CURRENCY_LABEL = {
    "rub": "Rubles",
    "eur": "Euros",
    "other": "Other",
}

log = logging.getLogger("alina-bot")


def currency_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🇷🇺 Рубли", callback_data="cur:rub")],
            [InlineKeyboardButton("🇪🇺 Евро", callback_data="cur:eur")],
            [InlineKeyboardButton("🌍 Другая валюта", callback_data="cur:other")],
        ]
    )


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def format_owner_notification(user, currency_code: str, time_str: str):
    handle = f"@{user.username}" if user.username else "no @username"
    full_name = user.full_name or "—"

    prefix = (
        "🔔 New request!\n"
        f"👤 {handle}\n"
        "🏷️ Имя: "
    )
    suffix = (
        f"\n💰 Currency: {CURRENCY_LABEL[currency_code]}\n"
        f"🕐 {time_str}"
    )
    text = prefix + full_name + suffix

    name_mention = MessageEntity(
        type=MessageEntity.TEXT_MENTION,
        offset=_utf16_len(prefix),
        length=_utf16_len(full_name),
        user=user,
    )
    return text, [name_mention]


async def show_welcome(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(WELCOME, reply_markup=currency_keyboard())


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    text = (update.message.text or "").strip().lower()
    if text == KEYWORD:
        await show_welcome(update, ctx)


async def on_currency(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    code = query.data.split(":", 1)[1]
    user = query.from_user

    reply = RESP_OTHER if code == "other" else RESP_RUB_EUR
    try:
        await query.edit_message_text(reply, reply_markup=None)
    except BadRequest as e:
        log.info("ignoring duplicate/late callback for user=%s: %s", user.id, e)
        return

    now_hm = datetime.now(ZoneInfo(TZ)).strftime("%H:%M")
    text, entities = format_owner_notification(user, code, now_hm)
    log.info("LEAD captured user_id=%s username=%s name=%r currency=%s time=%s",
             user.id, user.username, user.full_name, CURRENCY_LABEL[code], now_hm)
    for owner_id in OWNER_CHAT_IDS:
        try:
            await ctx.bot.send_message(owner_id, text, entities=entities)
        except Exception:
            log.exception("failed to send owner notification to %s — lead is in logs above", owner_id)


async def on_error(update: object, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("unhandled error processing update", exc_info=ctx.error)


async def log_non_owner(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    user = update.effective_user
    if chat is None or chat.id in OWNER_CHAT_IDS:
        return
    log.info(
        "[BOOTSTRAP] new chat: id=%s username=%s name=%s",
        chat.id,
        f"@{user.username}" if user and user.username else "(none)",
        (user.full_name if user else None) or "(none)",
    )


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO,
    )

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_error_handler(on_error)
    app.add_handler(MessageHandler(filters.ALL, log_non_owner), group=-1)
    app.add_handler(CallbackQueryHandler(log_non_owner), group=-1)
    app.add_handler(CommandHandler("start", show_welcome, filters=filters.ChatType.PRIVATE))
    app.add_handler(CommandHandler(KEYWORD, show_welcome, filters=filters.ChatType.PRIVATE))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_currency, pattern=r"^cur:(rub|eur|other)$"))

    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
