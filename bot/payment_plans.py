"""Shared subscription pricing; keep migrations/006_dodo_payments.sql in sync."""
BRAND_NAME = "AUTOFORWARDBOT"

PLANS = {
    "1_month": {
        "label": "1 Month",
        "inr": 88,
        "usdt": 2,
        "days": 30,
        "per_day_inr": "₹2.9/day",
        "dodo_product_env": "DODO_PRODUCT_1_MONTH",
    },
    "3_months": {
        "label": "3 Months",
        "inr": 250,
        "usdt": 5,
        "days": 90,
        "per_day_inr": "₹2.7/day",
        "dodo_product_env": "DODO_PRODUCT_3_MONTHS",
    },
    "6_months": {
        "label": "6 Months",
        "inr": 500,
        "usdt": 10,
        "days": 180,
        "per_day_inr": "₹2.7/day",
        "dodo_product_env": "DODO_PRODUCT_6_MONTHS",
    },
}
