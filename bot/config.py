"""
config.py — Central configuration loader.
Reads all secrets from .env and exposes them as typed constants.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ── Bot ──────────────────────────────────────────────────────────────────────
BOT_TOKEN: str = os.environ["BOT_TOKEN"]

# ── Supabase ─────────────────────────────────────────────────────────────────
SUPABASE_URL: str = os.environ["SUPABASE_URL"]
SUPABASE_KEY: str = os.environ["SUPABASE_KEY"]

# ── Role IDs ─────────────────────────────────────────────────────────────────
SUPER_ADMIN_ID: int = int(os.environ["SUPER_ADMIN_ID"])

# ── Trial duration ────────────────────────────────────────────────────────────
TRIAL_DAYS: int = 3

# ── Telethon API Credentials ──────────────────────────────────────────────────
TELEGRAM_API_ID: int = int(os.getenv("TELEGRAM_API_ID", "0"))
TELEGRAM_API_HASH: str = os.getenv("TELEGRAM_API_HASH", "")

# ── Dodo Payments (INR card / UPI checkout) ─────────────────────────────────
DODO_PAYMENTS_API_KEY: str = os.getenv("DODO_PAYMENTS_API_KEY", "")
DODO_PAYMENTS_WEBHOOK_KEY: str = os.getenv("DODO_PAYMENTS_WEBHOOK_KEY", "")
# "test_mode" while testing, "live_mode" for real money.
DODO_PAYMENTS_ENVIRONMENT: str = os.getenv("DODO_PAYMENTS_ENVIRONMENT", "test_mode")
# One one-time product per plan, created in the Dodo dashboard or by scripts/setup_dodo.py.
DODO_PRODUCT_IDS: dict[str, str] = {
    "1_month": os.getenv("DODO_PRODUCT_1_MONTH", ""),
    "3_months": os.getenv("DODO_PRODUCT_3_MONTHS", ""),
    "6_months": os.getenv("DODO_PRODUCT_6_MONTHS", ""),
}
# Where Dodo sends the buyer after paying, e.g. https://t.me/YourBotUsername
DODO_RETURN_URL: str = os.getenv("DODO_RETURN_URL", "")
# ── Groq support agent ────────────────────────────────────────────────────────
GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")


# ── Webhook Server ──────────────────────────────────────────────────
WEBHOOK_PORT: int = int(os.getenv("WEBHOOK_PORT", "8080"))
