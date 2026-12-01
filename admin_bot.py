import os
import json
import html
import logging
import tempfile
import telebot
from telebot import types


def _load_local_env() -> None:
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ and v:
                    os.environ[k] = v
    except Exception:
        pass


_load_local_env()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)

PARSER_SETTINGS_FILE = os.path.join(DATA_DIR, "parser_settings.json")
WATCHED_CHATS_FILE = os.path.join(DATA_DIR, "watched_chats.json")

BOT_TOKEN = (os.getenv("BOT_TOKEN") or os.getenv("TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
DEFAULT_GROUP_ID = int(os.getenv("PARSER_GROUP_ID") or "-5577571829")
ADMIN_IDS_RAW = (os.getenv("ADMIN_IDS") or "").strip()
ADMIN_IDS = {
    int(uid.strip())
    for uid in ADMIN_IDS_RAW.split(",")
    if uid.strip().lstrip("-").isdigit()
}

logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("BobShopAdminBot")

# Состояние ожидания ввода по user_id: {"action": "add_chat" | "add_keyword" | ...}
USER_STATE: dict[int, str] = {}


def load_json(filepath: str, default: dict) -> dict:
    try:
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"Ошибка чтения {filepath}: {e}")
    return default


def save_json_atomic(filepath: str, data: dict) -> None:
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(filepath), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, filepath)
    except Exception as e:
        logger.error(f"Ошибка сохранения {filepath}: {e}")
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


def get_settings() -> dict:
    return load_json(
        PARSER_SETTINGS_FILE,
        {
            "keywords": [],
            "stop_words": [],
            "blacklist": [],
            "enabled": True,
            "group_id": DEFAULT_GROUP_ID,
        },
    )


def get_watched() -> dict:
    return load_json(
        WATCHED_CHATS_FILE,
        {
            "chats": [],
            "enabled": True,
        },
    )


def is_admin(user_id: int) -> bool:
    if not ADMIN_IDS:
        return True
    return user_id in ADMIN_IDS


def main_menu_text() -> str:
    settings = get_settings()
    watched = get_watched()
    parser_status = "Включён ✅" if settings.get("enabled", True) else "Выключен ⏸"
    watched_status = "Включено ✅" if watched.get("enabled", True) else "Выключено ⏸"
    return (
        "<b>Bob Shop Парсер · Админ-панель</b>\n\n"
        f"• Парсер: <b>{parser_status}</b>\n"
        f"• Отслеживание чатов: <b>{watched_status}</b>\n"
        f"• Целевая группа: <code>{settings.get('group_id', DEFAULT_GROUP_ID)}</code>\n\n"
        f"• Чатов / каналов: <b>{len(watched.get('chats', []))}</b>\n"
        f"• Ключевых слов: <b>{len(settings.get('keywords', []))}</b>\n"
        f"• Стоп-слов: <b>{len(settings.get('stop_words', []))}</b>\n"
        f"• Чёрный список: <b>{len(settings.get('blacklist', []))}</b>"
    )


def main_menu_markup() -> types.InlineKeyboardMarkup:
    settings = get_settings()
    watched = get_watched()
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton(
            f"💬 Чаты / каналы ({len(watched.get('chats', []))})",
            callback_data="menu_chats",
        ),
        types.InlineKeyboardButton(
            f"🔑 Ключевые слова ({len(settings.get('keywords', []))})",
            callback_data="menu_keywords",
        ),
    )
    kb.add(
        types.InlineKeyboardButton(
            f"🚫 Стоп-слова ({len(settings.get('stop_words', []))})",
            callback_data="menu_stopwords",
        ),
        types.InlineKeyboardButton(
            f"⛔ Чёрный список ({len(settings.get('blacklist', []))})",
            callback_data="menu_blacklist",
        ),
    )
    kb.add(
        types.InlineKeyboardButton(
            "⏸ Выключить парсер" if settings.get("enabled", True) else "▶️ Включить парсер",
            callback_data="toggle_parser",
        ),
        types.InlineKeyboardButton(
            "🔕 Пауза чатов" if watched.get("enabled", True) else "🔔 Слушать чаты",
            callback_data="toggle_watched",
        ),
    )
    kb.add(
        types.InlineKeyboardButton(
            f"🎯 Группа: {settings.get('group_id', DEFAULT_GROUP_ID)}",
            callback_data="edit_group",
        )
    )
    return kb


