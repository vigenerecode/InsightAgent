from __future__ import annotations

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "insightagent.duckdb"


def build_users(rng: np.random.Generator, n_users: int = 1800) -> pd.DataFrame:
    signup_dates = pd.date_range("2024-01-01", "2026-04-30", freq="D")
    return pd.DataFrame(
        {
            "user_id": np.arange(1, n_users + 1),
            "signup_date": rng.choice(signup_dates, size=n_users),
            "acquisition_channel": rng.choice(
                ["paid_search", "organic", "social", "affiliate", "direct"],
                p=[0.28, 0.25, 0.2, 0.12, 0.15],
                size=n_users,
            ),
            "city_tier": rng.choice(["tier_1", "tier_2", "tier_3", "tier_4"], p=[0.22, 0.34, 0.28, 0.16], size=n_users),
            "gender": rng.choice(["female", "male", "unknown"], p=[0.48, 0.47, 0.05], size=n_users),
        }
    )


def build_products(rng: np.random.Generator, n_products: int = 90) -> pd.DataFrame:
    categories = ["Beauty", "Electronics", "Home", "Sports", "Food", "Fashion"]
    category_base = {
        "Beauty": 128,
        "Electronics": 699,
        "Home": 259,
        "Sports": 199,
        "Food": 69,
        "Fashion": 169,
    }
    rows = []
    for product_id in range(1, n_products + 1):
        category = categories[(product_id - 1) % len(categories)]
        price = max(9, rng.normal(category_base[category], category_base[category] * 0.25))
        rows.append(
            {
                "product_id": product_id,
                "category": category,
                "brand": f"Brand_{rng.integers(1, 16):02d}",
                "list_price": round(float(price), 2),
            }
        )
    return pd.DataFrame(rows)


def build_sessions_and_orders(
    rng: np.random.Generator, users: pd.DataFrame, products: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    dates = pd.date_range("2025-09-01", "2026-04-30", freq="D")
    session_rows = []
    order_rows = []
    item_rows = []
    refund_rows = []
    session_id = 1
    order_id = 1
    item_id = 1
    refund_id = 1

    for day in dates:
        seasonal = 1.0 + 0.25 * np.sin((day.dayofyear / 365) * 2 * np.pi)
        daily_sessions = int(rng.poisson(210 * seasonal))
        if day >= pd.Timestamp("2026-04-01"):
            daily_sessions = int(daily_sessions * 0.9)

        chosen_users = rng.choice(users["user_id"].to_numpy(), size=daily_sessions, replace=True)
        for user_id in chosen_users:
            traffic_source = rng.choice(
                ["paid_search", "organic", "social", "affiliate", "direct"],
                p=[0.3, 0.24, 0.2, 0.11, 0.15],
            )
            device = rng.choice(["ios", "android", "desktop", "mobile_web"], p=[0.32, 0.34, 0.18, 0.16])
            base_conversion = 0.095
            if traffic_source == "paid_search" and day >= pd.Timestamp("2026-04-01"):
                base_conversion -= 0.03
            if traffic_source == "organic":
                base_conversion += 0.025
            converted = bool(rng.random() < base_conversion)
            session_rows.append(
                {
                    "session_id": session_id,
                    "user_id": int(user_id),
                    "session_date": day.date(),
                    "traffic_source": traffic_source,
                    "device": device,
                    "converted": converted,
                }
            )
            session_id += 1

            if not converted:
                continue

            status = rng.choice(["paid", "shipped", "completed", "cancelled"], p=[0.18, 0.24, 0.52, 0.06])
            payment_method = rng.choice(["alipay", "wechat_pay", "credit_card"], p=[0.42, 0.38, 0.2])
            order_rows.append(
                {
                    "order_id": order_id,
                    "user_id": int(user_id),
                    "order_date": day.date(),
                    "status": status,
                    "payment_method": payment_method,
                }
            )

            n_items = int(rng.choice([1, 1, 1, 2, 2, 3]))
            selected_products = products.sample(n=n_items, replace=False, random_state=int(rng.integers(1, 1_000_000)))
            for _, product in selected_products.iterrows():
                quantity = int(rng.choice([1, 1, 1, 2, 3]))
                unit_price = float(product["list_price"] * rng.uniform(0.82, 1.02))
                discount_rate = float(rng.choice([0, 0.05, 0.1, 0.15, 0.2], p=[0.36, 0.25, 0.22, 0.12, 0.05]))
                line_amount = quantity * unit_price * (1 - discount_rate)
                item_rows.append(
                    {
                        "item_id": item_id,
                        "order_id": order_id,
                        "product_id": int(product["product_id"]),
                        "quantity": quantity,
                        "unit_price": round(unit_price, 2),
                        "discount_rate": round(discount_rate, 2),
                    }
                )

                refund_probability = 0.035
                if product["category"] == "Fashion":
                    refund_probability = 0.09
                if product["category"] == "Electronics" and day >= pd.Timestamp("2026-03-01"):
                    refund_probability = 0.075
                if status != "cancelled" and rng.random() < refund_probability:
                    refund_rows.append(
                        {
                            "refund_id": refund_id,
                            "order_id": order_id,
                            "item_id": item_id,
                            "refund_date": (day + pd.Timedelta(days=int(rng.integers(1, 20)))).date(),
                            "refund_amount": round(line_amount * rng.uniform(0.5, 1.0), 2),
                            "reason": rng.choice(["quality_issue", "wrong_size", "late_delivery", "changed_mind"]),
                        }
                    )
                    refund_id += 1
                item_id += 1
            order_id += 1

    return (
        pd.DataFrame(session_rows),
        pd.DataFrame(order_rows),
        pd.DataFrame(item_rows),
        pd.DataFrame(refund_rows),
    )


def main() -> None:
    rng = np.random.default_rng(42)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    users = build_users(rng)
    products = build_products(rng)
    sessions, orders, order_items, refunds = build_sessions_and_orders(rng, users, products)

    if DB_PATH.exists():
        DB_PATH.unlink()
    with duckdb.connect(str(DB_PATH)) as connection:
        for table_name, df in {
            "users": users,
            "products": products,
            "sessions": sessions,
            "orders": orders,
            "order_items": order_items,
            "refunds": refunds,
        }.items():
            connection.register(f"{table_name}_df", df)
            connection.execute(f"CREATE TABLE {table_name} AS SELECT * FROM {table_name}_df")

    print(f"Created {DB_PATH}")
    print(
        {
            "users": len(users),
            "products": len(products),
            "sessions": len(sessions),
            "orders": len(orders),
            "order_items": len(order_items),
            "refunds": len(refunds),
        }
    )


if __name__ == "__main__":
    main()
