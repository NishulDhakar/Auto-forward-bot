"""
bot/db/subscriptions.py
Database operations for the `subscriptions` table (payment audit trail).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from bot.db.supabase_client import get_client


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def create_subscription_record(
    telegram_id: int,
    plan_name: str,
    amount: float,
    payment_method: str,
    checkout_id: Optional[str] = None,
    provider: Optional[str] = None,
) -> dict:
    """
    Insert a new subscription record with status='pending'.
    `checkout_id` is the Dodo checkout session ID the buyer was sent to; the
    reconciler uses it to find payments whose webhook never arrived.
    Returns the created row.
    """
    db = get_client()
    row = {
        "telegram_id": telegram_id,
        "plan_name": plan_name,
        "amount": amount,
        "payment_method": payment_method,
        "payment_status": "pending",
        "created_at": _now().isoformat(),
    }
    if provider:
        row["payment_provider"] = provider
    if checkout_id:
        row["provider_checkout_id"] = checkout_id
    res = db.table("subscriptions").insert(row).execute()
    return res.data[0] if res.data else {}


def activate_subscription(
    subscription_id: int,
    expires_at: datetime,
) -> None:
    """Mark a subscription as paid/activated."""
    db = get_client()
    db.table("subscriptions").update({
        "payment_status": "paid",
        "activated_at": _now().isoformat(),
        "expires_at": expires_at.isoformat(),
    }).eq("id", subscription_id).execute()


def get_subscriptions_report() -> dict:
    """
    Returns three lists for the /admin_subscriptions report:
      - active: subscriptions where expires_at > now and payment_status = 'paid'
      - expiring_soon: active but expires_at within 3 days
      - expired: payment_status = 'paid' but expires_at <= now
    """
    db = get_client()
    now_iso = _now().isoformat()

    # All paid subscriptions
    res = (
        db.table("subscriptions")
        .select("*")
        .eq("payment_status", "paid")
        .order("expires_at", desc=False)
        .execute()
    )
    rows = res.data or []

    from datetime import timedelta
    soon_threshold = (_now() + timedelta(days=3)).isoformat()

    active = []
    expiring_soon = []
    expired = []

    for row in rows:
        exp_str = row.get("expires_at")
        if not exp_str:
            expired.append(row)
            continue
        if exp_str <= now_iso:
            expired.append(row)
        elif exp_str <= soon_threshold:
            expiring_soon.append(row)
        else:
            active.append(row)

    return {
        "active": active,
        "expiring_soon": expiring_soon,
        "expired": expired,
    }


def get_pending_subscription_by_user(telegram_id: int) -> Optional[dict]:
    """Fetch the most recent subscription record for a user (any status)."""
    db = get_client()
    res = (
        db.table("subscriptions")
        .select("*")
        .eq("telegram_id", telegram_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def get_pending_dodo_checkouts(telegram_id: Optional[int] = None,
                               max_age_hours: int = 48) -> list[dict]:
    """Pending Dodo checkouts newer than `max_age_hours`, newest first."""
    from datetime import timedelta
    db = get_client()
    query = (
        db.table("subscriptions")
        .select("id, telegram_id, plan_name, provider_checkout_id, created_at")
        .eq("payment_status", "pending")
        .eq("payment_provider", "dodo")
        .gte("created_at", (_now() - timedelta(hours=max_age_hours)).isoformat())
    )
    if telegram_id is not None:
        query = query.eq("telegram_id", telegram_id)
    res = query.order("created_at", desc=True).limit(200).execute()
    return [r for r in (res.data or []) if r.get("provider_checkout_id")]


def find_dodo_checkout(checkout_id: str) -> Optional[dict]:
    """Return the subscription row created for a Dodo checkout session, if any."""
    db = get_client()
    res = (
        db.table("subscriptions")
        .select("id, telegram_id, plan_name, payment_status")
        .eq("provider_checkout_id", checkout_id)
        .order("id", desc=True)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def activate_dodo_payment(payment_id: str, telegram_id: int, plan_key: str,
                          amount_minor: int, currency: str, checkout_id: str = "") -> dict:
    """
    Activate premium for a verified Dodo payment in one DB transaction.
    Idempotent on payment_id: the webhook, the "I've Paid" button and the
    background reconciler can all call it for the same payment safely.
    Returns {"expires_at": iso, "activated": bool}. Requires migrations/006_dodo_payments.sql.
    """
    response = get_client().rpc("activate_dodo_payment", {
        "p_payment_id": payment_id, "p_telegram_id": telegram_id,
        "p_plan_key": plan_key, "p_amount_minor": amount_minor,
        "p_currency": currency, "p_checkout_id": checkout_id or "",
    }).execute()
    if not response.data:
        raise RuntimeError("Payment activation returned no result")
    return response.data[0]