def section_view(section: str) -> tuple[str, types.InlineKeyboardMarkup]:
    settings = get_settings()
    watched = get_watched()

    meta = {
        "chats": ("💬 Отслеживаемые чаты и каналы", watched.get("chats", []), "add_chat", "del_chat"),
        "keywords": ("🔑 Ключевые слова", settings.get("keywords", []), "add_keyword", "del_keyword"),
        "stopwords": ("🚫 Стоп-слова", settings.get("stop_words", []), "add_stopword", "del_stopword"),
        "blacklist": ("⛔ Чёрный список", settings.get("blacklist", []), "add_blacklist", "del_blacklist"),
    }
    title, items, add_cb, del_prefix = meta[section]

    if items:
        lines = [f"{idx + 1}. <code>{html.escape(str(item))}</code>" for idx, item in enumerate(items)]
        body = "\n".join(lines[:40])
        if len(items) > 40:
            body += f"\n<i>... и ещё {len(items) - 40}</i>"
    else:
        body = "<i>Список пока пуст.</i>"

    text = f"<b>{title}</b> ({len(items)})\n\n{body}\n\nНажмите на элемент ниже, чтобы удалить его."

    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(types.InlineKeyboardButton("➕ Добавить", callback_data=add_cb))
    for idx, item in enumerate(items[:24]):
        label = str(item)
        if len(label) > 26:
            label = label[:23] + "..."
        kb.add(types.InlineKeyboardButton(f"🗑 {label}", callback_data=f"{del_prefix}:{idx}"))
    kb.add(types.InlineKeyboardButton("⬅️ Назад в меню", callback_data="menu_main"))
    return text, kb


def parse_bulk_input(raw_text: str, allow_commas: bool = True) -> list[str]:
    if allow_commas:
        raw_text = raw_text.replace(",", "\n")
    result = []
    for line in raw_text.splitlines():
        item = line.strip()
        if item:
            result.append(item)
    return result


