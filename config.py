import os
from dotenv import load_dotenv

load_dotenv()

RESEND_API_KEY = os.environ["RESEND_API_KEY"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
DOMAIN = os.environ["DOMAIN"]
ADMIN_USER = os.environ["ADMIN_USER"]
ADMIN_PASS = os.environ["ADMIN_PASS"]
ADMIN_TELEGRAM_BOT_TOKEN = os.environ.get("ADMIN_TELEGRAM_BOT_TOKEN", "")
ADMIN_TELEGRAM_CHAT_ID = os.environ.get("ADMIN_TELEGRAM_CHAT_ID", "")
# Optional: pass secret_token to setWebhook to also verify the X-Telegram-Bot-Api-Secret-Token header.
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
# Overridable via env (e.g. local dev) — production default unchanged.
DB_PATH = os.environ.get("DB_PATH", "/home/ec2-user/newsletter/subscribers.db")
