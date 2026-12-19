"""
bot/webhook/dodo_webhook.py
Dodo Payments webhook server (Standard Webhooks signatures).

Runs an aiohttp server inside the bot's event loop and listens on
POST /webhooks/dodo. Point the Dodo dashboard webhook at
https://<your-public-domain>/webhooks/dodo and subscribe to `payment.succeeded`.

Security: the signature is verified with DODO_PAYMENTS_WEBHOOK_KEY, and the
payment is then re-fetched from Dodo's API before anyone is activated.
Activation is idempotent on payment_id (see migrations/006_dodo_payments.sql).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from aiohttp import web
from telegram import Bot

from bot.config import DODO_PAYMENTS_WEBHOOK_KEY, WEBHOOK_PORT

logger = logging.getLogger(__name__)

_runner: Optional[web.AppRunner] = None
_bot_instance: Optional[Bot] = None


def _verify_and_parse(raw_body: bytes, headers) -> dict:
    """Verify the Standard Webhooks signature and return the event as a dict."""
    from standardwebhooks import Webhook
    wh = Webhook(DODO_PAYMENTS_WEBHOOK_KEY)
    return wh.verify(raw_body, {
        "webhook-id": headers.get("webhook-id", ""),
        "webhook-signature": headers.get("webhook-signature", ""),
        "webhook-timestamp": headers.get("webhook-timestamp", ""),
    })


async def handle_dodo_webhook(request: web.Request) -> web.Response:
    raw_body = await request.read()

    if not DODO_PAYMENTS_WEBHOOK_KEY:
        logger.error("Dodo webhook rejected: DODO_PAYMENTS_WEBHOOK_KEY is not set")
        return web.Response(status=400, text="Webhook not configured")

    try:
        event = _verify_and_parse(raw_body, request.headers)
    except Exception as exc:
        logger.warning("Dodo webhook signature check failed from %s: %s", request.remote, type(exc).__name__)
        return web.Response(status=401, text="Invalid signature")

    event_type = event.get("type", "") if isinstance(event, dict) else ""
    logger.info("Dodo webhook received: type=%s", event_type)
    if event_type != "payment.succeeded":
        return web.Response(status=200, text="Event ignored")

    data = event.get("data") or {}
    payment_id = data.get("payment_id")
    if not isinstance(payment_id, str) or not payment_id:
        logger.error("payment.succeeded without payment_id")
        return web.Response(status=200, text="Malformed payload — logged")

    from bot.utils import dodo
    try:
        outcome = await dodo.process_payment(_bot_instance, payment_id)
    except Exception:
        logger.exception("Dodo activation failed for %s; Dodo will retry", payment_id)
        return web.Response(status=500, text="Activation error")

    if outcome is None:
        # Not a plan purchase, or could not be matched. Logged inside; no point retrying.
        return web.Response(status=200, text="Ignored")
    return web.Response(status=200, text="OK" if outcome["activated"] else "Already processed")


async def start_webhook_server(bot: Bot) -> None:
    """Start the aiohttp server in the running event loop (called from post_init)."""
    global _runner, _bot_instance
    _bot_instance = bot

    if not DODO_PAYMENTS_WEBHOOK_KEY:
        logger.warning(
            "DODO_PAYMENTS_WEBHOOK_KEY is not set. The webhook endpoint is disabled; "
            "payments will still be activated by the 2-minute reconciler."
        )

    app = web.Application(client_max_size=256 * 1024)
    if DODO_PAYMENTS_WEBHOOK_KEY:
        app.router.add_post("/webhooks/dodo", handle_dodo_webhook)
    app.router.add_get("/health", lambda _req: web.Response(text="OK"))

    _runner = web.AppRunner(app, access_log=logging.getLogger("aiohttp.access"))
    await _runner.setup()
    await web.TCPSite(_runner, host="0.0.0.0", port=WEBHOOK_PORT).start()
    logger.info("Webhook server listening on 0.0.0.0:%s  →  POST /webhooks/dodo", WEBHOOK_PORT)


async def stop_webhook_server() -> None:
    global _runner
    if _runner is not None:
        await _runner.cleanup()
        _runner = None
        logger.info("Webhook server stopped.")
