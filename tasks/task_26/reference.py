import json
import pandas as pd

with open("input/api_orders.json", "r", encoding="utf-8") as f:
    data = json.load(f)

rows = [
    {
        "order_id": item["id"],
        "customer_name": item["customer"]["name"],
        "city": item["customer"]["city"],
        "total": item["total"],
    }
    for item in data["orders"]
]
df = pd.DataFrame(rows).sort_values("order_id")
df.to_csv("output/extracted_orders.csv", index=False)
