-- ============================================================
-- Migration: Dodo Payments (replaces Razorpay)
-- Run in the Supabase SQL Editor AFTER migration_reliability.sql.
-- Safe to run more than once.
-- ============================================================
BEGIN;

-- Which provider a subscription row came from, and its checkout/payment IDs.
ALTER TABLE public.subscriptions
    ADD COLUMN IF NOT EXISTS payment_provider     VARCHAR(20),
    ADD COLUMN IF NOT EXISTS provider_checkout_id TEXT,
    ADD COLUMN IF NOT EXISTS provider_payment_id  TEXT,
    ADD COLUMN IF NOT EXISTS currency             VARCHAR(3);
CREATE INDEX IF NOT EXISTS idx_subscriptions_provider_checkout_id
    ON public.subscriptions(provider_checkout_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_provider_payment_id
    ON public.subscriptions(provider_payment_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_pending_provider
    ON public.subscriptions(payment_provider, payment_status, created_at);

-- processed_webhooks keeps one row per provider payment ID (dedup guard).
ALTER TABLE public.processed_webhooks
    ADD COLUMN IF NOT EXISTS currency VARCHAR(3);

-- One transaction owns deduplication, entitlement, ledger and referral credit.
-- Any exception rolls everything back so the webhook / reconciler can retry.
CREATE OR REPLACE FUNCTION public.activate_dodo_payment(
    p_payment_id TEXT, p_telegram_id BIGINT, p_plan_key TEXT,
    p_amount_minor BIGINT, p_currency TEXT, p_checkout_id TEXT DEFAULT ''
) RETURNS TABLE (expires_at TIMESTAMPTZ, activated BOOLEAN)
LANGUAGE plpgsql SET search_path = public AS $$
DECLARE
    v_days INTEGER;
    v_inserted INTEGER;
    v_expiry TIMESTAMPTZ;
    v_previous TIMESTAMPTZ;
    v_amount NUMERIC(10,2);
    v_now TIMESTAMPTZ := now();
BEGIN
    -- Keep in sync with bot/payment_plans.py
    CASE p_plan_key
        WHEN '1_month'  THEN v_days := 30;
        WHEN '3_months' THEN v_days := 90;
        WHEN '6_months' THEN v_days := 180;
        ELSE RAISE EXCEPTION 'Unknown payment plan';
    END CASE;
    -- The bot verifies the plan's Dodo product ID before calling this.
    -- The amount can include tax, so only sanity-check it here.
    IF p_payment_id IS NULL OR length(p_payment_id) < 4
       OR p_telegram_id <= 0 OR p_amount_minor <= 0 THEN
        RAISE EXCEPTION 'Invalid payment identity or amount';
    END IF;
    v_amount := p_amount_minor / 100.0;

    INSERT INTO processed_webhooks(payment_id, telegram_id, plan_key, amount_inr, currency)
    VALUES(p_payment_id, p_telegram_id, p_plan_key, v_amount, upper(p_currency))
    ON CONFLICT(payment_id) DO NOTHING;
    GET DIAGNOSTICS v_inserted = ROW_COUNT;
    IF v_inserted = 0 THEN
        SELECT s.expires_at INTO v_expiry FROM subscriptions s
        WHERE s.provider_payment_id = p_payment_id AND s.telegram_id = p_telegram_id
          AND s.payment_status = 'paid' ORDER BY s.id DESC LIMIT 1;
        IF v_expiry IS NULL THEN
            RAISE EXCEPTION 'Existing payment marker needs manual reconciliation';
        END IF;
        RETURN QUERY SELECT v_expiry, false;
        RETURN;
    END IF;

    INSERT INTO users(user_id) VALUES(p_telegram_id) ON CONFLICT(user_id) DO NOTHING;
    SELECT subscription_end INTO v_previous FROM users WHERE user_id = p_telegram_id FOR UPDATE;
    v_expiry := greatest(v_now, coalesce(v_previous, v_now)) + make_interval(days => v_days);
    UPDATE users SET role = CASE WHEN role = 'superadmin' THEN role ELSE 'admin' END,
        subscription_plan = p_plan_key, subscription_start = v_now,
        subscription_end = v_expiry, payment_method = 'dodo',
        payment_amount = v_amount, payment_status = 'paid'
    WHERE user_id = p_telegram_id;
    INSERT INTO transactions(admin_id, amount, duration_days, promoted_at, expires_at)
    VALUES(p_telegram_id, v_amount, v_days, v_now, v_expiry);
    INSERT INTO subscriptions(telegram_id, plan_name, amount, payment_method, payment_status,
        payment_provider, provider_checkout_id, provider_payment_id, currency,
        activated_at, expires_at)
    VALUES(p_telegram_id, p_plan_key, v_amount, 'dodo', 'paid',
        'dodo', nullif(p_checkout_id, ''), p_payment_id, upper(p_currency), v_now, v_expiry);
    -- Close the pending row the buyer started from, so the reconciler stops checking it.
    UPDATE subscriptions SET payment_status = 'superseded'
    WHERE telegram_id = p_telegram_id AND payment_status = 'pending'
      AND provider_checkout_id = p_checkout_id AND p_checkout_id <> '';
    UPDATE referrals SET is_pro = true, pro_at = v_now,
        earned_amount = (SELECT amount FROM referral_settings WHERE id = 1)
    WHERE referred_id = p_telegram_id AND referrer_id <> p_telegram_id AND NOT is_pro;
    RETURN QUERY SELECT v_expiry, true;
END;
$$;
REVOKE ALL ON FUNCTION public.activate_dodo_payment(TEXT, BIGINT, TEXT, BIGINT, TEXT, TEXT)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.activate_dodo_payment(TEXT, BIGINT, TEXT, BIGINT, TEXT, TEXT)
    TO service_role;
COMMIT;
