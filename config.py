# config.py
import os
import sys
import threading

# ========== НАСТРОЙКИ ==========
CACHE_TTL = 300
ADMIN_ID = 1020101098
CURRENCY = "₴"  # или "$" или "грн"

COLOR_MAP = {
    'красн': '🔴 Красная',
    'син': '🔵 Синяя',
    'черн': '⚫ Черная',
    'зелен': '🟢 Зеленая',
    'желт': '🟡 Желтая',
    'бел': '⚪ Белая'
}

# ========== ТОКЕН ==========
if 'justrunmy' in os.environ.get('HOSTNAME', '') or 'jrmm' in str(sys.argv):
    IS_LOCAL = False
else:
    IS_LOCAL = True

if IS_LOCAL:
    TOKEN = "8345203987:AAGDm3zepYOgDUe8fjyvTMDnuayQEriy9N0"
else:
    TOKEN = os.getenv("TOKEN", "8345203987:AAGDm3zepYOgDUe8fjyvTMDnuayQEriy9N0")

# ========== WEBAPP URL ==========
# URL для WebApp каталога (должен быть доступен по HTTPS)
WEBAPP_URL = "https://unit-shop.netlify.app"

# ========== GOOGLE SHEETS КЛЮЧ ==========
# ВНИМАНИЕ: В публичном репозитории используй переменные окружения!
# На сервере (Render) добавь переменные окружения:
# GOOGLE_TYPE, GOOGLE_PROJECT_ID, GOOGLE_PRIVATE_KEY_ID, GOOGLE_PRIVATE_KEY,
# GOOGLE_CLIENT_EMAIL, GOOGLE_CLIENT_ID, GOOGLE_SPREADSHEET_ID

# Для локальной разработки раскомментируй и заполни свои данные в .env файле
# или используй переменные окружения

# Используем переменные окружения для Google Sheets
GOOGLE_CREDS_JSON = {
    "type": os.getenv("GOOGLE_TYPE", "service_account"),
    "project_id": os.getenv("GOOGLE_PROJECT_ID", ""),
    "private_key_id": os.getenv("GOOGLE_PRIVATE_KEY_ID", ""),
    "private_key": os.getenv("GOOGLE_PRIVATE_KEY", "").replace('\\n', '\n'),
    "client_email": os.getenv("GOOGLE_CLIENT_EMAIL", ""),
    "client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
    "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
    "client_x509_cert_url": os.getenv("GOOGLE_CLIENT_CERT_URL", ""),
    "universe_domain": "googleapis.com"
}

SPREADSHEET_ID = os.getenv("GOOGLE_SPREADSHEET_ID", "1OV5xtqsCB_qKk_0xPkUI93WdPRgJA80_XynCSzVeGhs")