import os
from dotenv import load_dotenv

load_dotenv()

RESEND_API_KEY = os.environ["RESEND_API_KEY"]

# Scheduled editions only; confirmations and samples always use Resend.
NEWSLETTER_EMAIL_PROVIDER = os.environ.get("NEWSLETTER_EMAIL_PROVIDER", "resend").strip().lower()
SES_REGION = os.environ.get("SES_REGION", "us-east-1")
SES_CONFIGURATION_SET = os.environ.get("SES_CONFIGURATION_SET", "")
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
# Optional: external support/donation page.
# When set, a support card is added to the newsletter.
SUPPORT_URL = os.environ.get("SUPPORT_URL", "/support")

# Fallback version shown on the landing page footer until overridden from
# the admin Configuration page (stored in site_settings as "app_version").
APP_VERSION = "v2.4.0"

PAYPAL_URL = os.environ.get("PAYPAL_URL", "")
UPI_ID = os.environ.get("UPI_ID", "")
UPI_PAYEE_NAME = os.environ.get("UPI_PAYEE_NAME", "Halal Tech Daily")
SUPPORT_QR_SECRET = os.environ.get("SUPPORT_QR_SECRET", "dev-only-secret-change-in-prod")
SUPPORT_QR_PATH = os.environ.get("SUPPORT_QR_PATH", "private/Paytm QR Code.jpeg")

# Pepper used to hash RSS-reader IPs before they are stored. Raw IPs are never
# persisted; the hash only needs to stay stable across restarts to count unique
# readers. Override in production with a long random value.
RSS_TRACKING_SALT = os.environ.get("RSS_TRACKING_SALT", "htd-rss-tracking-salt")
