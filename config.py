import os
import sqlite3
from dotenv import load_dotenv

load_dotenv()

RESEND_API_KEY = os.environ["RESEND_API_KEY"]
FROM_EMAIL = os.environ["FROM_EMAIL"]
DOMAIN = os.environ["DOMAIN"]
ADMIN_USER = os.environ["ADMIN_USER"]
ADMIN_PASS = os.environ["ADMIN_PASS"]
DB_PATH = "/home/ec2-user/newsletter/subscribers.db"
