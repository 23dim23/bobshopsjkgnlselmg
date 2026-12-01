import os
import json
import asyncio
import logging
import re
import html
import requests
from pyrogram import Client, enums
from pyrogram.handlers import MessageHandler
from pyrogram.types import Message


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

# ================= НАСТРОЙКА (ИЗ ПЕРЕМЕННЫХ ОКРУЖЕНИЯ) =================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
API_ID = int(os.getenv("API_ID") or "0")
API_HASH = (os.getenv("API_HASH") or "").strip()
BOT_TOKEN = (os.getenv("BOT_TOKEN") or os.getenv("TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
SESSION_NAME = (os.getenv("SESSION_NAME") or "bob_shop_session").strip()
DEFAULT_PARSER_GROUP_ID = int(os.getenv("PARSER_GROUP_ID") or "-5577571829")

logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("BobShopParser")

DATA_DIR = os.path.join(BASE_DIR, "data")
os.makedirs(DATA_DIR, exist_ok=True)
PARSER_SETTINGS_FILE = os.path.join(DATA_DIR, "parser_settings.json")
WATCHED_CHATS_FILE = os.path.join(DATA_DIR, "watched_chats.json")

client = None
is_running = False
self_user_id = None


def load_json(filepath: str, default: dict) -> dict:
    try:
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.error(f"Ошибка загрузки {filepath}: {e}")
    return default


def get_parser_settings() -> dict:
    return load_json(
        PARSER_SETTINGS_FILE,
        {
            "keywords": [],
            "stop_words": [],
            "blacklist": [],
            "enabled": True,
            "group_id": DEFAULT_PARSER_GROUP_ID,
        },
    )


def get_watched_chats() -> dict:
    return load_json(
        WATCHED_CHATS_FILE,
        {
            "chats": [],
            "enabled": True,
        },
    )


async def send_to_group(
    message_text: str,
    user_id: int,
    source_url: str | None = None,
    dm_url: str | None = None,
    group_id: int = DEFAULT_PARSER_GROUP_ID,
):
    try:
        buttons = []
        if source_url:
            buttons.append({"text": "📩 Источник", "url": source_url})
        else:
            buttons.append({"text": "📩 Источник", "callback_data": f"source_{user_id}"})

        if dm_url:
            buttons.append({"text": "💬 Личка", "url": dm_url})
        else:
            buttons.append({"text": "💬 Личка", "callback_data": f"dm_{user_id}"})

        keyboard = {"inline_keyboard": [buttons]}

        logger.info(f"📤 Отправка сообщения в группу Bob Shop (ID: {group_id})")

        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": group_id,
            "text": message_text,
            "parse_mode": "HTML",
            "reply_markup": json.dumps(keyboard),
            "disable_web_page_preview": True,
        }

        response = await asyncio.to_thread(requests.post, url, json=payload, timeout=10)
        if response.status_code == 200:
            logger.info(f"✅ Сообщение успешно отправлено в группу ID: {group_id}")
        else:
            logger.error(
                f"❌ Ошибка отправки в группу ID {group_id} "
                f"(проверьте права бота в группе): {response.status_code} — {response.text}"
            )
    except Exception as e:
        logger.error(f"❌ Ошибка в send_to_group: {e}")


def match_chat(conf: str, cid_short: str, uname: str, current_thread_id: str | None) -> bool:
    c_str = str(conf).strip().lower()
    if not c_str:
        return False
    c_clean = (
        c_str.replace("https://t.me/", "")
        .replace("http://t.me/", "")
        .replace("t.me/", "")
        .replace("@", "")
        .strip("/")
    )

    target_chat = c_clean
    target_topic = None
    if "/" in c_clean:
        parts = c_clean.split("/")
        if parts[0] == "c" and len(parts) >= 3:
            target_chat, target_topic = parts[1], parts[2]
        elif parts[0] == "c" and len(parts) == 2:
            target_chat = parts[1]
        elif len(parts) >= 2:
            target_chat, target_topic = parts[0], parts[1]

    target_chat_clean = target_chat.replace("-100", "").replace("-", "")

    matched_by_id = target_chat_clean == cid_short
    matched_by_username = bool(uname and target_chat == uname)

    if matched_by_id or matched_by_username:
        if target_topic:
            return current_thread_id == target_topic
        return True
    return False


async def handle_new_message(pyro_client: Client, message: Message):
    global is_running, self_user_id

    if not is_running:
        return

    try:
        chat_id = message.chat.id
        chat_title = message.chat.title or message.chat.username or "Личный чат/Неизвестно"
        sender_name = (
            f"@{message.from_user.username}"
            if (message.from_user and message.from_user.username)
            else f"ID {message.from_user.id}"
            if message.from_user
            else "Канал"
        )

        logger.info(f"📨 Новое сообщение в чате '{chat_title}' ({chat_id}) от '{sender_name}'")

        # Игнорируем сообщения от самого твинка
        if self_user_id and message.from_user and message.from_user.id == self_user_id:
            return

        # Читаем актуальные настройки (синхронизируются с админ-ботом)
        settings = get_parser_settings()
        if not settings.get("enabled", True):
            logger.info("   ⏭️ Пропущено: парсер отключен (enabled=False)")
            return

        watched = get_watched_chats()
        if not watched.get("enabled", True):
            logger.info("   ⏭️ Пропущено: отслеживание чатов отключено")
            return

        # Сбор контента (текст, подпись и цитата reply)
        content = message.text or message.caption or ""
        if message.reply_to_message:
            quote_text = message.reply_to_message.text or message.reply_to_message.caption
            if quote_text:
                content = f"{content}\n\n{quote_text}" if content else quote_text

        content = content.strip()
        if not content:
            return

        # Проверка чёрного списка
        blacklist = [str(item).strip().lower() for item in settings.get("blacklist", []) if item]
        sender_id = message.from_user.id if message.from_user else None
        sender_username = (
            message.from_user.username.lower()
            if (message.from_user and message.from_user.username)
            else ""
        )

        if sender_id and str(sender_id) in blacklist:
            logger.info(f"   ⏭️ Пропущено: отправитель ID={sender_id} в чёрном списке")
            return
        if sender_username and (sender_username in blacklist or f"@{sender_username}" in blacklist):
            logger.info(f"   ⏭️ Пропущено: отправитель @{sender_username} в чёрном списке")
            return

        # Проверка отслеживаемых чатов и топиков
        chats_list = watched.get("chats", [])
        cid_full = str(message.chat.id)
        cid_short = cid_full.replace("-100", "").replace("-", "")
        uname = (message.chat.username or "").lower().strip()
        raw_topic_id = getattr(message, "message_thread_id", None)
        current_thread_id = str(raw_topic_id) if raw_topic_id else None

        is_watched = any(
            match_chat(conf, cid_short, uname, current_thread_id)
            for conf in chats_list
            if conf
        )
        if not is_watched:
            logger.info(f"   ⏭️ Пропущено: чат {cid_full} не в списке отслеживаемых")
            return

        # Проверка стоп-слов
        text_lower = content.lower()
        for stop_word in settings.get("stop_words", []):
            if stop_word and stop_word.lower() in text_lower:
                logger.info(f"   🚫 Пропущено: найдено стоп-слово '{stop_word}'")
                return

        # Проверка ключевых слов по границам слова
        keywords = [w for w in settings.get("keywords", []) if w]
        found_keyword = None

        if not keywords:
            found_keyword = "Любое сообщение (список ключей пуст)"
        else:
            for word in keywords:
                pattern = rf"(?:^|[^а-яёa-z0-9]){re.escape(word.lower())}(?:$|[^а-яёa-z0-9])"
                try:
                    if re.search(pattern, text_lower):
                        found_keyword = word
                        break
                except Exception:
                    if word.lower() in text_lower:
                        found_keyword = word
                        break

        if not found_keyword:
            logger.info("   ⏭️ Пропущено: ключевые слова не найдены")
            return

        logger.info(f"   ✨ Совпадение по ключу '{found_keyword}' в чате {cid_full}")

        # Безопасное форматирование HTML
        try:
            if message.text:
                body_html = message.text.html if hasattr(message.text, "html") else html.escape(message.text)
            elif message.caption:
                body_html = message.caption.html if hasattr(message.caption, "html") else html.escape(message.caption)
            else:
                body_html = html.escape(content)
        except Exception:
            body_html = html.escape(content)

        # Поиск контакта по приоритетным методам
        contact = None
        source_username = message.chat.username

        entities = message.entities or message.caption_entities
        if entities:
            for entity in entities:
                if entity.type == enums.MessageEntityType.TEXT_LINK and entity.url:
                    if "t.me/" in entity.url or "tg://user" in entity.url:
                        if source_username and source_username.lower() in entity.url.lower():
                            continue
                        contact = html.escape(entity.url)
                        break
                elif entity.type == enums.MessageEntityType.MENTION:
                    mention = content[entity.offset : entity.offset + entity.length]
                    if source_username and mention.lower().strip("@") == source_username.lower():
                        continue
                    contact = html.escape(mention)
                    break

        if not contact:
            for fu in re.findall(r"@[a-zA-Z0-9_]{5,}", content):
                if source_username and fu.lower().strip("@") == source_username.lower():
                    continue
                contact = html.escape(fu)
                break

        if not contact and message.from_user:
            if message.from_user.username:
                contact = f"@{html.escape(message.from_user.username)}"
            elif message.from_user.first_name:
                contact = html.escape(message.from_user.first_name)

        if not contact:
            email_match = re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b", content)
            phone_match = re.search(r"\+?[\d\s\-\(\)]{10,}", content)
            if email_match:
                contact = html.escape(email_match.group())
            elif phone_match:
                contact = html.escape(phone_match.group().strip())
            else:
                contact = "Не указан"

        username_str = (
            f"@{html.escape(message.from_user.username)}"
            if (message.from_user and message.from_user.username)
            else f"id{message.from_user.id}"
            if message.from_user
            else "Канал"
        )
        full_name_raw = (
            f"{message.from_user.first_name or ''} {message.from_user.last_name or ''}".strip()
            if message.from_user
            else "Канал / Аноним"
        )
        full_name_str = html.escape(full_name_raw or "Пользователь")

        source_url = None
        if message.chat:
            if message.chat.username:
                source_url = f"https://t.me/{message.chat.username}/{message.id}"
            else:
                clean_chat_id = str(message.chat.id).replace("-100", "").replace("-", "")
                source_url = f"https://t.me/c/{clean_chat_id}/{message.id}"

        dm_url = None
        if message.from_user:
            if message.from_user.username:
                dm_url = f"https://t.me/{message.from_user.username}"
            else:
                dm_url = f"tg://user?id={message.from_user.id}"

        message_text = (
            f"🔍 <b>Bob Shop Парсер · Ключ:</b> <code>{html.escape(found_keyword)}</code>\n\n"
            f"💬 <b>Чат:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Пользователь:</b> {username_str}\n"
            f"📛 <b>Имя:</b> {full_name_str}\n"
            f"📞 <b>Контакт:</b> {contact}\n"
            f"🆔 <b>User ID:</b> <code>{message.from_user.id if message.from_user else 'неизвестен'}</code>\n\n"
            f"📝 <b>Сообщение:</b>\n{body_html[:2000]}"
        )

        target_group_id = settings.get("group_id", DEFAULT_PARSER_GROUP_ID)
        await send_to_group(
            message_text,
            message.from_user.id if message.from_user else 0,
            source_url=source_url,
            dm_url=dm_url,
            group_id=target_group_id,
        )

    except Exception as e:
        logger.error(f"Ошибка в handle_new_message: {e}", exc_info=True)


async def main():
    global client, is_running, self_user_id

    missing = []
    if not API_ID:
        missing.append("API_ID")
    if not API_HASH:
        missing.append("API_HASH")
    if not BOT_TOKEN:
        missing.append("BOT_TOKEN")
    if missing:
        logger.error(
            f"❌ Не заполнены переменные в .env: {', '.join(missing)}. "
            "Добавьте данные твинк-аккаунта и токен бота в .env и перезапустите."
        )
        return

    logger.info("🔍 Запуск Bob Shop Парсера (Pyrogram)...")

    settings = get_parser_settings()
    logger.info(f"⚙️ Целевая группа: {settings.get('group_id')}")
    logger.info(f"⚙️ Ключевых слов: {len(settings.get('keywords', []))}")
    logger.info(f"⚙️ Стоп-слов: {len(settings.get('stop_words', []))}")
    logger.info(f"⚙️ В чёрном списке: {len(settings.get('blacklist', []))}")

    client = Client(
        os.path.join(BASE_DIR, SESSION_NAME),
        api_id=API_ID,
        api_hash=API_HASH,
    )
    client.add_handler(MessageHandler(handle_new_message))

    await client.start()

    me = await client.get_me()
    self_user_id = me.id
    logger.info(f"✅ Авторизован твинк-аккаунт: {me.first_name} (ID: {me.id})")

    is_running = True

    watched = get_watched_chats()
    for chat_item in watched.get("chats", []):
        try:
            chat_ref = str(chat_item).split("/")[0] if "/" in str(chat_item) and not str(chat_item).startswith("http") else chat_item
            entity = await client.get_chat(chat_ref)
            title = entity.title or entity.username or chat_item
            logger.info(f"📢 Отслеживается: {title} ({chat_item})")
        except Exception as e:
            logger.warning(f"⚠️ Не удалось проверить чат {chat_item}: {e}")

    logger.info("✅ Bob Shop Парсер готов к работе!")

    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("⏹️ Bob Shop Парсер остановлен")
