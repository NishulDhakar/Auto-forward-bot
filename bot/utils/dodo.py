"""
bot/utils/dodo.py
Dodo Payments integration for AUTOFORWARDBOT.

Three things can confirm a payment, and all of them end up in
`process_payment()` so a user is activated exactly once:
  1. the Dodo webhook      (bot/webhook/dodo_webhook.py)
  2. the "I've Paid" button (bot/handlers/payment.py)
  3. a background reconciler that re-checks pending checkouts every 2 minutes,
     so a missed or misconfigured webhook never leaves a paying user waiting.

The payment is always re-fetched from Dodo's API before activating, so nothing
in an incoming request body is trusted on its own.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Optional

from telegram import Bot

from bot.config import (
    DODO_PAYMENTS_API_KEY,
    DODO_PAYMENTS_ENVIRONMENT,
    DODO_PAYMENTS_WEBHOOK_KEY,
    DODO_PRODUCT_IDS,
    DODO_RETURN_URL,
    SUPER_ADMIN_ID,
)
from bot.db import subscriptions as subs_db
from bot.db import users as users_db
from bot.payment_plans import BRAND_NAME, PLANS

logger = logging.getLogger(__name__)


def is_configured() -> bool:
    """True when we can create checkouts: API key plus all three plan products."""
    return bool(DODO_PAYMENTS_API_KEY and all(DODO_PRODUCT_IDS.get(k) for k in PLANS))


def get_client():
    """Return a Dodo client, or None when the API key is missing."""
    if not DODO_PAYMENTS_API_KEY:
        return None
    from dodopayments import DodoPayments
    return DodoPayments(
        bearer_token=DODO_PAYMENTS_API_KEY,
        webhook_key=DODO_PAYMENTS_WEBHOOK_KEY or None,
        environment=DODO_PAYMENTS_ENVIRONMENT,  # "test_mode" | "live_mode"
    )


def plan_for_product(product_id: str) -> Optional[str]:
    for plan_key, pid in DODO_PRODUCT_IDS.items():
        if pid and pid == product_id:
            return plan_key
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Checkout creation
# ─────────────────────────────────────────────────────────────────────────────

def create_checkout(plan_key: str, user_id: int) -> tuple[Optional[str], Optional[str]]:
    """Create a hosted Dodo checkout. Returns (checkout_url, session_id) or (None, None)."""
    client = get_client()
    product_id = DODO_PRODUCT_IDS.get(plan_key, "")
    if not client or not product_id:
        return None, None
    try:
        kwargs = dict(
            product_cart=[{"product_id": product_id, "quantity": 1}],
            metadata={"telegram_id": str(user_id), "plan": plan_key, "app": BRAND_NAME},
            billing_currency="INR",
        )
        if DODO_RETURN_URL:
            kwargs["return_url"] = DODO_RETURN_URL
        session = client.checkout_sessions.create(**kwargs)
        return session.checkout_url, session.session_id
    except Exception:
        logger.exception("Dodo checkout creation failed (plan=%s user=%s)", plan_key, user_id)
        return None, None


# ─────────────────────────────────────────────────────────────────────────────
# Verification + activation
# ─────────────────────────────────────────────────────────────────────────────

def _verify_payment(payment_id: str) -> Optional[dict]:
    """
    Re-fetch the payment from Dodo and decide who bought what.
    Returns {payment_id, telegram_id, plan_key, amount_minor, currency, checkout_id}
    or None when the payment is not a paid AUTOFORWARDBOT plan.
    """
    client = get_client()
    if not client:
        return None
    payment = client.payments.retrieve(payment_id)
    if payment.status != "succeeded":
        return None

    # Which plan? Trust the product that was actually bought.
    plan_key = None
    for item in payment.product_cart or []:
        plan_key = plan_for_product(item.product_id)
        if plan_key:
            break
    if not plan_key:
        logger.warning("Payment %s is not one of our plan products — ignored", payment_id)
        return None

    # Who bought it? Prefer our own DB row for the checkout session,
    # fall back to the metadata we attached when creating it.
    checkout_id = payment.checkout_session_id or ""
    telegram_id = None
    if checkout_id:
        row = subs_db.find_dodo_checkout(checkout_id)
        if row and row.get("plan_name") == plan_key:
            telegram_id = int(row["telegram_id"])
    if telegram_id is None:
        meta = payment.metadata or {}
        raw = str(meta.get("telegram_id", "")).strip()
        if raw.isdigit() and meta.get("plan") == plan_key:
            telegram_id = int(raw)
    if not telegram_id:
        logger.error("Payment %s succeeded but no Telegram user could be matched", payment_id)
        return None

    currency = str(payment.currency)
    if currency != "INR" or payment.total_amount < PLANS[plan_key]["inr"] * 100:
        logger.error("Payment %s has unexpected amount %s %s for plan %s",
                     payment_id, payment.total_amount, currency, plan_key)
        return None

    return {
        "payment_id": payment_id, "telegram_id": telegram_id, "plan_key": plan_key,
        "amount_minor": int(payment.total_amount), "currency": currency,
        "checkout_id": checkout_id,
    }


def process_payment_sync(payment_id: str) -> Optional[dict]:
    """
    Verify a payment with Dodo and activate the buyer. Safe to call many times.
    Returns {telegram_id, plan_key, amount_inr, expires_at, activated} or None.
    Raises on database/network failure so callers can retry.
    """
    info = _verify_payment(payment_id)
    if not info:
        return None
    result = subs_db.activate_dodo_payment(
        info["payment_id"], info["telegram_id"], info["plan_key"],
        info["amount_minor"], info["currency"], info["checkout_id"],
    )
    from bot.utils.userbot_manager import invalidate_cache
    invalidate_cache(info["telegram_id"])
    return {
        "telegram_id": info["telegram_id"], "plan_key": info["plan_key"],
        "amount_inr": info["amount_minor"] / 100,
        "expires_at": datetime.fromisoformat(result["expires_at"]),
        "activated": bool(result["activated"]),
    }


async def process_payment(bot: Optional[Bot], payment_id: str) -> Optional[dict]:
    """Verify + activate, and DM the buyer only the first time."""
    outcome = await asyncio.to_thread(process_payment_sync, payment_id)
    if outcome and outcome["activated"] and bot:
        await notify_activated(bot, outcome)
    return outcome


async def notify_activated(bot: Bot, outcome: dict) -> None:
    telegram_id = outcome["telegram_id"]
    plan_label = PLANS[outcome["plan_key"]]["label"]
    expires = outcome["expires_at"].strftime("%d/%m/%Y")
    try:
        await bot.send_message(
            chat_id=telegram_id,
            text=(
                "🎉 *Payment Successful!*\n\n"
                f"Your {BRAND_NAME} premium membership is now active.\n\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 Plan: *{plan_label}*\n"
                f"💰 Amount: *₹{outcome['amount_inr']:.0f} INR*\n"
                f"📅 Expires: `{expires}`\n"
                "━━━━━━━━━━━━━━━━━━━━━\n\n"
                "✅ You now have full admin access.\n"
                "Use /start to see all your commands.\n\n"
                "Thank you for your support ❤️"
            ),
            parse_mode="Markdown",
        )
    except Exception as exc:
        logger.warning("Could not DM user %s: %s", telegram_id, exc)
    try:
        user = await asyncio.to_thread(users_db.get_user, telegram_id)
        username = f"@{user['username']}" if user and user.get("username") else str(telegram_id)
        await bot.send_message(
            chat_id=SUPER_ADMIN_ID,
            text=(
                "💰 *Dodo Payment Confirmed*\n\n"
                f"👤 User: {username} (`{telegram_id}`)\n"
                f"📦 Plan: *{plan_label}*\n"
                f"💵 Amount: *₹{outcome['amount_inr']:.0f} INR*\n"
                f"📅 Expires: `{expires}`\n\n"
                "_Activated automatically._"
            ),
            parse_mode="Markdown",
        )
    except Exception as exc:
        logger.warning("Could not notify super admin: %s", exc)


# ─────────────────────────────────────────────────────────────────────────────
# Reconciler — catches payments whose webhook never arrived
# ─────────────────────────────────────────────────────────────────────────────

def _find_paid_payment_id(checkout_id: str) -> Optional[str]:
    client = get_client()
    if not client:
        return None
    status = client.checkout_sessions.retrieve(checkout_id)
    if status.payment_status == "succeeded" and status.payment_id:
        return status.payment_id
    return None


async def reconcile_pending(bot: Bot, telegram_id: Optional[int] = None) -> int:
    """
    Check every recent pending Dodo checkout (optionally just one user's) and
    activate the ones that were paid. Returns how many users were activated.
    """
    if not DODO_PAYMENTS_API_KEY:
        return 0
    try:
        pending = await asyncio.to_thread(subs_db.get_pending_dodo_checkouts, telegram_id)
    except Exception:
        logger.exception("Reconciler could not load pending checkouts")
        return 0
    activated = 0
    for row in pending:
        try:
            payment_id = await asyncio.to_thread(_find_paid_payment_id, row["provider_checkout_id"])
            if not payment_id:
                continue
            outcome = await process_payment(bot, payment_id)
            if outcome and outcome["activated"]:
                activated += 1
                logger.info("Reconciler activated user %s (%s)", outcome["telegram_id"], payment_id)
        except Exception:
            logger.exception("Reconciler failed for checkout %s", row.get("provider_checkout_id"))
    return activated


def start_reconciler(bot: Bot) -> None:
    """Register the 2-minute reconciliation job on the shared scheduler."""
    from apscheduler.triggers.interval import IntervalTrigger
    from bot.utils.scheduler import get_scheduler
    get_scheduler().add_job(
        reconcile_pending,
        trigger=IntervalTrigger(minutes=2),
        id="dodo_reconciler",
        kwargs={"bot": bot},
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=120,
    )
    logger.info("Dodo payment reconciler registered (every 2 minutes).")
