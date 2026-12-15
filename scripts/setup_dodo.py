"""
One-time setup: create the three AUTOFORWARDBOT plan products in Dodo Payments
and print the environment variables to paste into your .env / host.

Usage:
    DODO_PAYMENTS_API_KEY=... DODO_PAYMENTS_ENVIRONMENT=test_mode python scripts/setup_dodo.py

Run it once per environment (test_mode, then live_mode with a live API key).
"""
import os
import sys

from dodopayments import DodoPayments

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bot.payment_plans import BRAND_NAME, PLANS  # noqa: E402


def main() -> None:
    api_key = os.environ.get("DODO_PAYMENTS_API_KEY")
    env = os.environ.get("DODO_PAYMENTS_ENVIRONMENT", "test_mode")
    if not api_key:
        sys.exit("Set DODO_PAYMENTS_API_KEY first.")
    client = DodoPayments(bearer_token=api_key, environment=env)
    print(f"# Creating products in {env}\n")
    for key, plan in PLANS.items():
        product = client.products.create(
            name=f"{BRAND_NAME} Premium — {plan['label']}",
            description=f"{plan['days']} days of {BRAND_NAME} premium auto-forwarding.",
            price={
                "type": "one_time_price",
                "currency": "INR",
                "price": plan["inr"] * 100,   # paise
                "discount": 0,
                "purchasing_power_parity": False,
            },
            tax_category="digital_products",
        )
        print(f"{plan['dodo_product_env']}={product.product_id}")
    print("\nDODO_PAYMENTS_ENVIRONMENT=" + env)


if __name__ == "__main__":
    main()
