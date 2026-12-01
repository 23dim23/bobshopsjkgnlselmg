import os
import sys
import time
import signal
import subprocess
import logging

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

logging.basicConfig(
    format="%(asctime)s - [%(levelname)s] - %(name)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("BobShopLauncher")


def _load_local_env() -> None:
    env_path = os.path.join(BASE_DIR, ".env")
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


def main():
    _load_local_env()
    python_bin = sys.executable

    bot_token = (os.getenv("BOT_TOKEN") or os.getenv("TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    api_id = (os.getenv("API_ID") or "").strip()
    api_hash = (os.getenv("API_HASH") or "").strip()

    if not bot_token:
        logger.error("❌ Не задан BOT_TOKEN (или TOKEN) в переменных окружения / .env")
        sys.exit(1)

    processes: list[tuple[str, subprocess.Popen]] = []

    logger.info("🤖 Запуск админ-бота Bob Shop...")
    bot_proc = subprocess.Popen([python_bin, os.path.join(BASE_DIR, "admin_bot.py")])
    processes.append(("admin_bot", bot_proc))

    if api_id and api_hash:
        logger.info("🔍 Запуск твинк-парсера Bob Shop...")
        parser_proc = subprocess.Popen([python_bin, os.path.join(BASE_DIR, "twink_parser.py")])
        processes.append(("twink_parser", parser_proc))
    else:
        logger.warning(
            "ℹ️ API_ID / API_HASH твинк-аккаунта пока не заданы — запущен только админ-бот. "
            "Добавьте API_ID и API_HASH в переменные окружения и перезапустите проект, чтобы включить парсинг."
        )

    def shutdown(signum, frame):
        for _, proc in processes:
            if proc.poll() is None:
                proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        while True:
            for name, proc in list(processes):
                code = proc.poll()
                if code is not None:
                    logger.error(f"⚠️ Процесс {name} завершился с кодом {code}")
                    if name == "admin_bot":
                        shutdown(None, None)
                    else:
                        processes.remove((name, proc))
            time.sleep(1)
    except KeyboardInterrupt:
        shutdown(None, None)


if __name__ == "__main__":
    main()