def create_bot() -> telebot.TeleBot:
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN не задан в .env. Добавьте токен бота от @BotFather в файл .env и перезапустите."
        )

    bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

    @bot.message_handler(commands=["start", "admin", "menu"])
    def cmd_start(message: types.Message):
        USER_STATE.pop(message.from_user.id, None)
        if not is_admin(message.from_user.id):
            bot.reply_to(
                message,
                f"⛔ Доступ закрыт. Ваш ID: <code>{message.from_user.id}</code>",
            )
            return
        bot.send_message(
            message.chat.id,
            main_menu_text(),
            reply_markup=main_menu_markup(),
        )

    @bot.message_handler(commands=["id"])
    def cmd_id(message: types.Message):
        bot.reply_to(
            message,
            f"Ваш User ID: <code>{message.from_user.id}</code>\n"
            f"ID этого чата: <code>{message.chat.id}</code>",
        )

    @bot.callback_query_handler(func=lambda call: True)
    def handle_callback(call: types.CallbackQuery):
        uid = call.from_user.id
        if not is_admin(uid):
            bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
            return

        data = call.data or ""
        USER_STATE.pop(uid, None)

        if data == "menu_main":
            bot.edit_message_text(
                main_menu_text(),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=main_menu_markup(),
            )
            bot.answer_callback_query(call.id)
            return

        if data == "toggle_parser":
            settings = get_settings()
            settings["enabled"] = not settings.get("enabled", True)
            save_json_atomic(PARSER_SETTINGS_FILE, settings)
            bot.edit_message_text(
                main_menu_text(),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=main_menu_markup(),
            )
            bot.answer_callback_query(call.id, "Статус парсера обновлён")
            return

        if data == "toggle_watched":
            watched = get_watched()
            watched["enabled"] = not watched.get("enabled", True)
            save_json_atomic(WATCHED_CHATS_FILE, watched)
            bot.edit_message_text(
                main_menu_text(),
                call.message.chat.id,
                call.message.message_id,
                reply_markup=main_menu_markup(),
            )
            bot.answer_callback_query(call.id, "Отслеживание обновлено")
            return

        if data in ("menu_chats", "menu_keywords", "menu_stopwords", "menu_blacklist"):
            section = data.replace("menu_", "")
            text, kb = section_view(section)
            bot.edit_message_text(
                text,
                call.message.chat.id,
                call.message.message_id,
                reply_markup=kb,
            )
            bot.answer_callback_query(call.id)
            return

        prompts = {
            "add_chat": (
                "Отправьте ссылку, @username или ID чата/канала.\n"
                "Можно сразу списком с новой строки.\n"
                "Примеры:\n"
                "<code>@channel_name</code>\n"
                "<code>https://t.me/channel_name</code>\n"
                "<code>https://t.me/c/1234567890/5</code>\n"
                "<code>-1001234567890</code>"
            ),
            "add_keyword": "Отправьте ключевые слова (через запятую или с новой строки):",
            "add_stopword": "Отправьте стоп-слова (через запятую или с новой строки):",
            "add_blacklist": "Отправьте @username или User ID для чёрного списка (можно списком):",
            "edit_group": f"Отправьте новый ID целевой группы (сейчас: <code>{get_settings().get('group_id', DEFAULT_GROUP_ID)}</code>):",
        }
        if data in prompts:
            USER_STATE[uid] = data
            kb = types.InlineKeyboardMarkup()
            kb.add(types.InlineKeyboardButton("✖️ Отмена", callback_data="menu_main"))
            bot.edit_message_text(
                prompts[data],
                call.message.chat.id,
                call.message.message_id,
                reply_markup=kb,
            )
            bot.answer_callback_query(call.id)
            return

        if ":" in data:
            prefix, idx_str = data.split(":", 1)
            if idx_str.isdigit():
                idx = int(idx_str)
                if prefix == "del_chat":
                    watched = get_watched()
                    if 0 <= idx < len(watched["chats"]):
                        watched["chats"].pop(idx)
                        save_json_atomic(WATCHED_CHATS_FILE, watched)
                    text, kb = section_view("chats")
                elif prefix in ("del_keyword", "del_stopword", "del_blacklist"):
                    key_map = {
                        "del_keyword": ("keywords", "keywords"),
                        "del_stopword": ("stop_words", "stopwords"),
                        "del_blacklist": ("blacklist", "blacklist"),
                    }
                    field, sec = key_map[prefix]
                    settings = get_settings()
                    if 0 <= idx < len(settings[field]):
                        settings[field].pop(idx)
                        save_json_atomic(PARSER_SETTINGS_FILE, settings)
                    text, kb = section_view(sec)
                else:
                    return

                bot.edit_message_text(
                    text,
                    call.message.chat.id,
                    call.message.message_id,
                    reply_markup=kb,
                )
                bot.answer_callback_query(call.id, "Удалено")

    @bot.message_handler(func=lambda m: m.from_user and m.from_user.id in USER_STATE)
    def handle_text_input(message: types.Message):
        uid = message.from_user.id
        if not is_admin(uid):
            return

        action = USER_STATE.pop(uid, None)
        raw = (message.text or "").strip()
        if not raw:
            return

        if action == "add_chat":
            items = parse_bulk_input(raw, allow_commas=False)
            watched = get_watched()
            existing = set(watched["chats"])
            added = 0
            for item in items:
                if item not in existing:
                    watched["chats"].append(item)
                    existing.add(item)
                    added += 1
            save_json_atomic(WATCHED_CHATS_FILE, watched)
            text, kb = section_view("chats")
            bot.send_message(message.chat.id, f"✅ Добавлено чатов: <b>{added}</b>\n\n{text}", reply_markup=kb)
            return

        if action in ("add_keyword", "add_stopword", "add_blacklist"):
            field_map = {
                "add_keyword": ("keywords", "keywords"),
                "add_stopword": ("stop_words", "stopwords"),
                "add_blacklist": ("blacklist", "blacklist"),
            }
            field, sec = field_map[action]
            items = parse_bulk_input(raw, allow_commas=True)
            settings = get_settings()
            existing = {str(x).lower() for x in settings[field]}
            added = 0
            for item in items:
                if item.lower() not in existing:
                    settings[field].append(item)
                    existing.add(item.lower())
                    added += 1
            save_json_atomic(PARSER_SETTINGS_FILE, settings)
            text, kb = section_view(sec)
            bot.send_message(message.chat.id, f"✅ Добавлено записей: <b>{added}</b>\n\n{text}", reply_markup=kb)
            return

        if action == "edit_group":
            try:
                new_gid = int(raw)
            except ValueError:
                USER_STATE[uid] = "edit_group"
                bot.reply_to(message, "❌ ID группы должен быть числом (например, <code>-5577571829</code>). Попробуйте ещё раз:")
                return
            settings = get_settings()
            settings["group_id"] = new_gid
            save_json_atomic(PARSER_SETTINGS_FILE, settings)
            bot.send_message(
                message.chat.id,
                f"✅ Целевая группа обновлена: <code>{new_gid}</code>\n\n{main_menu_text()}",
                reply_markup=main_menu_markup(),
            )

    return bot


if __name__ == "__main__":
    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN не указан в .env. Добавьте токен бота и запустите admin_bot.py снова.")
    else:
        if not ADMIN_IDS:
            logger.warning("⚠️ ADMIN_IDS не указаны в .env — доступ открыт всем до указания вашего ID.")
        logger.info("🤖 Запуск админ-бота Bob Shop Парсера...")
        bot_instance = create_bot()
        bot_instance.infinity_polling(skip_pending=True)
