"""Export privacy-minimized implicit feedback from the app's MongoDB for offline evaluation."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path

from app.db.mongo import get_db


def export_interactions(output: Path) -> int:
    db = get_db()
    events: dict[tuple[str, str, datetime], dict[str, object]] = {}

    def add(user_id: object, item_id: object, timestamp: object, event_type: str, strength: float) -> None:
        if not user_id or not item_id or not isinstance(timestamp, datetime):
            return
        when = timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None else timestamp.astimezone(timezone.utc)
        key = (str(user_id), str(item_id), when)
        row = events.setdefault(key, {"user_id": key[0], "item_id": key[1], "timestamp": when, "strength": 0.0, "event_type": event_type})
        row["strength"] = float(row["strength"]) + strength

    for event in db["useractivities"].find(
        {"customerId": {"$type": "string"}, "productId": {"$type": "string"}, "activityType": {"$in": ["VIEW", "ADD_TO_CART"]}},
        {"customerId": 1, "productId": 1, "activityType": 1, "createdAt": 1},
    ):
        add(event.get("customerId"), event.get("productId"), event.get("createdAt"), event.get("activityType", "VIEW"),
            3.0 if event.get("activityType") == "ADD_TO_CART" else 1.0)

    orders = list(db["orders"].find({"orderStatus": "DELIVERED"}, {"customerId": 1, "orderId": 1, "createdAt": 1}))
    customer_by_order = {order["orderId"]: (order.get("customerId"), order.get("createdAt")) for order in orders if order.get("orderId")}
    order_ids = list(customer_by_order)
    if order_ids:
        for item in db["orderitems"].find({"orderId": {"$in": order_ids}}, {"orderId": 1, "productId": 1}):
            customer_id, created_at = customer_by_order.get(item.get("orderId"), (None, None))
            add(customer_id, item.get("productId"), created_at, "PURCHASE", 5.0)

    for review in db["reviews"].find(
        {"isHidden": {"$ne": True}, "rating": {"$gte": 4}},
        {"customerId": 1, "productId": 1, "rating": 1, "createdAt": 1},
    ):
        add(review.get("customerId"), review.get("productId"), review.get("createdAt"), "RATING", 2.0 * float(review.get("rating", 4)) / 5)

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["user_id", "item_id", "timestamp", "strength", "event_type"])
        writer.writeheader()
        for row in sorted(events.values(), key=lambda value: value["timestamp"]):
            writer.writerow({**row, "timestamp": row["timestamp"].isoformat()})
    return len(events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("app/data/eval/muadee_interactions.csv"))
    args = parser.parse_args()
    print(f"Exported {export_interactions(args.output):,} interaction rows to {args.output}")
